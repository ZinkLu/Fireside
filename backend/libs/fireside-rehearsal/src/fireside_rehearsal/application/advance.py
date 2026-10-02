"""Agent 驱动席自动推进 N 幕（07-rehearsal.md §4.10）。后台执行；每幕先报价、受预算约束。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import new_task_id
from fireside_llm import CallContext

from fireside_rehearsal.application import acts as acts_uc
from fireside_rehearsal.application import runs as runs_uc
from fireside_rehearsal.application.digest import build_digest
from fireside_rehearsal.application.quote import quote_act
from fireside_rehearsal.domain.model import AdvanceTask, RunError

logger = logging.getLogger(__name__)


def create_advance(
    uow: Any, branch_id: str, *, acts: int, budget_usd_micros: int | None, auto_commit: bool
) -> AdvanceTask:
    b = uow.branches.get(branch_id)
    if b is None:
        raise NotFound("branch", branch_id)
    if acts < 1 or acts > 50:
        raise ValidationError("一次最多推进 50 幕")
    driver = uow.seats.driver_seat(b.channel_id)
    if driver.occupant.kind != "agent":
        raise ValidationError("驱动席要由 Agent 占据才能自动推进", {"blocker": "driver_seat_not_agent"})
    if b.draft_act_id:
        raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿", {"draft_act_id": b.draft_act_id})
    if uow.runs.active_for_branch(branch_id):
        raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演")
    now = uow.clock.now()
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
    uow.advance_tasks.add(t)
    logger.info("advance task created id=%s branch=%s acts=%d budget=%s", t.id, branch_id, acts, budget_usd_micros)
    return t


def quote_advance(uow: Any, branch_id: str, acts: int, *, gateway: Any) -> dict[str, Any]:
    """dry_run：按 tip 幕的典型调用 × N 估算（零模型调用）。"""
    from fireside_llm import QuoteItem, QuotePlan

    b = uow.branches.get(branch_id)
    if b is None:
        raise NotFound("branch", branch_id)
    present = len([s for s in uow.seats.by_channel(b.channel_id) if s.role == "character"])
    channel = uow.channels.get(b.channel_id)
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
    return gateway.quote(QuotePlan(items=tuple(i for i in items if i.count), parallel_factor=1), ctx)


class AdvanceExecutor:
    def __init__(
        self,
        *,
        uow_factory: Callable[..., Any],
        gateway: Any,
        hydration: Any,
        driver_agent: Any,
        run_executor: runs_uc.RunExecutor,
        coordinator: runs_uc.RunCoordinator,
        on_act_opened: Callable[[str], None] | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.gateway = gateway
        self.hydration = hydration
        self.driver = driver_agent
        self.runs = run_executor
        self.coordinator = coordinator
        self.on_act_opened = on_act_opened

    def _save(self, task: AdvanceTask, **changes: Any) -> AdvanceTask:
        with self.uow_factory() as u:
            task = replace(task, **changes, updated_at=u.clock.now())
            u.advance_tasks.save(task)
            u.commit()
        return task

    def execute(self, task_id: str) -> AdvanceTask:
        key = f"advance:{task_id}"
        self.coordinator.register(key)
        try:
            return self._execute(task_id, key)
        finally:
            self.coordinator.unregister(key)

    def _execute(self, task_id: str, key: str) -> AdvanceTask:
        with self.uow_factory(readonly=True) as u:
            task = u.advance_tasks.get(task_id)
        if task is None or task.status != "queued":
            return task  # type: ignore[return-value]
        task = self._save(task, status="running")
        try:
            for _ in range(task.acts_requested):
                self.coordinator.check(key)
                if task.budget_usd_micros is not None and task.spent_usd_micros >= task.budget_usd_micros:
                    raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "已到预算上限")
                with self.uow_factory(readonly=True) as u:
                    b = u.branches.get(task.branch_id)
                    channel = u.channels.get(b.channel_id)
                    digest = None
                    if b.tip_act_id:
                        digest = build_digest(u, b.tip_act_id)
                        present = list(u.act_records.present_seat_ids(b.tip_act_id) or [])
                    else:
                        present = [s.id for s in u.seats.by_channel(b.channel_id) if s.role == "character"]
                    if digest is None:
                        from fireside_rehearsal.domain.ports import StateDigest

                        digest = StateDigest()
                ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=b.id, job_id=task.id)
                direction = self.driver.propose_direction(channel.permissions.direction_kind, digest, ctx)
                with self.uow_factory() as u:
                    act, _ = acts_uc.open_act(
                        u,
                        branch_id=task.branch_id,
                        direction=acts_uc.DirectionInput(text=direction.text, granularity=direction.granularity),
                        present_seat_ids=present,
                        force=True,
                    )
                    u.commit()
                if self.on_act_opened:
                    self.on_act_opened(act.id)
                task = self._save(task, current_act_id=act.id)
                with self.uow_factory(readonly=True) as u:
                    q = quote_act(u, act.id, gateway=self.gateway, hydration=self.hydration)
                total = int(getattr(q, "total_usd_micros", 0) or 0)
                if task.budget_usd_micros is not None and task.spent_usd_micros + total > task.budget_usd_micros:
                    raise PreconditionFailed(ErrorCode.E_BUDGET_EXCEEDED, "下一幕的报价超出预算，草稿留给你接手")
                with self.uow_factory() as u:
                    run = runs_uc.start_run(u, act.id)
                    u.commit()
                run = self.runs.execute(run.id)
                spent = task.spent_usd_micros + run.usage.cost_usd_micros
                if run.status != "succeeded":
                    raise DomainError(
                        ErrorCode(run.error.code) if run.error else ErrorCode.E_INTERNAL,
                        run.error.message if run.error else "推演失败",
                    )
                done = (*task.done_act_ids, act.id)
                if task.auto_commit:
                    with self.uow_factory() as u:
                        acts_uc.commit_act(u, act.id)
                        u.commit()
                    task = self._save(task, spent_usd_micros=spent, acts_done=len(done), done_act_ids=done)
                else:
                    task = self._save(task, spent_usd_micros=spent, acts_done=len(done), done_act_ids=done)
                    break
            task = self._save(task, status="succeeded", current_act_id=None)
            logger.info("advance task %s succeeded acts=%d spent=%d", task.id, task.acts_done, task.spent_usd_micros)
        except runs_uc.RunCancelledError:
            task = self._save(task, status="cancelled", error=RunError(code=ErrorCode.E_CANCELLED.value))
        except DomainError as exc:
            logger.warning("advance task %s failed: %s %s", task.id, exc.code, exc.message)
            task = self._save(task, status="failed", error=RunError(code=exc.code.value, message=exc.message))
        except Exception as exc:  # noqa: BLE001
            logger.exception("advance task %s crashed", task.id)
            task = self._save(task, status="failed", error=RunError(code=ErrorCode.E_INTERNAL.value, message=str(exc)))
        return task
