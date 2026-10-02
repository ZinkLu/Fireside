"""推演运行（07-rehearsal.md §2.3 / §4.2–4.6）。

- ``start_run`` / ``human_turn`` / ``skip_turn`` / ``request_cancel`` 是短事务用例（uow 第一参数）。
- ``RunExecutor.execute(run_id)`` 在后台线程里执行：每回合"只读 UoW 取数 + hydrate → 模型 → 写 UoW 落事件"，
  模型调用绝不发生在写事务内；失败 / 取消按 run_id 回滚本 run 的事件与空子 channel。
- ``RunCoordinator`` 是进程内的唤醒 / 取消信号（每个 run 一个 threading.Event），由组合根持有并注入，
  不是模块级可变状态（V-2c）。
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import fireside_curation as cur
from fireside_channel.application import events as ch_events
from fireside_channel.application.queries import author_view_events
from fireside_channel.domain.model import Author, Content
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import (
    RunAwaitingHuman,
    RunCancelled,
    RunFailed,
    RunProgressed,
    RunStarted,
    RunSucceeded,
    SummaryReady,
)
from fireside_kernel.ids import new_run_id
from fireside_kernel.triple import Triple
from fireside_llm import CallContext
from fireside_world.application.queries import effective_on_lineage
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry

from fireside_rehearsal.application import preconditions
from fireside_rehearsal.application.acts import ensure_record
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_rehearsal.application.digest import INNER_KINDS, build_digest, entity_index, seat_infos
from fireside_rehearsal.application.lenses import UowSeatLens
from fireside_rehearsal.config import RehearsalConfig
from fireside_rehearsal.domain.model import (
    ActPlan,
    Awaiting,
    CandidateSketch,
    Phase,
    Run,
    RunCursor,
    RunError,
    Summary,
    Usage,
)
from fireside_rehearsal.domain.ports import SeatInfo, TurnHints, TurnResult
from fireside_rehearsal.domain.rules import default_plan, open_with_narration, validate_summary

logger = logging.getLogger(__name__)


class RunCancelledError(Exception):
    pass


# ------------------------------------------------------------------ 协调器
@dataclass
class _RunSignal:
    wake: threading.Event = field(default_factory=threading.Event)
    cancelled: bool = False
    action: str | None = None  # human_done | skip | let_agent
    action_seat: str | None = None


class RunCoordinator:
    """进程内：每个活动 run 一个信号。人类回合 / 跳过 / 取消唤醒执行器。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._signals: dict[str, _RunSignal] = {}

    def register(self, run_id: str) -> None:
        with self._lock:
            self._signals.setdefault(run_id, _RunSignal())

    def unregister(self, run_id: str) -> None:
        with self._lock:
            self._signals.pop(run_id, None)

    def is_registered(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._signals

    def _sig(self, run_id: str) -> _RunSignal:
        with self._lock:
            return self._signals.setdefault(run_id, _RunSignal())

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            sig = self._signals.get(run_id)
        if sig is None:
            return False
        sig.cancelled = True
        sig.wake.set()
        logger.info("run cancel requested run=%s", run_id)
        return True

    def is_cancelled(self, run_id: str) -> bool:
        with self._lock:
            sig = self._signals.get(run_id)
        return bool(sig and sig.cancelled)

    def signal(self, run_id: str, action: str, seat_id: str | None = None) -> None:
        sig = self._sig(run_id)
        sig.action, sig.action_seat = action, seat_id
        sig.wake.set()
        logger.debug("run %s signalled action=%s seat=%s", run_id, action, seat_id)

    def wait(self, run_id: str, timeout: float | None = None) -> tuple[str | None, str | None]:
        sig = self._sig(run_id)
        sig.wake.wait(timeout)
        sig.wake.clear()
        if sig.cancelled:
            raise RunCancelledError(run_id)
        action, seat = sig.action, sig.action_seat
        sig.action = sig.action_seat = None
        return action, seat

    def check(self, run_id: str) -> None:
        if self.is_cancelled(run_id):
            raise RunCancelledError(run_id)


# ------------------------------------------------------------------ 短事务用例
def get_run(uow: Any, run_id: str) -> Run:
    r = uow.runs.get(run_id)
    if r is None:
        raise NotFound("run", run_id)
    return r


def start_run(
    uow: Any,
    act_id: str,
    *,
    plan: ActPlan | None = None,
    summary_only: bool = False,
    sub_channel_id: str | None = None,
    rounds: int | None = None,
    max_rounds: int = 20,
) -> Run:
    act = uow.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    active = uow.runs.active_for_branch(act.branch_id)
    if active is not None:
        raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"run_id": active.id})
    rec = ensure_record(uow, act_id)
    channel = uow.channels.get(act.channel_id)
    if summary_only:
        plan = ActPlan(phases=())
    elif sub_channel_id:
        sub = uow.sub_channels.get(sub_channel_id)
        if sub is None or sub.act_id != act_id or sub.status != "open":
            raise ValidationError("只能在本幕进行中的私下场次里推演")
        driver = uow.seats.driver_seat(act.channel_id)
        members = tuple(m for m in sub.member_seat_ids if m != driver.id)
        plan = ActPlan(phases=(Phase(scope=sub_channel_id, rounds=rounds or 1, seat_order=members),))
    else:
        preconditions.require(uow, act_id, "run")
        plan = plan or rec.plan or default_plan(rec.present_seat_ids, rounds=channel.settings.rounds_default)
        if not plan.phases:
            plan = replace(plan, phases=default_plan(rec.present_seat_ids, rounds=plan.rounds_default).phases)
    for ph in plan.phases:
        if ph.rounds < 1 or ph.rounds > max_rounds:
            raise ValidationError(f"轮数应在 1–{max_rounds} 之间")
        if ph.scope != "main":
            sub = uow.sub_channels.get(ph.scope)
            if sub is None or sub.act_id != act_id or sub.status != "open":
                raise ValidationError("计划里的私下场次不属于本幕或已结束", {"scope": ph.scope})
    run = Run(
        id=new_run_id(),
        act_id=act_id,
        channel_id=act.channel_id,
        branch_id=act.branch_id,
        status="queued",
        plan=plan,
        created_at=uow.clock.now(),
    )
    uow.runs.add(run)
    if not summary_only and not sub_channel_id:
        uow.act_records.save(replace(rec, plan=plan))
    logger.info("run queued run=%s act=%s phases=%d summary_only=%s", run.id, act_id, len(plan.phases), summary_only)
    return run


