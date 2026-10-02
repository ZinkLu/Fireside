"""报价（07-rehearsal.md §2.7，D-041）：零模型调用的纯计算。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_kernel.errors import NotFound
from fireside_llm import CallContext, QuoteItem, QuotePlan

from fireside_rehearsal.application.acts import ensure_record
from fireside_rehearsal.domain.model import ActPlan
from fireside_rehearsal.domain.rules import default_plan, open_with_narration

logger = logging.getLogger(__name__)


def planned_items(
    uow: Any, act_id: str, plan: ActPlan | None, hydration: Any, gateway: Any
) -> tuple[list[QuoteItem], CallContext]:
    act = uow.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id)
    rec = ensure_record(uow, act_id)
    channel = uow.channels.get(act.channel_id)
    m = channel.permissions
    plan = plan or rec.plan or default_plan(rec.present_seat_ids, rounds=channel.settings.rounds_default)
    seats = {s.id: s for s in uow.seats.by_channel(act.channel_id)}
    agent_seats = [s for s in rec.present_seat_ids if s in seats and seats[s].occupant.kind == "agent"]
    ctx = CallContext(
        world_id=channel.world_id,
        channel_id=channel.id,
        branch_id=act.branch_id,
        act_id=act_id,
        is_key_act=rec.is_key_act,
        tier_overrides=dict(channel.settings.tier_overrides or {}) or None,
    )
    items: list[QuoteItem] = []
    pending_distill = pending_mono = 0
    est_in_by_seat: dict[str, int | None] = {}
    if hydration is not None and agent_seats:
        from fireside_memory import Budget

        spec = gateway.resolve_model("actor_turn", ctx)
        budget = Budget(model_id=spec.id, context_window=spec.context_window)
        for i, sid in enumerate(agent_seats):
            try:
                est = hydration.estimate(uow, sid, act_id, budget)
            except Exception:  # noqa: BLE001 - 报价不得因估算失败而失败
                logger.debug("hydration estimate failed seat=%s", sid, exc_info=True)
                continue
            est_in_by_seat[sid] = est.est_tokens
            if i == 0 or True:
                pending_distill = max(pending_distill, est.pending_distills)
                pending_mono += est.pending_monologues
    turns = 0
    for ph in plan.phases:
        order = [s for s in ph.seat_order if s in agent_seats] if ph.seat_order else agent_seats
        turns += ph.rounds * len(order)
    if turns:
        ests = [v for v in est_in_by_seat.values() if v]
        items.append(
            QuoteItem(
                purpose="actor_turn",
                count=turns,
                est_tokens_in=(sum(ests) // len(ests)) if ests else None,
                is_key_act=rec.is_key_act,
            )
        )
    if pending_distill:
        items.append(QuoteItem(purpose="distill", count=pending_distill))
    if pending_mono:
        items.append(QuoteItem(purpose="monologue", count=pending_mono))
    if m.director_channel and agent_seats and plan.phases:
        rounds = max((ph.rounds for ph in plan.phases), default=1)
        items.append(
            QuoteItem(
                purpose="director_instruct",
                count=len(agent_seats) * (rounds if plan.options.director_every_round else 1),
                is_key_act=rec.is_key_act,
            )
        )
    d = rec.direction
    if d is not None and plan.phases:
        narrations = 0
        if not m.director_channel and m.direction_kind == "obstacle" and m.narrator:
            narrations += 1
        if open_with_narration(plan, narrator=m.narrator, direction_kind=m.direction_kind, granularity=d.granularity):
            narrations += 1
        if narrations:
            items.append(QuoteItem(purpose="narrator", count=narrations, is_key_act=rec.is_key_act))
    items.append(QuoteItem(purpose="summary", count=1, is_key_act=rec.is_key_act))
    return items, ctx


def quote_act(uow: Any, act_id: str, *, gateway: Any, hydration: Any = None, plan: ActPlan | None = None) -> Any:
    items, ctx = planned_items(uow, act_id, plan, hydration, gateway)
    act = uow.acts.get(act_id)
    parallel = max(1, min(2, uow.branches.count_active(act.channel_id)))
    q = gateway.quote(QuotePlan(items=tuple(items), parallel_factor=parallel), ctx)
    logger.info(
        "quote act=%s items=%d total_usd_micros=%s basis=%s",
        act_id,
        len(items),
        getattr(q, "total_usd_micros", None),
        getattr(q, "basis", None),
    )
    return q
