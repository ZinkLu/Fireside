"""Agent 驱动席自动推进 N 幕（07-rehearsal.md §4.10）。后台执行；每幕先报价、受预算约束。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_channel.domain.ports import ChannelRepository, SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId, BranchId, TaskId, new_task_id
from fireside_kernel.repositories import TransactionScope
from fireside_llm import CallContext, Gateway, Quote, QuoteItem, QuotePlan, UsageQuery
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import BranchRepository

from fireside_rehearsal.application.acts import DirectionInput
from fireside_rehearsal.application.quote import _model
from fireside_rehearsal.application.runs import RunCancelledError
from fireside_rehearsal.domain.model import AdvanceTask, Run, RunError
from fireside_rehearsal.domain.ports import (
    ActOpenedHook,
    ActRecordRepository,
    AdvanceTaskRepository,
    DriverAgent,
    RunRepository,
    RunUsageLedger,
    StateDigest,
)

if TYPE_CHECKING:
    from fireside_rehearsal.application.acts import ActService
    from fireside_rehearsal.application.digest import DigestService
    from fireside_rehearsal.application.quote import ActQuoteService
    from fireside_rehearsal.application.runs import RunCoordinator, RunExecutor, RunService

logger = logging.getLogger(__name__)


async def task_spent(usage: RunUsageLedger, task: AdvanceTask) -> int:
    """合并 job 与关联 run 的完整账本；同时带两种归因的记录只累计一次。"""
    total = (await usage.aggregate(UsageQuery(job_id=task.id))).cost_usd_micros
    for run_id in dict.fromkeys(task.run_ids):
        aggregate = await usage.sum_by_run(run_id)
        if aggregate is not None:
            overlap = await usage.aggregate(UsageQuery(job_id=task.id, run_id=run_id))
            total += aggregate.cost_usd_micros - overlap.cost_usd_micros
    return total


def _budget_reached(task: AdvanceTask, extra: int, *, inclusive: bool) -> bool:
    """``inclusive``：已花 ≥ 预算即到顶；否则看已花 + 下一笔是否 > 预算。无预算 → 永不到顶。"""
    if task.budget_usd_micros is None:
        return False
    total = task.spent_usd_micros + extra
    return total >= task.budget_usd_micros if inclusive else total > task.budget_usd_micros


class AdvanceService(BaseService):
    """自动推进任务的创建与报价（短事务用例，不自己开事务）。"""

    clock: Clock
    branches: BranchRepository
    channels: ChannelRepository
    seats: SeatRepository
    runs: RunRepository
    advance_tasks: AdvanceTaskRepository
    gateway: Gateway

    async def create_advance(
        self, branch_id: BranchId, *, acts: int, budget_usd_micros: int | None, auto_commit: bool
    ) -> AdvanceTask:
        b = await self.branches.get(branch_id)
        if b is None:
            raise NotFound("branch", branch_id)
        if acts < 1 or acts > 50:
            raise ValidationError("一次最多推进 50 幕")
        driver = await self.seats.driver_seat(b.channel_id)
        if driver.occupant.kind != "agent":
            raise ValidationError("驱动席要由 Agent 占据才能自动推进", {"blocker": "driver_seat_not_agent"})
        if b.draft_act_id:
            raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿", {"draft_act_id": b.draft_act_id})
        if await self.runs.active_for_branch(branch_id):
            raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
        now = self.clock.now()
        t = AdvanceTask(
            id=new_task_id(),
            branch_id=branch_id,
            channel_id=b.channel_id,
            status="queued",
            acts_requested=acts,
            auto_commit=auto_commit,
            budget_usd_micros=budget_usd_micros,
            created_at=now,
            updated_at=now,
        )
        await self.advance_tasks.add(t)
        logger.info("advance task created id=%s branch=%s acts=%d budget=%s", t.id, branch_id, acts, budget_usd_micros)
        return t

    async def quote_advance(self, branch_id: BranchId, acts: int) -> Quote:
        """dry_run：按 tip 幕的典型调用 × N 估算（零模型调用）。"""
        b = await self.branches.get(branch_id)
        if b is None:
            raise NotFound("branch", branch_id)
        present = len([s for s in await self.seats.by_channel(b.channel_id) if s.role == "character"])
        channel = await self.channels.get(b.channel_id)
        if channel is None:
            raise NotFound("channel", b.channel_id)
        rounds = channel.settings.rounds_default
        items = (
            QuoteItem(purpose="driver_autopilot", count=acts),
            QuoteItem(purpose="actor_turn", count=acts * rounds * max(1, present)),
            QuoteItem(
                purpose="director_instruct",
                count=acts * max(1, present) if channel.permissions.director_channel else 0,
            ),
            QuoteItem(purpose="summary", count=acts),
        )
        ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=branch_id)
        return await self.gateway.quote(QuotePlan(items=tuple(i for i in items if i.count), parallel_factor=1), ctx)


class AdvanceExecutor(BaseService):
    """后台执行一个自动推进任务：每幕"读 tip → 驱动席拟方向（事务外）→ 短写事务开幕 → 报价 → 推演 →（定稿）"。"""

    transaction: TransactionScope
    clock: Clock
    branches: BranchRepository
    channels: ChannelRepository
    seats: SeatRepository
    act_records: ActRecordRepository
    advance_tasks: AdvanceTaskRepository
    driver: DriverAgent
    on_act_opened: ActOpenedHook
    coordinator: RunCoordinator
    run_executor: RunExecutor
    run_service: RunService
    act_service: ActService
    act_quote_service: ActQuoteService
    digest_service: DigestService
    gateway: Gateway
    usage: RunUsageLedger

    async def _save(self, task: AdvanceTask) -> AdvanceTask:
        """*task* 是调用方 ``replace`` 过的新状态；这里补 ``updated_at`` 并在短写事务里落库。"""
        async with self.transaction():
            saved = await self.advance_tasks.get(task.id)
            run_ids = tuple(dict.fromkeys((*(saved.run_ids if saved else ()), *task.run_ids)))
            task = replace(task, updated_at=self.clock.now(), run_ids=run_ids)
            await self.advance_tasks.save(task)
        return task

    async def execute(self, task_id: TaskId) -> AdvanceTask | None:
        self.coordinator.register_advance(task_id)
        try:
            return await self._execute(task_id)
        finally:
            self.coordinator.unregister_advance(task_id)

    async def _open_next_act(self, task: AdvanceTask) -> Act:
        """读 tip 幕的状态摘要与在场席位 → 驱动席拟方向（模型调用，事务外）→ 短写事务开幕。"""
        # 只读：不开事务
        b = await self.branches.get(task.branch_id)
        if b is None:
            raise NotFound("branch", task.branch_id)
        channel = await self.channels.get(b.channel_id)
        if channel is None:
            raise NotFound("channel", b.channel_id)
        if b.tip_act_id:
            digest = await self.digest_service.build_digest(b.tip_act_id)
            present = list(await self.act_records.present_seat_ids(b.tip_act_id) or [])
        else:
            digest = StateDigest()
            present = [s.id for s in await self.seats.by_channel(b.channel_id) if s.role == "character"]
        ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=b.id, job_id=task.id)
        model = await _model(self.act_quote_service.agent_models, channel.id, "driver", None, False)
        ctx = replace(ctx, model_override=model)
        direction_quote = await self.gateway.quote(QuotePlan(items=(QuoteItem(purpose="driver_autopilot"),)), ctx)
        if _budget_reached(task, direction_quote.total_usd_micros, inclusive=False):
            raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "下一幕方向的报价超出预算")
        direction = await self.driver.propose_direction(channel.permissions.direction_kind, digest, ctx)
        async with self.transaction():
            act, _ = await self.act_service.open_act(
                branch_id=task.branch_id,
                direction=DirectionInput(text=direction.text, granularity=direction.granularity, axis=direction.axis),
                present_seat_ids=present,
                force=True,
            )
        await self.on_act_opened(act.id)
        return act

    async def _quote_total(self, act_id: ActId) -> int:
        q = await self.act_quote_service.quote_act(act_id)
        return q.total_usd_micros

    async def _run_act(self, task: AdvanceTask, act_id: ActId) -> Run:
        """开 run 并执行到底；未成功 → 以 run 的错误码抛出。"""
        async with self.transaction():
            run = await self.run_service.start_run(act_id)
            await self.advance_tasks.save(replace(task, run_ids=(*task.run_ids, run.id), updated_at=self.clock.now()))
        run = await self.run_executor.execute(run.id)
        if run.status == "cancelled":
            raise RunCancelledError()
        if run.status != "succeeded":
            raise DomainError(
                ErrorCode(run.error.code) if run.error else ErrorCode.E_INTERNAL,
                run.error.message if run.error else "推演失败",
            )
        return run

    async def _execute(self, task_id: TaskId) -> AdvanceTask | None:
        task = await self.advance_tasks.get(task_id)
        if task is None or task.status != "queued":
            return task
        task = await self._save(replace(task, status="running"))
        try:
            for _ in range(task.acts_requested):
                self.coordinator.check_advance(task_id)
                if _budget_reached(task, 0, inclusive=True):
                    raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "已到预算上限")
                act = await self._open_next_act(task)
                task = await self._save(
                    replace(task, current_act_id=act.id, spent_usd_micros=await task_spent(self.usage, task))
                )
                if _budget_reached(task, await self._quote_total(act.id), inclusive=False):
                    raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "下一幕的报价超出预算，草稿留给你接手")
                await self._run_act(task, act.id)
                task = await self.advance_tasks.get(task_id) or task
                spent = await task_spent(self.usage, task)
                done = (*task.done_act_ids, act.id)
                if task.auto_commit:
                    async with self.transaction():
                        await self.act_service.commit_act(act.id)
                task = await self._save(replace(task, spent_usd_micros=spent, acts_done=len(done), done_act_ids=done))
                if not task.auto_commit:
                    break
            task = await self._save(replace(task, status="succeeded", current_act_id=None))
            logger.info("advance task %s succeeded acts=%d spent=%d", task.id, task.acts_done, task.spent_usd_micros)
        except RunCancelledError:
            task = await self._save(replace(task, status="cancelled", error=RunError(code=ErrorCode.E_CANCELLED.value)))
        except DomainError as exc:
            logger.warning("advance task %s failed: %s %s", task.id, exc.code, exc.message)
            task = await self._save(
                replace(task, status="failed", error=RunError(code=exc.code.value, message=exc.message))
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("advance task %s crashed", task.id)
            task = await self._save(
                replace(task, status="failed", error=RunError(code=ErrorCode.E_INTERNAL.value, message=str(exc)))
            )
        # 失败和取消也可能已有实际费用；以完整账本重算，不依赖 run 成功路径。
        task = replace(task, run_ids=(await self.advance_tasks.get(task_id) or task).run_ids)
        task = await self._save(replace(task, spent_usd_micros=await task_spent(self.usage, task)))
        return task