def human_turn(uow: Any, run_id: str, seat_id: str, *, speech: str | None = None, action: str | None = None) -> Run:
    run = get_run(uow, run_id)
    if run.status != "awaiting_human" or run.awaiting is None or run.awaiting.seat_id != seat_id:
        raise PreconditionFailed(ErrorCode.E_RUN_NOT_AWAITING, "现在还没轮到这个席位")
    if not (speech or "").strip() and not (action or "").strip():
        raise ValidationError("说点什么或做点什么")
    act = uow.acts.get(run.act_id)
    scope = _phase_scope(run)
    cast = UowCastProvider(uow)
    for kind, text in (("speech", speech), ("action", action)):
        if text and text.strip():
            ch_events.append_event(
                uow,
                cast,
                channel_id=act.channel_id,
                act_id=act.id,
                kind=kind,
                author=Author.seat(seat_id),
                content=Content(text=text.strip()),
                sub_channel_id=None if scope == "main" else scope,
                run_id=run.id,
            )
    run = replace(run, status="running", awaiting=None)
    uow.runs.save(run)
    logger.info("human turn run=%s seat=%s", run_id, seat_id)
    return run


def skip_turn(uow: Any, run_id: str, seat_id: str, mode: str) -> Run:
    run = get_run(uow, run_id)
    if run.status != "awaiting_human" or run.awaiting is None or run.awaiting.seat_id != seat_id:
        raise PreconditionFailed(ErrorCode.E_RUN_NOT_AWAITING, "现在还没轮到这个席位")
    if mode not in ("skip", "let_agent"):
        raise ValidationError("跳过方式只能是跳过或让 Agent 代演")
    if mode == "let_agent" and run.awaiting.round_boundary:
        raise ValidationError("轮间暂停只能继续")
    run = replace(run, status="running", awaiting=None)
    uow.runs.save(run)
    logger.info("skip turn run=%s seat=%s mode=%s", run_id, seat_id, mode)
    return run


