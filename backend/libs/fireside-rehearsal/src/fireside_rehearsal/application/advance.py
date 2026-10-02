"""Agent 驱动席自动推进 N 幕（07-rehearsal.md §4.10）。后台执行；每幕先报价、受预算约束。"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import new_task_id
from fireside_kernel.repositories import TransactionScope
from fireside_llm import CallContext, Quote

from fireside_rehearsal.application import acts as acts_uc
from fireside_rehearsal.application import runs as runs_uc
from fireside_rehearsal.application.digest import build_digest
from fireside_rehearsal.application.quote import AgentModels, quote_act
from fireside_rehearsal.domain.model import AdvanceTask, RunError

logger = logging.getLogger(__name__)


async def create_advance(
    repos: Any, branch_id: str, *, acts: int, budget_usd_micros: int | None, auto_commit: bool
) -> AdvanceTask:
    b = await repos.branches.get(branch_id)
    if b is None:
        raise NotFound("branch", branch_id)
    if acts < 1 or acts > 50:
        raise ValidationError("一次最多推进 50 幕")
    driver = await repos.seats.driver_seat(b.channel_id)
    if driver.occupant.kind != "agent":
        raise ValidationError("驱动席要由 Agent 占据才能自动推进", {"blocker": "driver_seat_not_agent"})
    if b.draft_act_id:
        raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿", {"draft_act_id": b.draft_act_id})
    if await repos.runs.active_for_branch(branch_id):
        raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
    now = repos.clock.now()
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
    await repos.advance_tasks.add(t)
    logger.info("advance task created id=%s branch=%s acts=%d budget=%s", t.id, branch_id, acts, budget_usd_micros)
    return t


async def quote_advance(repos: Any, branch_id: str, acts: int, *, gateway: Any) -> Quote:
    """dry_run：按 tip 幕的典型调用 × N 估算（零模型调用）。"""
    from fireside_llm import QuoteItem, QuotePlan

    b = await repos.branches.get(branch_id)
    if b is None:
        raise NotFound("branch", branch_id)
    present = len([s for s in await repos.seats.by_channel(b.channel_id) if s.role == "character"])
    channel = await repos.channels.get(b.channel_id)
    rounds = channel.settings.rounds_default
    items = (
        QuoteItem(purpose="driver_autopilot", count=acts),
        QuoteItem(purpose="actor_turn", count=acts * rounds * max(1, present)),
        QuoteItem(
            purpose="director_instruct", count=acts * max(1, present) if channel.permissions.director_channel else 0
        ),
        QuoteItem(purpose="summary", count=acts),
    )
    ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=branch_id)
    return await gateway.quote(QuotePlan(items=tuple(i for i in items if i.count), parallel_factor=1), ctx)


def _budget_reached(task: AdvanceTask, extra: int, *, inclusive: bool) -> bool:
    """``inclusive``：已花 ≥ 预算即到顶；否则看已花 + 下一笔是否 > 预算。无预算 → 永不到顶。"""
    if task.budget_usd_micros is None:
        return False
    total = task.spent_usd_micros + extra
    return total >= task.budget_usd_micros if inclusive else total > task.budget_usd_micros


class AdvanceExecutor:
    def __init__(
        self,
        *,
        repos: Any,
        transaction: TransactionScope,
        gateway: Any,
        hydration: Any,
        driver_agent: Any,
        run_executor: runs_uc.RunExecutor,
        coordinator: runs_uc.RunCoordinator,
        on_act_opened: Callable[[str], Awaitable[None]] | None = None,
        agent_models: AgentModels | None = None,
    ) -> None:
        self.repos = repos
        self.transaction = transaction
        self.gateway = gateway
        self.hydration = hydration
        self.driver = driver_agent
        self.runs = run_executor
        self.coordinator = coordinator
        self.on_act_opened = on_act_opened
        self.agent_models = agent_models

    @asynccontextmanager
    async def _tx(self) -> AsyncGenerator[Any, None]:
        async with self.transaction():
            yield self.repos

    @asynccontextmanager
    async def _ro(self) -> AsyncGenerator[Any, None]:
        yield self.repos

    async def _save(self, task: AdvanceTask, **changes: Any) -> AdvanceTask:
        async with self._tx() as u:
            task = replace(task, **changes, updated_at=u.clock.now())
            await u.advance_tasks.save(task)
        return task

    async def execute(self, task_id: str) -> AdvanceTask:
        key = f"advance:{task_id}"
        self.coordinator.register(key)
        try:
            return await self._execute(task_id, key)
        finally:
            self.coordinator.unregister(key)

    async def _open_next_act(self, task: AdvanceTask) -> Any:
        """读 tip 幕的状态摘要与在场席位 → 驱动席拟方向（模型调用，事务外）→ 短写事务开幕。"""
        async with self._ro() as u:
            b = await u.branches.get(task.branch_id)
            channel = await u.channels.get(b.channel_id)
            digest = None
            if b.tip_act_id:
                digest = await build_digest(u, b.tip_act_id)
                present = list(await u.act_records.present_seat_ids(b.tip_act_id) or [])
            else:
                present = [s.id for s in await u.seats.by_channel(b.channel_id) if s.role == "character"]
            if digest is None:
                from fireside_rehearsal.domain.ports import StateDigest

                digest = StateDigest()
        ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=b.id, job_id=task.id)
        direction = await self.driver.propose_direction(channel.permissions.direction_kind, digest, ctx)
        async with self._tx() as u:
            act, _ = await acts_uc.open_act(
                u,
                branch_id=task.branch_id,
                direction=acts_uc.DirectionInput(text=direction.text, granularity=direction.granularity),
                present_seat_ids=present,
                force=True,
            )
        if self.on_act_opened:
            await self.on_act_opened(act.id)
        return act

    async def _quote_total(self, act_id: str) -> int:
        async with self._ro() as u:
            q = await quote_act(u, act_id, gateway=self.gateway, hydration=self.hydration, agents=self.agent_models)
        return int(getattr(q, "total_usd_micros", 0) or 0)

    async def _run_act(self, act_id: str) -> Any:
        """开 run 并执行到底；未成功 → 以 run 的错误码抛出。"""
        async with self._tx() as u:
            run = await runs_uc.start_run(u, act_id)
        run = await self.runs.execute(run.id)
        if run.status != "succeeded":
            raise DomainError(
                ErrorCode(run.error.code) if run.error else ErrorCode.E_INTERNAL,
                run.error.message if run.error else "推演失败",
            )
        return run

    async def _execute(self, task_id: str, key: str) -> AdvanceTask:
        async with self._ro() as u:
            task = await u.advance_tasks.get(task_id)
        if task is None or task.status != "queued":
            return task  # type: ignore[return-value]
        task = await self._save(task, status="running")
        try:
            for _ in range(task.acts_requested):
                self.coordinator.check(key)
                if _budget_reached(task, 0, inclusive=True):
                    raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "已到预算上限")
                act = await self._open_next_act(task)
                task = await self._save(task, current_act_id=act.id)
                if _budget_reached(task, await self._quote_total(act.id), inclusive=False):
                    raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "下一幕的报价超出预算，草稿留给你接手")
                run = await self._run_act(act.id)
                spent = task.spent_usd_micros + run.usage.cost_usd_micros
                done = (*task.done_act_ids, act.id)
                if task.auto_commit:
                    async with self._tx() as u:
                        await acts_uc.commit_act(u, act.id)
                task = await self._save(task, spent_usd_micros=spent, acts_done=len(done), done_act_ids=done)
                if not task.auto_commit:
                    break
            task = await self._save(task, status="succeeded", current_act_id=None)
            logger.info("advance task %s succeeded acts=%d spent=%d", task.id, task.acts_done, task.spent_usd_micros)
        except runs_uc.RunCancelledError:
            task = await self._save(task, status="cancelled", error=RunError(code=ErrorCode.E_CANCELLED.value))
        except DomainError as exc:
            logger.warning("advance task %s failed: %s %s", task.id, exc.code, exc.message)
            task = await self._save(task, status="failed", error=RunError(code=exc.code.value, message=exc.message))
        except Exception as exc:  # noqa: BLE001
            logger.exception("advance task %s crashed", task.id)
            task = await self._save(
                task, status="failed", error=RunError(code=ErrorCode.E_INTERNAL.value, message=str(exc))
            )
        return task
