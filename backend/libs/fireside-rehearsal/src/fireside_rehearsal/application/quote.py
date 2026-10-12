"""报价（07-rehearsal.md §2.7，D-041）：零模型调用的纯计算。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Protocol

from fireside_agents.model import AgentRole, EffectiveAgent
from fireside_channel.domain.permissions import PermissionMatrix
from fireside_channel.domain.ports import ChannelRepository, SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId, SeatId
from fireside_llm import CallContext, Gateway, ModelSpec, Quote, QuoteItem, QuotePlan
from fireside_timeline.domain.ports import ActRepository, BranchRepository

from fireside_rehearsal.domain.model import ActPlan, Direction
from fireside_rehearsal.domain.rules import default_plan, open_with_narration

if TYPE_CHECKING:
    from fireside_memory.application.hydration import HydrationService

    from fireside_rehearsal.application.acts import ActService

logger = logging.getLogger(__name__)


class AgentModels(Protocol):
    """报价时按 Agent 的有效配置取模型（``fireside_agents.AgentHost`` 结构化满足）。"""

    async def effective(
        self, channel_id: ChannelId, role: AgentRole, seat_id: SeatId | None = None
    ) -> EffectiveAgent: ...

    def context_model(self, agent: EffectiveAgent, purpose: str, ctx: CallContext, *, key_act: bool) -> ModelSpec:
        """上下文预算按哪个模型算（不经网关的 harness 不要求网关有可用模型）。"""
        ...


async def _model(
    agents: AgentModels, channel_id: ChannelId, role: AgentRole, seat_id: SeatId | None, key_act: bool
) -> str | None:
    try:
        return (await agents.effective(channel_id, role, seat_id)).model_for(key_act=key_act)
    except Exception:  # noqa: BLE001 - 报价不得因读不到档案而失败：退回缺省槽位
        logger.debug("quote: could not resolve agent model role=%s seat=%s", role, seat_id, exc_info=True)
        return None


async def _monologue_mode(agents: AgentModels, channel_id: ChannelId, seat_id: SeatId) -> str:
    try:
        return (await agents.effective(channel_id, "actor", seat_id)).profile.monologue.mode
    except Exception:  # noqa: BLE001 - 同 _model：读不到档案就按缺省策略
        logger.debug("quote: could not resolve monologue policy seat=%s", seat_id, exc_info=True)
        return "on_demand"


async def _monologue_item(
    agents: AgentModels, channel_id: ChannelId, turns: dict[SeatId, int], key: bool
) -> QuoteItem | None:
    """内心独白是另一次模型调用：every_turn 每回合一次；on_demand 由模型自己决定，按每回合一次估。"""
    count = 0
    for sid, n in turns.items():
        if n and await _monologue_mode(agents, channel_id, sid) != "off":
            count += n
    return QuoteItem(purpose="inner_monologue", count=count, is_key_act=key) if count else None


def _narration_count(plan: ActPlan, m: PermissionMatrix, d: Direction | None) -> int:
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


class ActQuoteService(BaseService):
    """一幕的报价：零模型调用（按计划、席位模型与 hydration 估算）。"""

    acts: ActRepository
    branches: BranchRepository
    channels: ChannelRepository
    seats: SeatRepository
    gateway: Gateway
    agent_models: AgentModels
    hydration: HydrationService
    act_service: ActService

    async def _hydration_estimates(
        self, act_id: ActId, channel_id: ChannelId, seat_ids: list[SeatId], *, ctx: CallContext
    ) -> tuple[dict[str, int | None], int, int]:
        """逐 Agent 席估算上下文 token 与待补的蒸馏 / 独白数（按各席自己的模型窗口）；估算失败的席位跳过。"""
        est_in_by_seat: dict[str, int | None] = {}
        pending_distill = pending_mono = 0
        if not seat_ids:
            return est_in_by_seat, pending_distill, pending_mono
        from fireside_memory import Budget

        for sid in seat_ids:
            try:
                agent = await self.agent_models.effective(channel_id, "actor", sid)
                spec = self.agent_models.context_model(agent, "actor_turn", ctx, key_act=ctx.is_key_act)
                est = await self.hydration.estimate(
                    sid, act_id, Budget(model_id=spec.id, context_window=spec.context_window)
                )
            except Exception:  # noqa: BLE001 - 报价不得因估算失败而失败
                logger.debug("hydration estimate failed seat=%s", sid, exc_info=True)
                continue
            est_in_by_seat[sid] = est.est_tokens
            pending_distill = max(pending_distill, est.pending_distills)
            pending_mono += est.pending_monologues
        return est_in_by_seat, pending_distill, pending_mono

    async def planned_items(self, act_id: ActId, plan: ActPlan | None) -> tuple[list[QuoteItem], CallContext]:
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        rec = await self.act_service.ensure_record(act_id)
        channel = await self.channels.get(act.channel_id)
        if channel is None:
            raise NotFound("channel", act.channel_id)
        m = channel.permissions
        plan = plan or rec.plan or default_plan(rec.present_seat_ids, rounds=channel.settings.rounds_default)
        seats = {s.id: s for s in await self.seats.by_channel(act.channel_id)}
        agent_seats = [s for s in rec.present_seat_ids if s in seats and seats[s].occupant.kind == "agent"]
        ctx = CallContext(
            world_id=channel.world_id,
            channel_id=channel.id,
            branch_id=act.branch_id,
            act_id=act_id,
            is_key_act=rec.is_key_act,
        )
        key = rec.is_key_act
        seat_models = {sid: await _model(self.agent_models, channel.id, "actor", sid, key) for sid in agent_seats}
        items: list[QuoteItem] = []
        est_in_by_seat, pending_distill, pending_mono = await self._hydration_estimates(
            act_id, channel.id, agent_seats, ctx=ctx
        )
        turns: dict[SeatId, int] = dict.fromkeys(agent_seats, 0)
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
        monologue = await _monologue_item(self.agent_models, channel.id, turns, key)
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
                    model=await _model(self.agent_models, channel.id, "director", None, key),
                )
            )
        narrations = _narration_count(plan, m, rec.direction)
        if narrations:
            narrator = await _model(self.agent_models, channel.id, "narrator", None, key)
            items.append(QuoteItem(purpose="narrator", count=narrations, is_key_act=key, model=narrator))
        summarizer = await _model(self.agent_models, channel.id, "summarizer", None, key)
        items.append(QuoteItem(purpose="summary", count=1, is_key_act=key, model=summarizer))
        return items, ctx

    async def quote_act(self, act_id: ActId, *, plan: ActPlan | None = None) -> Quote:
        items, ctx = await self.planned_items(act_id, plan)
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        parallel = max(1, min(2, await self.branches.count_active(act.channel_id)))
        q = await self.gateway.quote(QuotePlan(items=tuple(items), parallel_factor=parallel), ctx)
        logger.info(
            "quote act=%s items=%d total_usd_micros=%s basis=%s", act_id, len(items), q.total_usd_micros, q.basis
        )
        return q