def _phase_scope(run: Run) -> str:
    if run.cursor and run.plan.phases and run.cursor.phase_index < len(run.plan.phases):
        return run.plan.phases[run.cursor.phase_index].scope
    return "main"


def rollback_run(
    uow: Any, run: Run, code: str, *, stage: str = "perform", message: str = "", status: str = "failed"
) -> Run:
    """删除本 run 的事件与空子 channel；账本保留（AC-REH-04）。"""
    act = uow.acts.get(run.act_id)
    if act is not None and act.status == "draft":
        ch_events.delete_run_events(uow, UowCastProvider(uow), run.act_id, run.id)
    usage = _ledger_usage(uow, run.id)
    run = replace(
        run,
        status=status,
        awaiting=None,
        usage=usage,  # type: ignore[arg-type]
        error=RunError(code=code, message=message, stage=stage),  # type: ignore[arg-type]
        ended_at=uow.clock.now(),
    )
    uow.runs.save(run)
    _add_usage_to_record(uow, run.act_id, usage)
    ev_kwargs = {"channel_id": run.channel_id, "branch_id": run.branch_id, "act_id": run.act_id, "run_id": run.id}
    if status == "cancelled":
        uow.collect(RunCancelled(**ev_kwargs))
    else:
        uow.collect(RunFailed(**ev_kwargs, error_code=code, stage=stage))
    logger.info("run rolled back run=%s status=%s code=%s stage=%s", run.id, status, code, stage)
    return run


def _ledger_usage(uow: Any, run_id: str) -> Usage:
    """守恒（AC-REH-08）：run.usage 从账本重算，而不是自己累加。"""
    try:
        agg = uow.usage.sum_by_run(run_id)
    except Exception:  # noqa: BLE001
        logger.debug("ledger not available for run %s", run_id, exc_info=True)
        return Usage()
    if agg is None:
        return Usage()
    g = (lambda k: agg.get(k, 0)) if isinstance(agg, dict) else (lambda k: getattr(agg, k, 0))
    return Usage(
        calls=int(g("calls") or 0),
        tokens_in=int(g("tokens_in") or 0),
        tokens_out=int(g("tokens_out") or 0),
        cost_usd_micros=int(g("cost_usd_micros") or 0),
    )


def _add_usage_to_record(uow: Any, act_id: str, usage: Usage) -> None:
    rec = uow.act_records.get(act_id)
    act = uow.acts.get(act_id)
    if rec is not None and act is not None and act.status == "draft":
        uow.act_records.save(replace(rec, usage=rec.usage + usage))


def request_cancel(uow: Any, run_id: str, coordinator: RunCoordinator) -> Run:
    """取消：有执行器则发信号（执行器回滚）；无执行器（重启后残留）直接回滚。终态幂等。"""
    run = get_run(uow, run_id)
    if run.status in ("succeeded", "failed", "cancelled"):
        return run
    if coordinator.cancel(run_id):
        return run
    return rollback_run(uow, run, ErrorCode.E_CANCELLED.value, status="cancelled")


def recover_interrupted(uow: Any) -> list[str]:
    """进程重启：running / awaiting_human / queued → 回滚 + failed(E_INTERRUPTED)（AC-STO-06）。"""
    out = []
    for run in uow.runs.all_active():
        rollback_run(uow, run, ErrorCode.E_INTERRUPTED.value, message="进程重启时中断")
        out.append(run.id)
    for t in uow.advance_tasks.active():
        uow.advance_tasks.save(
            replace(t, status="failed", error=RunError(code=ErrorCode.E_INTERRUPTED.value), updated_at=uow.clock.now())
        )
        out.append(t.id)
    if out:
        logger.warning("recovered %d interrupted run(s)/task(s): %s", len(out), out)
    return out


# ------------------------------------------------------------------ 执行器
@dataclass
class Agents:
    actor: Any
    director: Any
    narrator: Any
    summary: Any
    assistant: Any = None
    driver: Any = None


@dataclass
class _Loaded:
    act: Any
    record: Any
    channel: Any
    matrix: Any
    driver_seat: Any
    seats: dict[str, Any]
    infos: dict[str, SeatInfo]
    lineage: list[str]


