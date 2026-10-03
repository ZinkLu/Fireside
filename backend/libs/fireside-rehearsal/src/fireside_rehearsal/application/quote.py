"""报价（07-rehearsal.md §2.7，D-041）：零模型调用的纯计算。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Protocol

from fireside_agents.model import AgentRole, EffectiveAgent
from fireside_kernel.errors import NotFound
from fireside_llm import CallContext, QuoteItem, QuotePlan

from fireside_rehearsal.application.acts import ensure_record
from fireside_rehearsal.domain.model import ActPlan
from fireside_rehearsal.domain.rules import default_plan, open_with_narration

logger = logging.getLogger(__name__)


class AgentModels(Protocol):
    """报价时按 Agent 的有效配置取模型（``fireside_agents.AgentHost`` 结构化满足）。"""

    async def effective(self, channel_id: str, role: AgentRole, seat_id: str | None = None) -> EffectiveAgent: ...


async def _model(
    agents: AgentModels | None, channel_id: str, role: AgentRole, seat_id: str | None, key_act: bool
) -> str | None:
    if agents is None:
        return None
    try:
        return (await agents.effective(channel_id, role, seat_id)).model_for(key_act=key_act)
    except Exception:  # noqa: BLE001 - 报价不得因读不到档案而失败：退回缺省槽位
        logger.debug("quote: could not resolve agent model role=%s seat=%s", role, seat_id, exc_info=True)
        return None


async def _monologue_mode(agents: AgentModels | None, channel_id: str, seat_id: str) -> str:
    if agents is None:
        return "on_demand"
    try:
        return (await agents.effective(channel_id, "actor", seat_id)).profile.monologue.mode
    except Exception:  # noqa: BLE001 - 同 _model：读不到档案就按缺省策略
        logger.debug("quote: could not resolve monologue policy seat=%s", seat_id, exc_info=True)
        return "on_demand"


async def _monologue_item(
    agents: AgentModels | None, channel_id: str, turns: dict[str, int], key: bool
) -> QuoteItem | None:
    """内心独白是另一次模型调用：every_turn 每回合一次；on_demand 由模型自己决定，按每回合一次估。"""
    count = 0
    for sid, n in turns.items():
        if n and await _monologue_mode(agents, channel_id, sid) != "off":
            count += n
    return QuoteItem(purpose="inner_monologue", count=count, is_key_act=key) if count else None


async def _hydration_estimates(
    repos: Any, act_id: str, seat_models: dict[str, str | None], *, hydration: Any, gateway: Any, ctx: CallContext
) -> tuple[dict[str, int | None], int, int]:
    """逐 Agent 席估算上下文 token 与待补的蒸馏 / 独白数（按各席自己的模型窗口）；估算失败的席位跳过。"""
    est_in_by_seat: dict[str, int | None] = {}
    pending_distill = pending_mono = 0
    if hydration is None or not seat_models:
        return est_in_by_seat, pending_distill, pending_mono
    from fireside_memory import Budget

    for sid, model in seat_models.items():
        try:
            spec = gateway.resolve_model("actor_turn", replace(ctx, model_override=model))
            est = await hydration.estimate(
                repos, sid, act_id, Budget(model_id=spec.id, context_window=spec.context_window)
            )
        except Exception:  # noqa: BLE001 - 报价不得因估算失败而失败
            logger.debug("hydration estimate failed seat=%s", sid, exc_info=True)
            continue
        est_in_by_seat[sid] = est.est_tokens
        pending_distill = max(pending_distill, est.pending_distills)
        pending_mono += est.pending_monologues
    return est_in_by_seat, pending_distill, pending_mono


def _narration_count(plan: ActPlan, m: Any, d: Any) -> int:
    if d is None or not plan.phases:
        return 0
    narrations = 0
    if not m.director_channel and m.direction_kind == "obstacle" and m.narrator:
        narrations += 1
    # 与 runs._before_act 一致：开场旁白只在目的地式方向下出（障碍式已由上面的障碍旁白开场）
    if m.direction_kind == "destination" and open_with_narration(
        plan, narrator=m.narrator, direction_kind=m.direction_kind, granularity=d.granularity
    ):
        narrations += 1
    return narrations


async def planned_items(
    repos: Any, act_id: str, plan: ActPlan | None, hydration: Any, gateway: Any, agents: AgentModels | None = None
) -> tuple[list[QuoteItem], CallContext]:
    act = await repos.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id)
    rec = await ensure_record(repos, act_id)
    channel = await repos.channels.get(act.channel_id)
    m = channel.permissions
    plan = plan or rec.plan or default_plan(rec.present_seat_ids, rounds=channel.settings.rounds_default)
    seats = {s.id: s for s in await repos.seats.by_channel(act.channel_id)}
    agent_seats = [s for s in rec.present_seat_ids if s in seats and seats[s].occupant.kind == "agent"]
    ctx = CallContext(
        world_id=channel.world_id,
        channel_id=channel.id,
        branch_id=act.branch_id,
        act_id=act_id,
        is_key_act=rec.is_key_act,
    )
    key = rec.is_key_act
    seat_models = {sid: await _model(agents, channel.id, "actor", sid, key) for sid in agent_seats}
    items: list[QuoteItem] = []
    est_in_by_seat, pending_distill, pending_mono = await _hydration_estimates(
        repos, act_id, seat_models, hydration=hydration, gateway=gateway, ctx=ctx
    )
    turns: dict[str, int] = dict.fromkeys(agent_seats, 0)
    for ph in plan.phases:
        for sid in [s for s in ph.seat_order if s in agent_seats] if ph.seat_order else agent_seats:
            turns[sid] += ph.rounds
    items.extend(  # 每个席位一行：各席可能用不同的模型
        QuoteItem(
            purpose="actor_turn",
            count=n,
            est_tokens_in=est_in_by_seat.get(sid),
            is_key_act=key,
            model=seat_models[sid],
        )
        for sid, n in turns.items()
        if n
    )
    monologue = await _monologue_item(agents, channel.id, turns, key)
    if monologue is not None:
        items.append(monologue)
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
                is_key_act=key,
                model=await _model(agents, channel.id, "director", None, key),
            )
        )
    narrations = _narration_count(plan, m, rec.direction)
    if narrations:
        narrator = await _model(agents, channel.id, "narrator", None, key)
        items.append(QuoteItem(purpose="narrator", count=narrations, is_key_act=key, model=narrator))
    summarizer = await _model(agents, channel.id, "summarizer", None, key)
    items.append(QuoteItem(purpose="summary", count=1, is_key_act=key, model=summarizer))
    return items, ctx


async def quote_act(
    repos: Any,
    act_id: str,
    *,
    gateway: Any,
    hydration: Any = None,
    plan: ActPlan | None = None,
    agents: AgentModels | None = None,
) -> Any:
    items, ctx = await planned_items(repos, act_id, plan, hydration, gateway, agents)
    act = await repos.acts.get(act_id)
    parallel = max(1, min(2, await repos.branches.count_active(act.channel_id)))
    q = await gateway.quote(QuotePlan(items=tuple(items), parallel_factor=parallel), ctx)
    logger.info(
        "quote act=%s items=%d total_usd_micros=%s basis=%s",
        act_id,
        len(items),
        getattr(q, "total_usd_micros", None),
        getattr(q, "basis", None),
    )
    return q
