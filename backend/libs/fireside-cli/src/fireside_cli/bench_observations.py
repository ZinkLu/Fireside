"""bench 的逐回合观测与连续原文对照。可变历史仅限此验证台（INV-2 的 bench 白名单）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, override

from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId
from fireside_kernel.text import act_no_zh
from fireside_llm import CallContext, Gateway
from fireside_memory import Budget, HydratedContext, HydrationService
from fireside_memory.domain.context import BLOCK_SEPARATOR, HydrationMeta
from fireside_memory.domain.segment import EventView
from fireside_rehearsal.domain.ports import ActorAgent, SeatInfo, TurnHints, TurnResult

if TYPE_CHECKING:
    from fireside_server.container import Container

logger = logging.getLogger(__name__)


def _transcript_line(event: EventView) -> str:
    if event.kind != "inner_monologue":
        return event.line()
    speaker = f" {event.speaker}：" if event.speaker else " "
    return f"#{event.seq} [内心独白·本人私下]{speaker}{event.text}"


@dataclass(frozen=True, kw_only=True)
class ContinuousTranscriptContext(HydratedContext):
    """bench 原文按幕标明边界；过去的动作和本人念头不能标成公开的本幕事件。"""

    act_depths: Mapping[ActId, int] = field(default_factory=dict)

    @override
    def as_text(self) -> str:
        parts = [
            "【档案】\n" + self.profile_block.as_text(),
            "【我知道的】\n" + "\n".join(f"- {f.statement}" for f in self.known_facts),
            "【我以为】\n" + "\n".join(f"- {b}" for b in self.beliefs),
        ]
        events: dict[ActId, list[EventView]] = {}
        for event in self.recent_raw_events:
            events.setdefault(event.act_id, []).append(event)
        for act_id, depth in self.act_depths.items():
            label = f"【{act_no_zh(depth)}·完整可见原文】"
            if act_id == self.act_id:
                label += "（当前幕）"
            parts.append(label + "\n" + "\n".join(_transcript_line(e) for e in events.get(act_id, ())))
        return BLOCK_SEPARATOR.join(parts)


class ContinuousHydrationHarness(HydrationService):
    """B 组完整可见对话输入；跳过所有 memory 派生模型调用与预算截断。仅限 bench。"""

    @override
    async def hydrate(
        self,
        seat_id: SeatId,
        act_id: ActId,
        upto_seq: int | None,
        budget: Budget,
        attribution: CallContext | None,
    ) -> HydratedContext:
        inp = await self._load(seat_id, act_id, upto_seq)
        beliefs, belief_ids = self._beliefs(inp)
        visible = tuple(sorted((*inp.events, *inp.inner), key=lambda e: (inp.depth[e.act_id], e.seq)))
        context = ContinuousTranscriptContext(
            seat_id=seat_id,
            entity_id=inp.entity_id,
            act_id=act_id,
            upto_seq=upto_seq,
            profile_block=inp.profile,
            known_facts=tuple(f for f in inp.facts if f.id not in belief_ids),
            beliefs=beliefs,
            recent_raw_events=visible,
            act_depths=inp.depth,
        )
        tokens = self.token_counter.count(context.as_text(), budget.model_id)
        return replace(
            context,
            meta=HydrationMeta(
                tokens_total=tokens,
                tokens_by_block={"continuous_context": tokens},
                model_id=budget.model_id,
            ),
        )


@dataclass(frozen=True, kw_only=True)
class TurnObservation:
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId
    seat_id: SeatId
    model: str
    context_window: int
    hydration_tokens: int
    prompt_tokens_estimate: int
    truncated: tuple[str, ...]
    context_text: str


@dataclass(kw_only=True)
class ObservingActor:
    actor: ActorAgent
    gateway: Gateway
    turns: list[TurnObservation] = field(default_factory=list)

    async def take_turn(
        self, ctx: HydratedContext, seat: SeatInfo, hints: TurnHints, attribution: CallContext
    ) -> TurnResult:
        # hydrate 已按本席位/命门幕的有效模型装填；缺省槽位可能是另一种窗口。
        spec = self.gateway.catalog.require(ctx.meta.model_id)
        text = ctx.as_text()
        self.turns.append(
            TurnObservation(
                channel_id=ChannelId(attribution.channel_id or ""),
                branch_id=BranchId(attribution.branch_id or ""),
                act_id=ActId(ctx.act_id),
                run_id=RunId(attribution.run_id or ""),
                seat_id=SeatId(seat.seat_id),
                model=spec.id,
                context_window=spec.context_window,
                hydration_tokens=ctx.meta.tokens_total,
                prompt_tokens_estimate=self.gateway.estimate_tokens(text, spec.id),
                truncated=ctx.meta.truncated,
                context_text=text,
            )
        )
        return await self.actor.take_turn(ctx, seat, hints, attribution)


@dataclass(kw_only=True)
class ContinuousActorHarness:
    """保留每席位完整可见对话原文，不使用跨幕蒸馏/压缩；actor 本身仍用同一模型与工具。

    只供 hydration-fidelity B 组。直接使用 ContinuousHydrationHarness 已过滤和标注的原文，
    不二次读取事件或重建视图；固定最初档案后重新计数，再传给同一 ActorAgent。
    """

    actor: ActorAgent
    container: Container
    initial: dict[SeatId, HydratedContext] = field(default_factory=dict)
    turns: list[TurnObservation] = field(default_factory=list)

    async def take_turn(
        self, ctx: HydratedContext, seat: SeatInfo, hints: TurnHints, attribution: CallContext
    ) -> TurnResult:
        seat_id = SeatId(seat.seat_id)
        self.initial.setdefault(seat_id, ctx)
        continuous = replace(ctx, profile_block=self.initial[seat_id].profile_block)
        tokens = self.container.gateway.estimate_tokens(continuous.as_text(), ctx.meta.model_id)
        continuous = replace(
            continuous,
            meta=replace(ctx.meta, tokens_total=tokens, tokens_by_block={"continuous_context": tokens}),
        )
        observer = ObservingActor(actor=self.actor, gateway=self.container.gateway, turns=self.turns)
        return await observer.take_turn(continuous, seat, hints, attribution)