class RunExecutor:
    def __init__(
        self,
        *,
        uow_factory: Callable[..., Any],
        gateway: Any,
        hydration: Any,
        agents: Agents,
        coordinator: RunCoordinator,
        config: RehearsalConfig | None = None,
        registry: PredicateRegistry = DEFAULT_REGISTRY,
        semantic_judge: Any = None,
        retrieval: Any = None,
        on_summary: Callable[[str], None] | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.gateway = gateway
        self.hydration = hydration
        self.agents = agents
        self.coordinator = coordinator
        self.config = config or RehearsalConfig()
        self.registry = registry
        self.semantic_judge = semantic_judge
        self.retrieval = retrieval
        self.on_summary = on_summary

    # -------------------------------------------------------------- 入口
    def execute(self, run_id: str) -> Run:
        self.coordinator.register(run_id)
        try:
            return self._execute(run_id)
        finally:
            self.coordinator.unregister(run_id)

    def _execute(self, run_id: str) -> Run:
        with self.uow_factory() as u:
            run = get_run(u, run_id)
            if run.status != "queued":
                logger.info("run %s is %s; executor exits", run_id, run.status)
                return run
            first = u.events.max_seq(run.act_id) + 1
            run = replace(run, status="running", started_at=u.clock.now(), first_seq=first)
            u.runs.save(run)
            u.collect(RunStarted(channel_id=run.channel_id, branch_id=run.branch_id, act_id=run.act_id, run_id=run.id))
            u.commit()
        logger.info("run started run=%s act=%s", run.id, run.act_id)
        try:
            if run.plan.phases:
                self._perform(run)
        except RunCancelledError:
            return self._finish_rollback(run_id, ErrorCode.E_CANCELLED.value, "cancelled")
        except DomainError as exc:
            logger.warning("run %s failed in perform stage: %s %s", run_id, exc.code, exc.message)
            return self._finish_rollback(run_id, exc.code.value, "failed", exc.message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("run %s crashed in perform stage", run_id)
            return self._finish_rollback(run_id, ErrorCode.E_INTERNAL.value, "failed", str(exc))
        try:
            self.coordinator.check(run_id)
            self._summary_stage(run_id)
        except RunCancelledError:
            return self._finish_rollback(run_id, ErrorCode.E_CANCELLED.value, "cancelled")
        except DomainError as exc:
            logger.warning("run %s failed in summary stage: %s", run_id, exc.code)
            return self._fail_summary(run_id, exc.code.value, exc.message)
        except Exception as exc:  # noqa: BLE001
            logger.exception("run %s crashed in summary stage", run_id)
            return self._fail_summary(run_id, ErrorCode.E_INTERNAL.value, str(exc))
        with self.uow_factory() as u:
            run = get_run(u, run_id)
            usage = _ledger_usage(u, run_id)
            run = replace(
                run,
                status="succeeded",
                last_seq=u.events.max_seq(run.act_id),
                usage=usage,
                ended_at=u.clock.now(),
                awaiting=None,
            )
            u.runs.save(run)
            _add_usage_to_record(u, run.act_id, usage)
            u.collect(
                RunSucceeded(channel_id=run.channel_id, branch_id=run.branch_id, act_id=run.act_id, run_id=run.id)
            )
            u.commit()
        logger.info("run succeeded run=%s usage=%s", run_id, usage)
        if self.on_summary:
            try:
                self.on_summary(run.act_id)
            except Exception:  # noqa: BLE001 - 事后提醒失败只记日志
                logger.warning("post-summary hook failed for act %s", run.act_id, exc_info=True)
        return run

    def _finish_rollback(self, run_id: str, code: str, status: str, message: str = "") -> Run:
        with self.uow_factory() as u:
            run = get_run(u, run_id)
            run = rollback_run(u, run, code, status=status, message=message)
            u.commit()
        return run

    def _fail_summary(self, run_id: str, code: str, message: str) -> Run:
        """总结阶段失败不回滚演出事件（D-033）。"""
        with self.uow_factory() as u:
            run = get_run(u, run_id)
            usage = _ledger_usage(u, run_id)
            run = replace(
                run,
                status="failed",
                awaiting=None,
                usage=usage,
                last_seq=u.events.max_seq(run.act_id),
                error=RunError(code=code, message=message, stage="summary"),
                ended_at=u.clock.now(),
            )
            u.runs.save(run)
            _add_usage_to_record(u, run.act_id, usage)
            u.collect(
                RunFailed(
                    channel_id=run.channel_id,
                    branch_id=run.branch_id,
                    act_id=run.act_id,
                    run_id=run.id,
                    error_code=code,
                    stage="summary",
                )
            )
            u.commit()
        return run

    # -------------------------------------------------------------- 读取与归因
    def _load(self, u: Any, run: Run) -> _Loaded:
        act = u.acts.get(run.act_id)
        rec = ensure_record(u, run.act_id)
        channel = u.channels.get(run.channel_id)
        seats = {s.id: s for s in u.seats.by_channel(run.channel_id)}
        driver = next(s for s in seats.values() if s.role == "driver")
        infos = {i.seat_id: i for i in seat_infos(u, run.channel_id)}
        return _Loaded(
            act=act,
            record=rec,
            channel=channel,
            matrix=channel.permissions,
            driver_seat=driver,
            seats=seats,
            infos=infos,
            lineage=u.acts.lineage_ids(run.act_id),
        )

    def _ctx(
        self, ld: _Loaded, run: Run, *, seat_id: str | None = None, purpose_override: str | None = None
    ) -> CallContext:
        tier_overrides = dict(ld.channel.settings.tier_overrides or {})
        model_override = None
        if seat_id and seat_id in ld.seats:
            occ = ld.seats[seat_id].occupant
            if occ.model_tier_override:
                if occ.model_tier_override in ("strong", "standard", "cheap", "local"):
                    tier_overrides[purpose_override or "actor_turn"] = occ.model_tier_override
                else:
                    model_override = occ.model_tier_override
        return CallContext(
            world_id=ld.channel.world_id,
            channel_id=run.channel_id,
            branch_id=run.branch_id,
            act_id=run.act_id,
            run_id=run.id,
            seat_id=seat_id,
            is_key_act=ld.record.is_key_act,
            model_override=model_override,
            tier_overrides=tier_overrides or None,
            cancel_check=lambda: self.coordinator.check(run.id),  # 工具循环里每步都能被取消
        )

    # -------------------------------------------------------------- 演出
    def _perform(self, run: Run) -> None:
        with self.uow_factory(readonly=True) as u:
            ld = self._load(u, run)
            digest = build_digest(
                u, run.act_id, fact_limit=self.config.digest_fact_limit, recent=self.config.digest_recent_summaries
            )
        m = ld.matrix
        d = ld.record.direction
        plan = run.plan
        perform_main = any(ph.scope == "main" for ph in plan.phases)
        present_agents = [sid for sid in ld.record.present_seat_ids if sid in ld.seats]
        # ── 阶段 0：幕前（D-010）
        if perform_main and d is not None:
            if m.director_channel:
                self._direct(run, ld, digest, present_agents)
            elif m.direction_kind == "obstacle" and m.narrator:
                self.coordinator.check(run.id)
                text = self.agents.narrator.narrate("obstacle", d.text, digest, self._ctx(ld, run))
                self._write(run, ld, "narration", Author.driver(), text, scope="main")
            if (
                open_with_narration(
                    plan, narrator=m.narrator, direction_kind=m.direction_kind, granularity=d.granularity
                )
                and m.direction_kind == "destination"
            ):
                self.coordinator.check(run.id)
                scene = digest.scene
                hint = "；".join(d.hints) if d.hints else ""
                text = self.agents.narrator.narrate(
                    "scene_opening", f"{scene}\n{hint}".strip(), digest, self._ctx(ld, run)
                )
                self._write(run, ld, "narration", Author.driver(), text, scope="main")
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
                    with self.uow_factory(readonly=True) as u:
                        digest = build_digest(u, run.act_id)
                    self._direct(run, ld, digest, present_agents)
                spoken: list[str] = []
                while True:
                    seat_id = self._next_seat(run, ld, phase, spoken)
                    if seat_id is None:
                        break
                    spoken.append(seat_id)
                    self._turn(run, ld, pi, phase, rnd, seat_id)
                if plan.pause_each_round and (rnd < phase.rounds or pi < len(plan.phases) - 1):
                    self._await(run, ld, pi, phase, rnd, ld.driver_seat.id, round_boundary=True)

    def _direct(self, run: Run, ld: _Loaded, digest: Any, present: Sequence[str]) -> None:
        d = ld.record.direction
        for sid in present:
            seat = ld.seats[sid]
            if seat.occupant.kind == "vacant":
                continue
            if seat.occupant.kind == "human" and not run.plan.options.direct_human_seats:
                continue
            self.coordinator.check(run.id)
            note = self.agents.director.instruct(d, digest, ld.infos[sid], self._ctx(ld, run))
            with self.uow_factory() as u:
                sub = ch_events.ensure_sub_channel(
                    u,
                    UowCastProvider(u),
                    channel_id=run.channel_id,
                    act_id=run.act_id,
                    kind="director",
                    member_seat_ids=[ld.driver_seat.id, sid],
                    opened_by="driver",
                    run_id=run.id,
                )
                ch_events.append_event(
                    u,
                    UowCastProvider(u),
                    channel_id=run.channel_id,
                    act_id=run.act_id,
                    kind="direction_note",
                    author=Author.driver(),
                    content=Content(text=note),
                    sub_channel_id=sub.id,
                    run_id=run.id,
                )
                u.commit()
            logger.info("director instruction sent run=%s seat=%s", run.id, sid)

    def _next_seat(self, run: Run, ld: _Loaded, phase: Phase, spoken: list[str]) -> str | None:
        order = [s for s in phase.seat_order if s in ld.seats and s not in spoken]
        order = [s for s in order if ld.seats[s].occupant.kind != "vacant"]
        if not order:
            return None
        if run.plan.turn_policy == "director_picks" and len(order) > 1:
            with self.uow_factory(readonly=True) as u:
                digest = build_digest(u, run.act_id)
            return self.agents.director.pick_next(digest, [ld.infos[s] for s in order], self._ctx(ld, run))
        return order[0]

    def _progress(self, run: Run, pi: int, phase: Phase, rnd: int, seat_id: str | None) -> Run:
        with self.uow_factory() as u:
            cur_run = get_run(u, run.id)
            cur_run = replace(cur_run, cursor=RunCursor(phase_index=pi, round=rnd, seat_id=seat_id))
            u.runs.save(cur_run)
            u.collect(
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
            u.commit()
        return cur_run

    def _await(
        self, run: Run, ld: _Loaded, pi: int, phase: Phase, rnd: int, seat_id: str, *, round_boundary: bool = False
    ) -> tuple[str | None, str | None]:
        with self.uow_factory() as u:
            cur_run = get_run(u, run.id)
            cur_run = replace(
                cur_run,
                status="awaiting_human",
                cursor=RunCursor(phase_index=pi, round=rnd, seat_id=seat_id),
                awaiting=Awaiting(
                    seat_id=seat_id,
                    since=u.clock.now(),
                    options=("skip",) if round_boundary else ("skip", "let_agent"),
                    round_boundary=round_boundary,
                ),
            )
            u.runs.save(cur_run)
            u.collect(
                RunAwaitingHuman(
                    channel_id=run.channel_id,
                    branch_id=run.branch_id,
                    act_id=run.act_id,
                    run_id=run.id,
                    seat_id=seat_id,
                )
            )
            u.commit()
        logger.info("run %s awaiting human seat=%s round_boundary=%s", run.id, seat_id, round_boundary)
        while True:
            action, seat = self.coordinator.wait(run.id, timeout=1.0)
            if action is not None:
                return action, seat
            with self.uow_factory(readonly=True) as u:
                r = get_run(u, run.id)
            if r.status in ("succeeded", "failed", "cancelled"):
                raise RunCancelledError(run.id)

    def _turn(
        self, run: Run, ld: _Loaded, pi: int, phase: Phase, rnd: int, seat_id: str, *, after_check: bool = False
    ) -> None:
        self.coordinator.check(run.id)
        self._progress(run, pi, phase, rnd, seat_id)
        seat = ld.seats[seat_id]
        if seat.occupant.kind == "human":
            action, _ = self._await(run, ld, pi, phase, rnd, seat_id)
            if action != "let_agent":
                return
        self._agent_turn(run, ld, phase, seat_id, after_check=after_check, pi=pi, rnd=rnd)

    def _agent_turn(
        self, run: Run, ld: _Loaded, phase: Phase, seat_id: str, *, after_check: bool, pi: int, rnd: int
    ) -> None:
        """每回合重新 hydrate（INV-2）；只读取数 → 模型 → 短写事务落事件。"""
        ctx = self._ctx(ld, run, seat_id=seat_id)
        spec = self.gateway.resolve_model("actor_turn", ctx)
        from fireside_memory import Budget  # 延迟导入：memory 依赖 llm 的具体实现

        budget = Budget(
            model_id=spec.id,
            context_window=spec.context_window,
            reserve_for_output=min(self.config.reserve_for_output, max(256, spec.context_window // 4)),
        )
        with self.uow_factory(readonly=True) as u:
            upto = u.events.max_seq(run.act_id)
            hctx = self.hydration.hydrate(u, seat_id, run.act_id, upto, budget, ctx)
            present = [ld.infos[s] for s in ld.record.present_seat_ids if s in ld.infos]
            ents = entity_index(u, ld.channel.world_id)
        scope_label = "公开场合"
        if phase.scope != "main":
            others = [ld.infos[s].name for s in phase.seat_order if s != seat_id and s in ld.infos]
            scope_label = f"与{'、'.join(others)}的私下谈话中"
        info = ld.infos[seat_id]
        lens = UowSeatLens(
            self.uow_factory,
            seat_id=seat_id,
            entity_id=info.entity_id or "",
            name=info.name,
            channel_id=run.channel_id,
            world_id=ld.channel.world_id,
            act_id=run.act_id,
            upto_seq=upto,
            surroundings=f"{scope_label}；在场：{'、'.join(p.name for p in present) or '只有你'}",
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
        )
        self.coordinator.check(run.id)
        out: TurnResult = self.agents.actor.take_turn(hctx, ld.infos[seat_id], hints, ctx)
        self.coordinator.check(run.id)
        structured = self._valid_triple(out.structured, ld.channel.world_id)
        check_result = False
        with self.uow_factory() as u:
            cast = UowCastProvider(u)
            sub_id = None if phase.scope == "main" else phase.scope
            # 先写念头、再写言行（20-agents.md §4.2）；念头的受众只有本席位
            for thought in out.inner_monologues:
                if thought.strip():
                    ch_events.append_event(
                        u,
                        cast,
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
                    ch_events.append_event(
                        u,
                        cast,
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
                    ch_events.request_sub_channel(
                        u,
                        cast,
                        UowEntityProbe(u),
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
                check_result = self._adjudicate(u, run, ld, seat_id, out.check_request)
            u.commit()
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
            self._agent_turn(run, ld, phase, seat_id, after_check=True, pi=pi, rnd=rnd)

    def _valid_triple(self, t: dict[str, Any] | None, world_id: str) -> Triple | None:
        if not t:
            return None
        try:
            triple = Triple.from_dict(t)
            if triple is None:
                return None
            self.registry.validate(triple)
            with self.uow_factory(readonly=True) as u:
                for eid in (triple.subject, triple.object_entity):
                    if eid:
                        e = u.entities.get(eid)
                        if e is None or e.world_id != world_id:
                            return None
            return triple
        except DomainError as exc:
            logger.debug("agent triple dropped: %s", exc.message)
            return None

    def _adjudicate(self, u: Any, run: Run, ld: _Loaded, seat_id: str, req: dict[str, Any]) -> bool:
        """TRPG：check_request 走裁定；矩阵关闭则只记日志、回合继续（AC-ADJ-03）。"""
        if not ld.matrix.adjudication:
            logger.info("check request from seat %s ignored: adjudication off (E_PERMISSION_MATRIX)", seat_id)
            return False
        import fireside_adjudication as adj

        seed_src = f"{run.id}:{u.events.max_seq(run.act_id)}"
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
            adj.adjudicate(
                u,
                UowCastProvider(u),
                UowEntityProbe(u),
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

    def _write(self, run: Run, ld: _Loaded, kind: str, author: Author, text: str, *, scope: str) -> None:
        with self.uow_factory() as u:
            ch_events.append_event(
                u,
                UowCastProvider(u),
                channel_id=run.channel_id,
                act_id=run.act_id,
                kind=kind,
                author=author,
                content=Content(text=text),
                sub_channel_id=None if scope == "main" else scope,
                run_id=run.id,
            )
            u.commit()

    # -------------------------------------------------------------- 总结
    def _summary_stage(self, run_id: str) -> None:
        with self.uow_factory(readonly=True) as u:
            run = get_run(u, run_id)
            ld = self._load(u, run)
            # 念头不是世界里发生的事，不产生设定候选（20-agents.md §5）
            events = [e for e in author_view_events(u, [run.act_id]) if e.kind not in INNER_KINDS]
            facts = effective_on_lineage(u, ld.channel.world_id, ld.channel.id, ld.lineage)
            digest = build_digest(u, run.act_id)
        raw: Summary = self.agents.summary.summarize(ld.record.direction, events, facts, digest, self._ctx(ld, run))
        summary = validate_summary(raw, [e.id for e in events], [f.id for f in facts])
        drafts = []
        for c in summary.candidates:
            structured = self._valid_triple(c.structured.to_dict() if c.structured else None, ld.channel.world_id)
            drafts.append(
                cur.CandidateDraft(
                    statement=c.statement,
                    structured=structured,
                    gate1_reason=c.gate1_reason,
                    source_event_ids=tuple(c.source_event_ids),
                )
            )
        semantic = bool(ld.channel.settings.semantic_conflicts and self.semantic_judge is not None)
        judge, retrieval = None, None
        if semantic:
            judge, retrieval = self._precompute_semantic(ld, drafts, facts)
        with self.uow_factory() as u:
            # 重生成：替换旧总结，旧 pending 候选标记为 discarded（已采纳 / 已裁决的保留）
            for old in u.candidates.list_for_act(run.act_id):
                if old.status in ("pending", "conflicted"):
                    try:
                        cur.discard(u, old.id)
                    except DomainError:
                        logger.debug("old candidate %s not discardable", old.id)
            registered = cur.register_candidates(
                u,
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
            rec = ensure_record(u, run.act_id)
            u.act_records.save(replace(rec, summary=replace(summary, candidates=sketches)))
            u.collect(SummaryReady(channel_id=run.channel_id, act_id=run.act_id))
            u.commit()
        logger.info(
            "summary ready act=%s candidates=%d facts_invoked=%d", run.act_id, len(sketches), len(summary.facts_invoked)
        )

    def _precompute_semantic(self, ld: _Loaded, drafts: Sequence[Any], facts: Sequence[Any]) -> tuple[Any, Any]:
        """语义冲突的模型调用在写事务之外完成，写事务里只回放（CONVENTIONS §3）。"""
        by_id = {f.id: f for f in facts}
        ids = list(by_id)
        verdicts: dict[str, list[Any]] = {}
        similar: dict[str, list[str]] = {}
        for d in drafts:
            try:
                hit = (
                    list(self.retrieval.similar_facts(ld.channel.world_id, d.statement, 8, ids))
                    if self.retrieval
                    else ids[:8]
                )
                similar[d.statement] = hit
                verdicts[d.statement] = list(self.semantic_judge.judge(d, [by_id[i] for i in hit if i in by_id]))
            except Exception:  # noqa: BLE001 - 语义检测失败只记日志，不阻塞总结
                logger.warning("semantic conflict pre-check failed for %r", d.statement, exc_info=True)
        return _ReplayJudge(verdicts), _ReplayRetrieval(similar)


class _ReplayJudge:
    def __init__(self, verdicts: dict[str, list[Any]]) -> None:
        self.verdicts = verdicts

    def judge(self, candidate: Any, existing: Sequence[Any]) -> list[Any]:
        allowed = {f.id for f in existing}
        return [v for v in self.verdicts.get(candidate.statement, []) if v.existing_fact_id in allowed]


class _ReplayRetrieval:
    def __init__(self, results: dict[str, list[str]]) -> None:
        self.results = results

    def similar_facts(self, world_id: str, text: str, k: int, candidate_fact_ids: Sequence[str]) -> list[str]:
        allowed = set(candidate_fact_ids)
        return [i for i in self.results.get(text, []) if i in allowed][:k]
