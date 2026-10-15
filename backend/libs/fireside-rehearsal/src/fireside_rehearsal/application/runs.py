"""推演运行（07-rehearsal.md §2.3 / §4.2–4.6）。

- ``RunService``：``start_run`` / ``human_turn`` / ``skip_turn`` / ``request_cancel`` 是短事务用例（不自己开事务）。
- ``RunExecutor.execute(run_id)`` 是后台 asyncio 任务：每回合"只读取数 + hydrate → 模型 → 短写事务落事件"，
  模型调用绝不发生在写事务内；失败 / 取消按 run_id 回滚本 run 的事件与空子 channel。
- ``RunCoordinator`` 是进程内的唤醒 / 取消信号（每个 run 一个 asyncio.Event），是容器里的单例 Service，
  不是模块级可变状态（V-2c）。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal

from fireside_agents.contracts import participating_cast_text
from fireside_agents.roles import DirectorInstance
from fireside_channel.domain.model import Author, Channel, Content, Seat
from fireside_channel.domain.permissions import PermissionMatrix
from fireside_channel.domain.ports import ChannelRepository, EventRepository, SeatRepository, SubChannelRepository
from fireside_curation.domain.candidate import CandidateDraft, FactCandidate
from fireside_curation.domain.ports import CandidateRepository, Retrieval, SemanticConflictJudge, SemanticVerdict
from fireside_ioc import BaseService
from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import (
    EventCollector,
    RunAwaitingHuman,
    RunCancelled,
    RunFailed,
    RunProgressed,
    RunStarted,
    RunSucceeded,
    SummaryReady,
)
from fireside_kernel.ids import (
    ActId,
    EntityId,
    FactId,
    RunId,
    SeatId,
    SubChannelId,
    TaskId,
    WorldId,
    new_candidate_id,
    new_run_id,
)
from fireside_kernel.repositories import TransactionScope
from fireside_kernel.triple import Triple
from fireside_llm import CallContext, Gateway
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.model import Fact
from fireside_world.domain.ports import EntityRepository
from fireside_world.domain.predicates import PredicateRegistry

from fireside_rehearsal.application.digest import INNER_KINDS, bound_visible_history
from fireside_rehearsal.application.lenses import RepoSeatLens
from fireside_rehearsal.application.quote import AgentModels
from fireside_rehearsal.config import RehearsalConfig
from fireside_rehearsal.domain.model import (
    ActPlan,
    ActRecord,
    Awaiting,
    CandidateSketch,
    Phase,
    Run,
    RunCursor,
    RunError,
    Summary,
    Usage,
)
from fireside_rehearsal.domain.ports import (
    ActorAgent,
    ActRecordRepository,
    AdvanceTaskRepository,
    BlockDraftSink,
    DirectorAgent,
    LiveBlock,
    NarratorAgent,
    PostSummaryHook,
    RunRepository,
    RunUsageLedger,
    SeatInfo,
    StateDigest,
    SummaryAgent,
    TurnDraft,
    TurnHints,
    TurnResult,
)
from fireside_rehearsal.domain.rules import NON_EVIDENCE_KINDS, default_plan, open_with_narration, validate_summary

if TYPE_CHECKING:
    from fireside_adjudication.application.adjudicate import AdjudicationService
    from fireside_channel.application.events import ChannelEventService
    from fireside_channel.application.queries import ChannelQueryService
    from fireside_curation.application.decisions import DecisionService
    from fireside_curation.application.register import CandidateRegisterService
    from fireside_memory.application.hydration import HydrationService
    from fireside_world.application.queries import WorldQueryService

    from fireside_rehearsal.application.acts import ActService
    from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
    from fireside_rehearsal.application.digest import DigestService
    from fireside_rehearsal.application.preconditions import PreconditionService

logger = logging.getLogger(__name__)


class RunCancelledError(Exception):
    pass


def _entity_id(info: SeatInfo) -> EntityId:
    if info.entity_id is None:
        raise ValidationError("这个席位没有关联角色", {"seat_id": info.seat_id})
    return info.entity_id


# ------------------------------------------------------------------ 协调器
@dataclass
class _RunSignal:
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    action: str | None = None  # human_done | skip | let_agent
    action_seat: SeatId | None = None


class RunCoordinator(BaseService):
    """进程内：每个活动 run 一个信号。人类回合 / 跳过 / 取消唤醒执行器（同一个事件循环里，无需加锁）。"""

    _signals: dict[str, _RunSignal] = field(default_factory=dict)

    def register(self, run_id: RunId) -> None:
        self._signals.setdefault(run_id, _RunSignal())

    def register_advance(self, task_id: TaskId) -> None:
        self._signals.setdefault(f"advance:{task_id}", _RunSignal())

    def unregister_advance(self, task_id: TaskId) -> None:
        self._signals.pop(f"advance:{task_id}", None)

    def cancel_advance(self, task_id: TaskId) -> bool:
        return self._cancel(f"advance:{task_id}")

    def is_advance_cancelled(self, task_id: TaskId) -> bool:
        signal = self._signals.get(f"advance:{task_id}")
        return bool(signal and signal.cancelled)

    def check_advance(self, task_id: TaskId) -> None:
        if self.is_advance_cancelled(task_id):
            raise RunCancelledError(task_id)

    def unregister(self, run_id: RunId) -> None:
        self._signals.pop(run_id, None)

    def is_registered(self, run_id: RunId) -> bool:
        return run_id in self._signals

    def _sig(self, run_id: RunId) -> _RunSignal:
        return self._signals.setdefault(run_id, _RunSignal())

    def cancel(self, run_id: RunId) -> bool:
        return self._cancel(run_id)

    def _cancel(self, key: str) -> bool:
        sig = self._signals.get(key)
        if sig is None:
            return False
        sig.cancelled = True
        sig.wake.set()
        logger.info("execution cancel requested key=%s", key)
        return True

    def is_cancelled(self, run_id: RunId) -> bool:
        sig = self._signals.get(run_id)
        return bool(sig and sig.cancelled)

    def signal(self, run_id: RunId, action: str, seat_id: SeatId | None = None) -> None:
        sig = self._sig(run_id)
        sig.action, sig.action_seat = action, seat_id
        sig.wake.set()
        logger.debug("run %s signalled action=%s seat=%s", run_id, action, seat_id)

    async def wait(self, run_id: RunId, timeout: float | None = None) -> tuple[str | None, SeatId | None]:
        sig = self._sig(run_id)
        try:
            await asyncio.wait_for(sig.wake.wait(), timeout)
        except TimeoutError:
            pass
        sig.wake.clear()
        if sig.cancelled:
            raise RunCancelledError(run_id)
        action, seat = sig.action, sig.action_seat
        sig.action = sig.action_seat = None
        return action, seat

    def check(self, run_id: RunId) -> None:
        if self.is_cancelled(run_id):
            raise RunCancelledError(run_id)


# ------------------------------------------------------------------ 短事务用例
def _phase_scope(run: Run) -> Literal["main"] | SubChannelId:
    if run.cursor and run.plan.phases and run.cursor.phase_index < len(run.plan.phases):
        return run.plan.phases[run.cursor.phase_index].scope
    return "main"


class RunService(BaseService):
    """推演运行的短事务用例（开 run、人类回合、跳过、取消、回滚、启动恢复）。"""

    clock: Clock
    collector: EventCollector
    acts: ActRepository
    channels: ChannelRepository
    seats: SeatRepository
    sub_channels: SubChannelRepository
    runs: RunRepository
    act_records: ActRecordRepository
    advance_tasks: AdvanceTaskRepository
    usage: RunUsageLedger
    coordinator: RunCoordinator
    act_service: ActService
    precondition_service: PreconditionService
    channel_event_service: ChannelEventService
    cast_provider: RepoCastProvider

    async def get_run(self, run_id: RunId) -> Run:
        r = await self.runs.get(run_id)
        if r is None:
            raise NotFound("run", run_id)
        return r

    async def _resolve_plan(
        self,
        act: Act,
        rec: ActRecord,
        channel: Channel,
        plan: ActPlan | None,
        *,
        summary_only: bool,
        sub_channel_id: SubChannelId | None,
        rounds: int | None,
    ) -> ActPlan:
        """只总结 → 空计划；子场推演 → 子场成员的单阶段计划；否则 → 给定 / 已存 / 默认计划。"""
        if summary_only:
            return ActPlan(phases=())
        if sub_channel_id:
            sub = await self.sub_channels.get(sub_channel_id)
            if sub is None or sub.act_id != act.id or sub.status != "open":
                raise ValidationError("只能在本幕进行中的私下场次里推演")
            driver = await self.seats.driver_seat(act.channel_id)
            members = tuple(m for m in sub.member_seat_ids if m != driver.id)
            return ActPlan(phases=(Phase(scope=sub_channel_id, rounds=rounds or 1, seat_order=members),))
        plan = plan or rec.plan or default_plan(rec.present_seat_ids, rounds=channel.settings.rounds_default)
        if not plan.phases:
            plan = replace(plan, phases=default_plan(rec.present_seat_ids, rounds=plan.rounds_default).phases)
        return plan

    async def _validate_phases(self, plan: ActPlan, act: Act, rec: ActRecord, max_rounds: int) -> None:
        main_seats = {
            seat.id: seat
            for seat in await self.seats.by_ids(
                sid for phase in plan.phases if phase.scope == "main" for sid in phase.seat_order
            )
        }
        for ph in plan.phases:
            if ph.rounds < 1 or ph.rounds > max_rounds:
                raise ValidationError(f"轮数应在 1–{max_rounds} 之间")
            if ph.scope == "main":
                for sid in ph.seat_order:
                    seat = main_seats.get(sid)
                    if seat is None or seat.occupant.kind == "vacant":
                        continue
                    if seat.channel_id != act.channel_id or seat.role != "character" or sid not in rec.present_seat_ids:
                        raise ValidationError("主场计划的行动席位必须是本幕在场的角色", {"seat_id": sid})
            else:
                sub = await self.sub_channels.get(ph.scope)
                if sub is None or sub.act_id != act.id or sub.status != "open":
                    raise ValidationError("计划里的私下场次不属于本幕或已结束", {"scope": ph.scope})

    async def start_run(
        self,
        act_id: ActId,
        *,
        plan: ActPlan | None = None,
        summary_only: bool = False,
        sub_channel_id: SubChannelId | None = None,
        rounds: int | None = None,
        max_rounds: int = 20,
    ) -> Run:
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        if act.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
        active = await self.runs.active_for_branch(act.branch_id)
        if active is not None:
            raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"run_id": active.id})
        if not summary_only and not sub_channel_id:
            # A missing/tidy record is rejected before ensure_record can create a new row.
            await self.precondition_service.require(act_id, "run")
        rec = await self.act_service.ensure_record(act_id)
        channel = await self.channels.get(act.channel_id)
        if channel is None:
            raise NotFound("channel", act.channel_id)
        plan = await self._resolve_plan(
            act, rec, channel, plan, summary_only=summary_only, sub_channel_id=sub_channel_id, rounds=rounds
        )
        await self._validate_phases(plan, act, rec, max_rounds)
        run = Run(
            id=new_run_id(),
            act_id=act_id,
            channel_id=act.channel_id,
            branch_id=act.branch_id,
            status="queued",
            plan=plan,
            created_at=self.clock.now(),
        )
        await self.runs.add(run)
        if not summary_only and not sub_channel_id:
            await self.act_records.save(replace(rec, plan=plan))
        logger.info(
            "run queued run=%s act=%s phases=%d summary_only=%s", run.id, act_id, len(plan.phases), summary_only
        )
        return run

    async def human_turn(
        self, run_id: RunId, seat_id: SeatId, *, speech: str | None = None, action: str | None = None
    ) -> Run:
        run = await self.get_run(run_id)
        if run.status != "awaiting_human" or run.awaiting is None or run.awaiting.seat_id != seat_id:
            raise PreconditionFailed(ErrorCode.E_RUN_NOT_AWAITING, "现在还没轮到这个席位")
        if not (speech or "").strip() and not (action or "").strip():
            raise ValidationError("说点什么或做点什么")
        act = await self.acts.get(run.act_id)
        if act is None:
            raise NotFound("act", run.act_id)
        scope = _phase_scope(run)
        for kind, text in (("speech", speech), ("action", action)):
            if text and text.strip():
                await self.channel_event_service.append_event(
                    self.cast_provider,
                    channel_id=act.channel_id,
                    act_id=act.id,
                    kind=kind,
                    author=Author.seat(seat_id),
                    content=Content(text=text.strip()),
                    sub_channel_id=None if scope == "main" else scope,
                    run_id=run.id,
                )
        run = replace(run, status="running", awaiting=None)
        await self.runs.save(run)
        logger.info("human turn run=%s seat=%s", run_id, seat_id)
        return run

    async def skip_turn(self, run_id: RunId, seat_id: SeatId, mode: str) -> Run:
        run = await self.get_run(run_id)
        if run.status != "awaiting_human" or run.awaiting is None or run.awaiting.seat_id != seat_id:
            raise PreconditionFailed(ErrorCode.E_RUN_NOT_AWAITING, "现在还没轮到这个席位")
        if mode not in ("skip", "let_agent"):
            raise ValidationError("跳过方式只能是跳过或让 Agent 代演")
        if mode == "let_agent" and run.awaiting.round_boundary:
            raise ValidationError("轮间暂停只能继续")
        run = replace(run, status="running", awaiting=None)
        await self.runs.save(run)
        logger.info("skip turn run=%s seat=%s mode=%s", run_id, seat_id, mode)
        return run

    async def rollback_run(
        self,
        run: Run,
        code: str,
        *,
        stage: Literal["perform", "summary"] = "perform",
        message: str = "",
        status: Literal["failed", "cancelled"] = "failed",
    ) -> Run:
        """删除本 run 的事件与空子 channel；账本保留（AC-REH-04）。"""
        act = await self.acts.get(run.act_id)
        if act is not None and act.status == "draft":
            await self.channel_event_service.delete_run_events(self.cast_provider, run.act_id, run.id)
        usage = await self._ledger_usage(run.id)
        run = replace(
            run,
            status=status,
            awaiting=None,
            usage=usage,
            error=RunError(code=code, message=message, stage=stage),
            ended_at=self.clock.now(),
        )
        await self.runs.save(run)
        await self._add_usage_to_record(run.act_id, usage)
        if status == "cancelled":
            self.collector.collect(
                RunCancelled(channel_id=run.channel_id, branch_id=run.branch_id, act_id=run.act_id, run_id=run.id)
            )
        else:
            self.collector.collect(
                RunFailed(
                    channel_id=run.channel_id,
                    branch_id=run.branch_id,
                    act_id=run.act_id,
                    run_id=run.id,
                    error_code=code,
                    stage=stage,
                )
            )
        logger.info("run rolled back run=%s status=%s code=%s stage=%s", run.id, status, code, stage)
        return run

    async def _ledger_usage(self, run_id: RunId) -> Usage:
        """守恒（AC-REH-08）：run.usage 从账本重算，而不是自己累加。"""
        try:
            agg = await self.usage.sum_by_run(run_id)
        except Exception:  # noqa: BLE001
            logger.debug("ledger not available for run %s", run_id, exc_info=True)
            return Usage()
        if agg is None:
            return Usage()
        return Usage(
            calls=agg.calls,
            tokens_in=agg.tokens_in,
            tokens_out=agg.tokens_out,
            cost_usd_micros=agg.cost_usd_micros,
        )

    async def _add_usage_to_record(self, act_id: ActId, usage: Usage) -> None:
        rec = await self.act_records.get(act_id)
        act = await self.acts.get(act_id)
        if rec is not None and act is not None and act.status == "draft":
            await self.act_records.save(replace(rec, usage=rec.usage + usage))

    async def request_cancel(self, run_id: RunId) -> Run:
        """取消：有执行器则发信号（执行器回滚）；无执行器（重启后残留）直接回滚。终态幂等。"""
        run = await self.get_run(run_id)
        if run.status in ("succeeded", "failed", "cancelled"):
            return run
        if self.coordinator.cancel(run_id):
            return run
        return await self.rollback_run(run, ErrorCode.E_CANCELLED.value, status="cancelled")

    async def recover_interrupted(self) -> list[str]:
        """进程重启：running / awaiting_human / queued → 回滚 + failed(E_INTERRUPTED)（AC-STO-06）。"""
        out: list[str] = []
        for run in await self.runs.all_active():
            await self.rollback_run(run, ErrorCode.E_INTERRUPTED.value, message="进程重启时中断")
            out.append(run.id)
        for t in await self.advance_tasks.active():
            from fireside_rehearsal.application.advance import task_spent

            await self.advance_tasks.save(
                replace(
                    t,
                    status="failed",
                    error=RunError(code=ErrorCode.E_INTERRUPTED.value),
                    updated_at=self.clock.now(),
                    spent_usd_micros=await task_spent(self.usage, t),
                )
            )
            out.append(t.id)
        if out:
            logger.warning("recovered %d interrupted run(s)/task(s): %s", len(out), out)
        return out


# ------------------------------------------------------------------ 执行器
@dataclass
class _Loaded:
    act: Act
    record: ActRecord
    channel: Channel
    matrix: PermissionMatrix
    driver_seat: Seat
    seats: dict[SeatId, Seat]
    infos: dict[SeatId, SeatInfo]
    lineage: list[ActId]


class RunExecutor(BaseService):
    """后台执行一个 run：每回合"只读取数 + hydrate → 模型 → 短写事务落事件"；块内（写事务）不得调用模型。"""

    transaction: TransactionScope
    clock: Clock
    collector: EventCollector
    acts: ActRepository
    channels: ChannelRepository
    seats: SeatRepository
    events: EventRepository
    entities: EntityRepository
    runs: RunRepository
    act_records: ActRecordRepository
    candidates: CandidateRepository
    gateway: Gateway
    config: RehearsalConfig
    agent_models: AgentModels
    registry: PredicateRegistry
    semantic_judge: SemanticConflictJudge
    retrieval: Retrieval
    on_summary: PostSummaryHook
    actor: ActorAgent
    block_drafts: BlockDraftSink
    director: DirectorAgent
    narrator: NarratorAgent
    summarizer: SummaryAgent
    coordinator: RunCoordinator
    hydration: HydrationService
    run_service: RunService
    act_service: ActService
    digest_service: DigestService
    channel_event_service: ChannelEventService
    channel_query_service: ChannelQueryService
    world_query_service: WorldQueryService
    decision_service: DecisionService
    candidate_register_service: CandidateRegisterService
    adjudication_service: AdjudicationService
    cast_provider: RepoCastProvider
    entity_probe: RepoEntityProbe

    # -------------------------------------------------------------- 入口
    async def execute(self, run_id: RunId) -> Run:
        self.coordinator.register(run_id)
        try:
            return await self._execute(run_id)
        finally:
            self.coordinator.unregister(run_id)

    async def _execute(self, run_id: RunId) -> Run:
        async with self.transaction():
            run = await self.run_service.get_run(run_id)
            if run.status != "queued":
                logger.info("run %s is %s; executor exits", run_id, run.status)
                return run
            first = await self.events.max_seq(run.act_id) + 1
            run = replace(run, status="running", started_at=self.clock.now(), first_seq=first)
            await self.runs.save(run)
            self.collector.collect(
                RunStarted(channel_id=run.channel_id, branch_id=run.branch_id, act_id=run.act_id, run_id=run.id)
            )
        logger.info("run started run=%s act=%s", run.id, run.act_id)
        try:
            if run.plan.phases:
                await self._perform(run)
        except RunCancelledError:
            return await self._finish_rollback(run_id, ErrorCode.E_CANCELLED.value, "cancelled")
        except DomainError as exc:
            logger.warning("run %s failed in perform stage: %s %s", run_id, exc.code, exc.message)
            return await self._finish_rollback(run_id, exc.code.value, "failed", exc.message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("run %s crashed in perform stage", run_id)
            return await self._finish_rollback(run_id, ErrorCode.E_INTERNAL.value, "failed", str(exc))
        try:
            self.coordinator.check(run_id)
            await self._summary_stage(run_id)
        except RunCancelledError:
            return await self._finish_rollback(run_id, ErrorCode.E_CANCELLED.value, "cancelled")
        except DomainError as exc:
            logger.warning("run %s failed in summary stage: %s", run_id, exc.code)
            return await self._fail_summary(run_id, exc.code.value, exc.message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("run %s crashed in summary stage", run_id)
            return await self._fail_summary(run_id, ErrorCode.E_INTERNAL.value, str(exc))
        run = await self._mark_succeeded(run_id)
        await self._notify_summary(run.act_id)
        return run

    async def _mark_succeeded(self, run_id: RunId) -> Run:
        async with self.transaction():
            run = await self.run_service.get_run(run_id)
            usage = await self.run_service._ledger_usage(run_id)
            run = replace(
                run,
                status="succeeded",
                last_seq=await self.events.max_seq(run.act_id),
                usage=usage,
                ended_at=self.clock.now(),
                awaiting=None,
            )
            await self.runs.save(run)
            await self.run_service._add_usage_to_record(run.act_id, usage)
            self.collector.collect(
                RunSucceeded(channel_id=run.channel_id, branch_id=run.branch_id, act_id=run.act_id, run_id=run.id)
            )
        logger.info("run succeeded run=%s usage=%s", run_id, usage)
        return run

    async def _notify_summary(self, act_id: ActId) -> None:
        try:
            await self.on_summary(act_id)
        except Exception:  # noqa: BLE001 - 事后提醒失败只记日志
            logger.warning("post-summary hook failed for act %s", act_id, exc_info=True)

    async def _finish_rollback(
        self, run_id: RunId, code: str, status: Literal["failed", "cancelled"], message: str = ""
    ) -> Run:
        async with self.transaction():
            run = await self.run_service.get_run(run_id)
            run = await self.run_service.rollback_run(run, code, status=status, message=message)
        return run

    async def _fail_summary(self, run_id: RunId, code: str, message: str) -> Run:
        """总结阶段失败不回滚演出事件（D-033）。"""
        async with self.transaction():
            run = await self.run_service.get_run(run_id)
            usage = await self.run_service._ledger_usage(run_id)
            run = replace(
                run,
                status="failed",
                awaiting=None,
                usage=usage,
                last_seq=await self.events.max_seq(run.act_id),
                error=RunError(code=code, message=message, stage="summary"),
                ended_at=self.clock.now(),
            )
            await self.runs.save(run)
            await self.run_service._add_usage_to_record(run.act_id, usage)
            self.collector.collect(
                RunFailed(
                    channel_id=run.channel_id,
                    branch_id=run.branch_id,
                    act_id=run.act_id,
                    run_id=run.id,
                    error_code=code,
                    stage="summary",
                )
            )
        return run

    # -------------------------------------------------------------- 读取与归因
    async def _load(self, run: Run) -> _Loaded:
        act = await self.acts.get(run.act_id)
        if act is None:
            raise NotFound("act", run.act_id)
        rec = await self.act_service.ensure_record(run.act_id)
        channel = await self.channels.get(run.channel_id)
        if channel is None:
            raise NotFound("channel", run.channel_id)
        seats = {s.id: s for s in await self.seats.by_channel(run.channel_id)}
        driver = next(s for s in seats.values() if s.role == "driver")
        infos = {i.seat_id: i for i in await self.digest_service.seat_infos(run.channel_id)}
        return _Loaded(
            act=act,
            record=rec,
            channel=channel,
            matrix=channel.permissions,
            driver_seat=driver,
            seats=seats,
            infos=infos,
            lineage=await self.acts.lineage_ids(run.act_id),
        )

    def _ctx(self, ld: _Loaded, run: Run, *, seat_id: SeatId | None = None) -> CallContext:
        # 用哪个模型由 Agent 实例按自己的有效配置决定（D-057），这里只给归因
        return CallContext(
            world_id=ld.channel.world_id,
            channel_id=run.channel_id,
            branch_id=run.branch_id,
            act_id=run.act_id,
            run_id=run.id,
            seat_id=seat_id,
            is_key_act=ld.record.is_key_act,
            cancel_check=lambda: self.coordinator.check(run.id),  # 工具循环里每步都能被取消
        )

    # -------------------------------------------------------------- 演出
    async def _perform(self, run: Run) -> None:
        # 只读：不开事务
        ld = await self._load(run)
        digest = await self.digest_service.build_digest(
            run.act_id, fact_limit=self.config.digest_fact_limit, recent=self.config.digest_recent_summaries
        )
        m = ld.matrix
        d = ld.record.direction
        plan = run.plan
        perform_main = any(ph.scope == "main" for ph in plan.phases)
        present_agents = [sid for sid in ld.record.present_seat_ids if sid in ld.seats]
        # ── 阶段 0：幕前（D-010）
        if perform_main and d is not None:
            await self._before_act(run, ld, digest, present_agents)
        # ── 阶段 1…n
        for pi, phase in enumerate(plan.phases):
            for rnd in range(1, phase.rounds + 1):
                if (
                    plan.options.director_every_round
                    and rnd > 1
                    and m.director_channel
                    and phase.scope == "main"
                    and d is not None
                ):
                    digest = await self.digest_service.build_digest(run.act_id)
                    await self._direct(run, ld, digest, present_agents, phase=phase, round_number=rnd)
                spoken: list[SeatId] = []
                while True:
                    seat_id = await self._next_seat(run, ld, phase, spoken)
                    if seat_id is None:
                        break
                    spoken.append(seat_id)
                    await self._turn(run, ld, pi, phase, rnd, seat_id)
                if plan.pause_each_round and (rnd < phase.rounds or pi < len(plan.phases) - 1):
                    await self._await(run, ld, pi, phase, rnd, ld.driver_seat.id, round_boundary=True)

    async def _before_act(self, run: Run, ld: _Loaded, digest: StateDigest, present_agents: Sequence[SeatId]) -> None:
        """幕前：幕前指令或障碍旁白；目的地式方向按需开场旁白。"""
        m = ld.matrix
        d = ld.record.direction
        if d is None:
            return
        if m.director_channel:
            await self._direct(run, ld, digest, present_agents)
        if not m.narrator:
            return
        # 旁白写在公屏上，人人听得见：只给众所周知的设定与公屏经过
        public = await self.digest_service.public_digest(run.act_id, digest, fact_limit=self.config.digest_fact_limit)
        if not m.director_channel and m.direction_kind == "obstacle":
            self.coordinator.check(run.id)
            text = await self._narrate(run, ld, "obstacle", d.text, public)
            await self._write(run, ld, "narration", Author.driver(), text, scope="main")
        if (
            open_with_narration(
                run.plan, narrator=m.narrator, direction_kind=m.direction_kind, granularity=d.granularity
            )
            and m.direction_kind == "destination"
        ):
            self.coordinator.check(run.id)
            scene = digest.scene
            hint = "；".join(d.hints) if d.hints else ""
            text = await self._narrate(run, ld, "scene_opening", f"{scene}\n{hint}".strip(), public)
            await self._write(run, ld, "narration", Author.driver(), text, scope="main")

    async def _narrate(self, run: Run, ld: _Loaded, kind: str, source_text: str, digest: StateDigest) -> str:
        """旁白边写边显示（D-070）：写在主公屏上，受众与落库后的旁白相同。"""
        unit = f"{run.id}:narration:{kind}"
        block = LiveBlock(
            unit_id=unit,
            block_id="narration",
            kind="narration",
            channel_id=run.channel_id,
            act_id=run.act_id,
            run_id=run.id,
            author_seat_id=None,
            audience_seat_ids=await self.channel_event_service.audience_of(
                self.cast_provider, channel_id=run.channel_id, act_id=run.act_id, kind="narration", author_seat_id=None
            ),
        )
        try:
            return await self.narrator.narrate(
                kind,
                source_text,
                digest,
                self._ctx(ld, run),
                on_draft=lambda text: self.block_drafts.update(block, text),
            )
        finally:
            self.block_drafts.end(unit)  # 写事务之前：草稿不会排在落库的事件之后

    async def _direct(
        self,
        run: Run,
        ld: _Loaded,
        digest: StateDigest,
        present: Sequence[SeatId],
        *,
        phase: Phase | None = None,
        round_number: int | None = None,
    ) -> None:
        """保留 present 位置参数兼容旧调用；实际收令者由当前主场计划决定。"""
        d = ld.record.direction
        if d is None:
            return
        # Only public scheduled turns constrain these notes; private phases and their members stay private.
        main_phases = [
            p for p in run.plan.phases if p.scope == "main" and p.rounds > 0 and (phase is None or p == phase)
        ]
        scheduled = list(
            dict.fromkeys(
                sid
                for p in main_phases
                for sid in p.seat_order
                if sid in ld.record.present_seat_ids
                and sid in ld.infos
                and sid in ld.seats
                and ld.seats[sid].occupant.kind != "vacant"
            )
        )
        stage = "幕前；以下合并列出各主场阶段安排的行动席位，各阶段依计划分别执行。"
        if phase is not None and round_number is not None:
            stage = f"当前主场第{round_number}轮开始前；以下是这一主场阶段的行动席位。"
        actors = "、".join(
            f"{ld.infos[sid].name}（{'等待人类操作' if ld.seats[sid].occupant.kind == 'human' else '自动角色回合'}）"
            for sid in scheduled
        )
        for sid in scheduled:
            seat = ld.seats[sid]
            if seat.occupant.kind == "human" and not run.plan.options.direct_human_seats:
                continue
            self.coordinator.check(run.id)
            info = ld.infos[sid]
            scoped = await self.digest_service.recipient_digest(
                run.act_id,
                info,
                digest,
                fact_limit=self.config.digest_fact_limit,
                history_event_limit=self.config.digest_history_event_limit,
                history_char_limit=self.config.digest_history_char_limit,
            )
            scoped = replace(
                scoped,
                director_execution_context=(
                    f"导演执行范围（仅供规划指令，不写进角色指令）：\n{stage}\n主场可行动席位：{actors}。\n"
                    "未列入这些席位的人物没有自动回应回合；幕中不会自动插入旁白或NPC回合。"
                    "人类席位的回应需要人类操作，不能保证自动发生。\n"
                    f"只给{info.name}自身可执行的意图；不能把未调度人物必须答话、出示或行动设为推进前提，"
                    "也不能让收令者代写其他人物的回应。"
                ),
            )
            # 与 HostedDirector 的实际配置一致；收令演员的席位模型不控制导演窗口。
            ctx = self._ctx(ld, run)
            agent = await self.agent_models.effective(run.channel_id, "director")
            spec = self.agent_models.context_model(agent, "director_instruct", ctx, key_act=ctx.is_key_act)

            def count_tokens(text: str, model_id: str = spec.id) -> int:
                return self.gateway.estimate_tokens(text, model_id)

            output_reserve = max(
                self.config.reserve_for_output,
                min(
                    spec.max_output_tokens or self.gateway.config.limits.default_max_output_tokens,
                    self.gateway.config.limits.default_max_output_tokens,
                ),
            )
            non_history = replace(scoped, visible_history_events=(), visible_history_omitted_events=0)
            fixed_text = "\n".join(
                (
                    agent.system_prompt(DirectorInstance.BASE),
                    d.text,
                    "；".join(p.function for p in d.placeholders),
                    info.name,
                    info.persona,
                    non_history.director_text(),
                )
            )
            # 现有估算器不是提供方精确分词；另留1024给基础指令、工具与schema。
            remaining = spec.context_window - output_reserve - count_tokens(fixed_text) - 1024
            scoped = bound_visible_history(
                scoped,
                event_limit=self.config.digest_history_event_limit,
                char_limit=self.config.digest_history_char_limit,
                token_limit=max(remaining, 0),
                count_tokens=count_tokens,
            )
            if remaining < 0:
                logger.warning("director digest has no history room run=%s model=%s", run.id, spec.id)
            unit = f"{run.id}:direction:{round_number or 0}:{sid}"
            # 指令写进 {驱动席, 收令者} 的导演子场次：受众就是这两个席位，与落库后的事件相同（INV-1）
            note_block = LiveBlock(
                unit_id=unit,
                block_id="direction_note",
                kind="direction_note",
                channel_id=run.channel_id,
                act_id=run.act_id,
                run_id=run.id,
                author_seat_id=None,
                recipient_seat_id=sid,
                sub_kind="director",
                audience_seat_ids=tuple(sorted({ld.driver_seat.id, sid})),
            )
            try:
                note = await self.director.instruct(
                    d,
                    scoped,
                    info,
                    self._ctx(ld, run),
                    on_draft=lambda text, block=note_block: self.block_drafts.update(block, text),
                )
            finally:
                self.block_drafts.end(unit)
            async with self.transaction():
                sub = await self.channel_event_service.ensure_sub_channel(
                    self.cast_provider,
                    channel_id=run.channel_id,
                    act_id=run.act_id,
                    kind="director",
                    member_seat_ids=[ld.driver_seat.id, sid],
                    opened_by="driver",
                    run_id=run.id,
                )
                await self.channel_event_service.append_event(
                    self.cast_provider,
                    channel_id=run.channel_id,
                    act_id=run.act_id,
                    kind="direction_note",
                    author=Author.driver(),
                    content=Content(text=note),
                    sub_channel_id=sub.id,
                    run_id=run.id,
                )
            logger.info("director instruction sent run=%s seat=%s", run.id, sid)

    async def _next_seat(self, run: Run, ld: _Loaded, phase: Phase, spoken: list[SeatId]) -> SeatId | None:
        order = [s for s in phase.seat_order if s in ld.seats and s not in spoken]
        order = [s for s in order if ld.seats[s].occupant.kind != "vacant"]
        if not order:
            return None
        if run.plan.turn_policy == "director_picks" and len(order) > 1:
            digest = await self.digest_service.build_digest(run.act_id)
            return await self.director.pick_next(digest, [ld.infos[s] for s in order], self._ctx(ld, run))
        return order[0]

    async def _progress(self, run: Run, pi: int, phase: Phase, rnd: int, seat_id: SeatId | None) -> Run:
        async with self.transaction():
            cur_run = await self.run_service.get_run(run.id)
            cur_run = replace(cur_run, cursor=RunCursor(phase_index=pi, round=rnd, seat_id=seat_id))
            await self.runs.save(cur_run)
            self.collector.collect(
                RunProgressed(
                    channel_id=run.channel_id,
                    branch_id=run.branch_id,
                    act_id=run.act_id,
                    run_id=run.id,
                    phase_index=pi,
                    phase_scope=phase.scope,
                    round=rnd,
                    seat_id=seat_id,
                )
            )
        return cur_run

    async def _await(
        self, run: Run, ld: _Loaded, pi: int, phase: Phase, rnd: int, seat_id: SeatId, *, round_boundary: bool = False
    ) -> tuple[str | None, SeatId | None]:
        async with self.transaction():
            cur_run = await self.run_service.get_run(run.id)
            cur_run = replace(
                cur_run,
                status="awaiting_human",
                cursor=RunCursor(phase_index=pi, round=rnd, seat_id=seat_id),
                awaiting=Awaiting(
                    seat_id=seat_id,
                    since=self.clock.now(),
                    options=("skip",) if round_boundary else ("skip", "let_agent"),
                    round_boundary=round_boundary,
                ),
            )
            await self.runs.save(cur_run)
            self.collector.collect(
                RunAwaitingHuman(
                    channel_id=run.channel_id,
                    branch_id=run.branch_id,
                    act_id=run.act_id,
                    run_id=run.id,
                    seat_id=seat_id,
                )
            )
        logger.info("run %s awaiting human seat=%s round_boundary=%s", run.id, seat_id, round_boundary)
        while True:
            action, seat = await self.coordinator.wait(run.id, timeout=1.0)
            if action is not None:
                return action, seat
            r = await self.run_service.get_run(run.id)
            if r.status in ("succeeded", "failed", "cancelled"):
                raise RunCancelledError(run.id)

    async def _turn(
        self, run: Run, ld: _Loaded, pi: int, phase: Phase, rnd: int, seat_id: SeatId, *, after_check: bool = False
    ) -> None:
        self.coordinator.check(run.id)
        await self._progress(run, pi, phase, rnd, seat_id)
        seat = ld.seats[seat_id]
        if seat.occupant.kind == "human":
            action, _ = await self._await(run, ld, pi, phase, rnd, seat_id)
            if action != "let_agent":
                return
        await self._agent_turn(run, ld, phase, seat_id, after_check=after_check, pi=pi, rnd=rnd)

    async def _turn_drafts(
        self, run: Run, unit: str, seat_id: SeatId, sub_id: SubChannelId | None
    ) -> Callable[[TurnDraft], None]:
        """演员回合的草稿回调（D-070）：念头只给本席位，台词与动作给落库后同样的受众（调模型之前算好，INV-1）。"""

        async def audience(kind: str) -> tuple[SeatId, ...]:
            return await self.channel_event_service.audience_of(
                self.cast_provider,
                channel_id=run.channel_id,
                act_id=run.act_id,
                kind=kind,
                author_seat_id=seat_id,
                sub_channel_id=sub_id,
            )

        heard, alone = await audience("speech"), await audience("inner_monologue")

        def show(draft: TurnDraft) -> None:
            blocks = [(f"inner:{i}", "inner_monologue", text, alone) for i, text in enumerate(draft.inner)]
            blocks += [(kind, kind, text, heard) for kind, text in (("speech", draft.speech), ("action", draft.action))]
            for block_id, kind, text, seats in blocks:
                if text:
                    block = LiveBlock(
                        unit_id=unit,
                        block_id=block_id,
                        kind=kind,
                        channel_id=run.channel_id,
                        act_id=run.act_id,
                        run_id=run.id,
                        author_seat_id=seat_id,
                        sub_channel_id=sub_id,
                        audience_seat_ids=seats,
                    )
                    self.block_drafts.update(block, text)

        return show

    async def _agent_turn(
        self, run: Run, ld: _Loaded, phase: Phase, seat_id: SeatId, *, after_check: bool, pi: int, rnd: int
    ) -> None:
        """每回合重新 hydrate（INV-2）；只读取数 → 模型 → 短写事务落事件。"""
        ctx = self._ctx(ld, run, seat_id=seat_id)
        agent = await self.agent_models.effective(run.channel_id, "actor", seat_id)
        spec = self.agent_models.context_model(agent, "actor_turn", ctx, key_act=ctx.is_key_act)
        from fireside_memory import Budget  # 延迟导入：memory 依赖 llm 的具体实现

        budget = Budget(
            model_id=spec.id,
            context_window=spec.context_window,
            reserve_for_output=min(self.config.reserve_for_output, max(256, spec.context_window // 4)),
        )
        # 只读：不开事务
        upto = await self.events.max_seq(run.act_id)
        hctx = await self.hydration.hydrate(seat_id, run.act_id, upto, budget, ctx)
        present = [ld.infos[s] for s in ld.record.present_seat_ids if s in ld.infos]
        ents = await self.digest_service.entity_index(ld.channel.world_id)
        scope_label = "公开场合"
        if phase.scope != "main":
            others = [ld.infos[s].name for s in phase.seat_order if s != seat_id and s in ld.infos]
            scope_label = f"与{'、'.join(others)}的私下谈话中"
        info = ld.infos[seat_id]
        sub_id = None if phase.scope == "main" else phase.scope
        unit = f"{run.id}:{pi}:{rnd}:{seat_id}{':after-check' if after_check else ''}"
        show = await self._turn_drafts(run, unit, seat_id, sub_id)
        lens = RepoSeatLens(
            acts=self.acts,
            entities=self.entities,
            channel_queries=self.channel_query_service,
            world_queries=self.world_query_service,
            digests=self.digest_service,
            seat_id=seat_id,
            entity_id=_entity_id(info),
            name=info.name,
            channel_id=run.channel_id,
            world_id=ld.channel.world_id,
            act_id=run.act_id,
            upto_seq=upto,
            surroundings=(
                f"当前交流范围：{scope_label}。\n{participating_cast_text('、'.join(p.name for p in present))}"
            ),
        )
        occ = ld.seats[seat_id].occupant
        hints = TurnHints(
            is_key_act=ld.record.is_key_act,
            persona_kind=occ.persona_kind or ld.matrix.agent_persona_kind,
            player_persona=(occ.player_persona.__dict__ if occ.player_persona else None),
            after_check_result=after_check,
            scope_label=scope_label,
            allow_check=ld.matrix.adjudication,
            allow_private_request=ld.matrix.private_channel and phase.scope == "main",
            present=present,
            entity_index=ents,
            lens=lens,
            on_draft=show,
        )
        self.coordinator.check(run.id)
        try:
            out: TurnResult = await self.actor.take_turn(hctx, ld.infos[seat_id], hints, ctx)
        finally:
            self.block_drafts.end(unit)  # 写事务之前：草稿不会排在落库的事件之后
        self.coordinator.check(run.id)
        structured = await self._valid_triple(out.structured, ld.channel.world_id)
        check_result = False
        async with self.transaction():
            # 先写念头、再写言行（20-agents.md §4.2）；念头的受众只有本席位
            for thought in out.inner_monologues:
                if thought.strip():
                    await self.channel_event_service.append_event(
                        self.cast_provider,
                        channel_id=run.channel_id,
                        act_id=run.act_id,
                        kind="inner_monologue",
                        author=Author.seat(seat_id),
                        content=Content(text=thought.strip()),
                        sub_channel_id=sub_id,
                        run_id=run.id,
                    )
            for kind, text in (("speech", out.speech), ("action", out.action)):
                if text:
                    await self.channel_event_service.append_event(
                        self.cast_provider,
                        channel_id=run.channel_id,
                        act_id=run.act_id,
                        kind=kind,
                        author=Author.seat(seat_id),
                        content=Content(
                            text=text, structured=structured if kind == "action" or not out.action else None
                        ),
                        sub_channel_id=sub_id,
                        run_id=run.id,
                    )
            if out.request_sub_channel:
                req = out.request_sub_channel
                with_ids = [s for s in req.get("with_seat_ids", []) if s in ld.record.present_seat_ids]
                try:
                    await self.channel_event_service.request_sub_channel(
                        self.cast_provider,
                        self.entity_probe,
                        channel_id=run.channel_id,
                        act_id=run.act_id,
                        requester_seat_id=seat_id,
                        kind=req.get("kind", "private"),
                        with_seat_ids=with_ids,
                        run_id=run.id,
                    )
                except DomainError as exc:
                    logger.info("sub channel request from %s dropped: %s", seat_id, exc.code)
            if out.check_request:
                check_result = await self._adjudicate(run, ld, seat_id, out.check_request)
        logger.info(
            "agent turn done run=%s seat=%s inner=%d speech=%s action=%s check=%s",
            run.id,
            seat_id,
            len(out.inner_monologues),
            bool(out.speech),
            bool(out.action),
            bool(out.check_request),
        )
        if check_result and run.plan.options.resolve_after_check and not after_check:
            await self._agent_turn(run, ld, phase, seat_id, after_check=True, pi=pi, rnd=rnd)

    async def _valid_triple(self, t: dict[str, Any] | None, world_id: WorldId) -> Triple | None:
        """*t* 是模型受限输出里的三元组 JSON（开放结构）：形状 / 谓词 / 实体不合格一律丢弃。"""
        if not t:
            return None
        try:
            triple = Triple.from_dict(t)
            if triple is None:
                return None
            self.registry.validate(triple)
            for eid in (triple.subject, triple.object_entity):
                if eid:
                    e = await self.entities.get(eid)
                    if e is None or e.world_id != world_id:
                        return None
            return triple
        except DomainError as exc:
            logger.debug("agent triple dropped: %s", exc.message)
            return None

    async def _adjudicate(self, run: Run, ld: _Loaded, seat_id: SeatId, req: dict[str, Any]) -> bool:
        """TRPG：check_request（模型输出的 JSON）走裁定；矩阵关闭则只记日志、回合继续（AC-ADJ-03）。"""
        if not ld.matrix.adjudication:
            logger.info("check request from seat %s ignored: adjudication off (E_PERMISSION_MATRIX)", seat_id)
            return False
        import fireside_adjudication as adj

        seed_src = f"{run.id}:{await self.events.max_seq(run.act_id)}"
        seed = int(hashlib.sha256(seed_src.encode()).hexdigest()[:12], 16)
        rng = adj.SeededRng(seed if self.config.deterministic_dice else secrets.randbits(48))
        mods = tuple(
            adj.Modifier(label=m.get("label", ""), value=int(m.get("value", 0))) for m in req.get("modifiers", [])
        )
        request = adj.CheckRequest(
            actor_seat_id=seat_id,
            skill=req.get("skill", ""),
            intent=req.get("intent", ""),
            difficulty=req.get("difficulty"),
            modifiers=mods,
        )
        settings = ld.channel.settings.adjudication
        try:
            await self.adjudication_service.adjudicate(
                self.cast_provider,
                self.entity_probe,
                channel_id=run.channel_id,
                act_id=run.act_id,
                request=request,
                rng=rng,
                engine_name=settings.rules_engine,
                reveal=settings.reveal,
                run_id=run.id,
            )
        except DomainError as exc:
            logger.warning("adjudication failed for seat %s: %s", seat_id, exc.code)
            return False
        return True

    async def _write(
        self, run: Run, ld: _Loaded, kind: str, author: Author, text: str, *, scope: Literal["main"] | SubChannelId
    ) -> None:
        async with self.transaction():
            await self.channel_event_service.append_event(
                self.cast_provider,
                channel_id=run.channel_id,
                act_id=run.act_id,
                kind=kind,
                author=author,
                content=Content(text=text),
                sub_channel_id=None if scope == "main" else scope,
                run_id=run.id,
            )

    # -------------------------------------------------------------- 总结
    async def _summary_stage(self, run_id: RunId) -> None:
        # 只读：不开事务
        run = await self.run_service.get_run(run_id)
        ld = await self._load(run)
        # 念头不是世界里发生的事，不产生设定候选（20-agents.md §5）
        events = [
            e for e in await self.channel_query_service.author_view_events([run.act_id]) if e.kind not in INNER_KINDS
        ]
        facts = await self.world_query_service.effective_on_lineage(ld.channel.world_id, ld.channel.id, ld.lineage)
        digest = await self.digest_service.build_digest(run.act_id)
        raw: Summary = await self.summarizer.summarize(ld.record.direction, events, facts, digest, self._ctx(ld, run))
        private_ids = [e.id for e in events if e.kind in NON_EVIDENCE_KINDS]
        summary = validate_summary(raw, [e.id for e in events], [f.id for f in facts], private_event_ids=private_ids)
        drafts = []
        for c in summary.candidates:
            structured = await self._valid_triple(c.structured.to_dict() if c.structured else None, ld.channel.world_id)
            drafts.append(
                CandidateDraft(
                    statement=c.statement,
                    structured=structured,
                    gate1_reason=c.gate1_reason,
                    source_event_ids=tuple(c.source_event_ids),
                )
            )
        semantic = ld.channel.settings.semantic_conflicts
        judge: SemanticConflictJudge | None = None
        retrieval: Retrieval | None = None
        if semantic:
            judge, retrieval = await self._precompute_semantic(ld, run, drafts, facts)
        async with self.transaction():
            # 重生成：替换旧总结，旧 pending 候选标记为 discarded（已采纳 / 已裁决的保留）
            for old in await self.candidates.list_for_act(run.act_id):
                if old.status in ("pending", "conflicted"):
                    try:
                        await self.decision_service.discard(old.id)
                    except DomainError:
                        logger.debug("old candidate %s not discardable", old.id)
            registered = await self.candidate_register_service.register_candidates(
                run.act_id,
                drafts,
                semantic_enabled=semantic,
                judge=judge,
                retrieval=retrieval,
            )
            sketches = tuple(
                CandidateSketch(
                    candidate_id=c.id,
                    statement=c.statement,
                    structured=c.structured,
                    gate1_reason=c.gate1_reason,
                    source_event_ids=tuple(c.source_event_ids),
                )
                for c in registered
            )
            rec = await self.act_service.ensure_record(run.act_id)
            await self.act_records.save(replace(rec, summary=replace(summary, candidates=sketches)))
            self.collector.collect(SummaryReady(channel_id=run.channel_id, act_id=run.act_id))
        logger.info(
            "summary ready act=%s candidates=%d facts_invoked=%d", run.act_id, len(sketches), len(summary.facts_invoked)
        )

    async def _precompute_semantic(
        self, ld: _Loaded, run: Run, drafts: Sequence[CandidateDraft], facts: Sequence[Fact]
    ) -> tuple[_ReplayJudge, _ReplayRetrieval]:
        """语义冲突的模型调用在写事务之外完成，写事务里只回放（CONVENTIONS §3）。"""
        by_id = {f.id: f for f in facts}
        ids = list(by_id)
        verdicts: dict[str, list[SemanticVerdict]] = {}
        similar: dict[str, list[FactId]] = {}
        for d in drafts:
            try:
                hit = list(await self.retrieval.similar_facts(ld.channel.world_id, d.statement, 8, ids))
                similar[d.statement] = hit
                probe = _provisional_candidate(ld, d, self.clock)
                verdicts[d.statement] = list(
                    await self.semantic_judge.judge(
                        probe, [by_id[i] for i in hit if i in by_id], attribution=self._ctx(ld, run)
                    )
                )
            except Exception:  # noqa: BLE001 - 语义检测失败只记日志，不阻塞总结
                logger.warning("semantic conflict pre-check failed for %r", d.statement, exc_info=True)
        return _ReplayJudge(verdicts), _ReplayRetrieval(similar)


def _provisional_candidate(ld: _Loaded, d: CandidateDraft, clock: Clock) -> FactCandidate:
    """预计算时候选尚未落库：给判定器一个只带说法与三元组的临时候选（判定器只读这两项）。"""
    return FactCandidate(
        id=new_candidate_id(),
        act_id=ld.act.id,
        channel_id=ld.channel.id,
        world_id=ld.channel.world_id,
        statement=d.statement,
        structured=d.structured,
        gate1_reason=d.gate1_reason,
        source_event_ids=d.source_event_ids,
        author_role="system",
        default_layer="channel",
        created_at=clock.now(),
    )


class _ReplayJudge:
    def __init__(self, verdicts: dict[str, list[SemanticVerdict]]) -> None:
        self.verdicts = verdicts

    async def judge(
        self, candidate: FactCandidate, existing: Sequence[Fact], *, attribution: ModelAttribution
    ) -> list[SemanticVerdict]:
        allowed = {f.id for f in existing}
        return [v for v in self.verdicts.get(candidate.statement, []) if v.existing_fact_id in allowed]


class _ReplayRetrieval:
    def __init__(self, results: dict[str, list[FactId]]) -> None:
        self.results = results

    async def similar_facts(
        self, world_id: WorldId, text: str, k: int, candidate_fact_ids: Sequence[FactId]
    ) -> list[FactId]:
        allowed = set(candidate_fact_ids)
        return [i for i in self.results.get(text, []) if i in allowed][:k]
