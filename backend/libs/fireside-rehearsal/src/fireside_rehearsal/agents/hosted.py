"""rehearsal 的 Agent 端口 → ``fireside_agents`` 实例（20-agents.md §3；07-rehearsal.md §3.2）。

这里只做两件事：按 ``CallContext`` 从 ``AgentHost`` 取出对应的实例（档案现场读取），
以及把实例的受限输出改写成本包的领域对象（``TurnResult`` / ``Summary`` / ``Direction``）。
提示词与工具在 ``fireside_agents.roles``。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from fireside_agents import AgentHost
from fireside_agents.contracts import SeatInfo, StateDigest, TurnHints
from fireside_agents.outputs import triple_dict
from fireside_channel.domain.model import Event
from fireside_channel.domain.ports import ChannelRepository, SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ChannelId, EntityId, EventId, FactId, SeatId, SubChannelId
from fireside_kernel.triple import Triple
from fireside_llm import CallContext
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.model import Fact
from fireside_world.domain.ports import EntityRepository

from fireside_rehearsal.application.lenses import RepoAuthorLens
from fireside_rehearsal.domain.model import (
    Achievement,
    CandidateSketch,
    Deviation,
    Direction,
    DirectionSuggestion,
    Summary,
    Usage,
)
from fireside_rehearsal.domain.ports import TurnResult

if TYPE_CHECKING:
    from fireside_memory import HydratedContext
    from fireside_world.application.queries import WorldQueryService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class _SummaryEventSource:
    seq: int
    kind: str
    author_kind: str
    author_seat_id: SeatId | None
    author_entity_id: EntityId | None
    author_name: str | None
    sub_channel_id: SubChannelId | None
    sub_channel_kind: str | None
    audience_seat_ids: tuple[SeatId, ...]


def _summary_event_line(event: Event, name: str | None, entity_id: EntityId | None) -> str:
    """元数据与原文分别渲染；主场位置不代表全员可见，受众仍以写入快照为准。"""
    source = _SummaryEventSource(
        seq=event.seq,
        kind=event.kind,
        author_kind=event.author.kind,
        author_seat_id=event.author.seat_id,
        author_entity_id=entity_id,
        author_name=name,
        sub_channel_id=event.sub_channel_id,
        sub_channel_kind=event.sub_channel_kind,
        audience_seat_ids=event.audience_seat_ids,
    )
    metadata = json.dumps(asdict(source), ensure_ascii=False, separators=(",", ":"))
    return f"[{event.id}] {metadata}\n原文：{event.content.text}"


class _Hosted(BaseService):
    """按 ``CallContext`` 从 ``AgentHost`` 取实例；作者镜头的仓储由容器注入。"""

    __abstract_service__ = True

    host: AgentHost
    acts: ActRepository
    channels: ChannelRepository
    entities: EntityRepository
    world_query_service: WorldQueryService

    @staticmethod
    def _channel_id(ctx: CallContext) -> ChannelId:
        if ctx.channel_id is None:
            raise ValidationError("这次调用缺少剧本归因")
        return ctx.channel_id

    def _author_lens(self, ctx: CallContext, *, recipient: SeatInfo | None = None) -> RepoAuthorLens | None:
        if not ctx.channel_id or not ctx.act_id:
            return None
        return RepoAuthorLens(
            acts=self.acts,
            channels=self.channels,
            entities=self.entities,
            world_queries=self.world_query_service,
            channel_id=ctx.channel_id,
            act_id=ctx.act_id,
            recipient_entity_id=recipient.entity_id if recipient else None,
        )


class HostedActorAgent(_Hosted):
    async def take_turn(
        self, ctx: HydratedContext, seat: SeatInfo, hints: TurnHints, attribution: CallContext
    ) -> TurnResult:
        instance = await self.host.actor(self._channel_id(attribution), seat.seat_id)
        res = await instance.take_turn(ctx.as_text(), seat, hints, attribution)
        out = res.output
        speech = (out.speech or "").strip() or None
        action = (out.action or "").strip() or None
        if speech is None and action is None:
            logger.info("actor %s produced neither speech nor action; recording silence", seat.seat_id)
            action = "沉默了片刻。"
        return TurnResult(
            speech=speech,
            action=action,
            structured=triple_dict(out.structured),
            request_sub_channel=out.request_sub_channel.model_dump() if out.request_sub_channel else None,
            check_request=out.check_request.model_dump() if out.check_request else None,
            inner_monologues=res.inner_monologues,
        )


class HostedDirectorAgent(_Hosted):
    async def instruct(
        self, direction: Direction, digest: StateDigest, seat: SeatInfo, attribution: CallContext
    ) -> str:
        inst = await self.host.director(self._channel_id(attribution))
        placeholders = "；".join(p.function for p in direction.placeholders)
        # 指令会进收令者的 context：工具按收令者收窄（INV-1）
        deps = self.host.deps(inst, attribution, author_lens=self._author_lens(attribution, recipient=seat))
        return await inst.instruct(direction.text, placeholders, digest.director_text(), seat, deps)

    async def pick_next(self, digest: StateDigest, candidates: Sequence[SeatInfo], attribution: CallContext) -> SeatId:
        if len(candidates) == 1:
            return candidates[0].seat_id
        inst = await self.host.director(self._channel_id(attribution))
        try:
            picked = await inst.pick_next(digest.as_text(), candidates, self.host.deps(inst, attribution))
            if picked in {c.seat_id for c in candidates}:
                return SeatId(picked)
        except Exception:  # noqa: BLE001 - 选人失败退回轮流
            logger.warning("director pick_next failed; falling back to first candidate", exc_info=True)
        return candidates[0].seat_id


class HostedNarratorAgent(_Hosted):
    async def narrate(self, kind: str, source_text: str, digest: StateDigest, attribution: CallContext) -> str:
        inst = await self.host.narrator(self._channel_id(attribution))
        return await inst.narrate(kind, source_text, digest.as_text(), self.host.deps(inst, attribution))


class HostedSummaryAgent(_Hosted):
    seats: SeatRepository

    async def summarize(
        self,
        direction: Direction | None,
        events: Sequence[Event],
        facts: Sequence[Fact],
        digest: StateDigest,
        attribution: CallContext,
    ) -> Summary:
        channel_id = self._channel_id(attribution)
        inst = await self.host.summarizer(channel_id)
        channel = await self.channels.get(channel_id)
        if channel is None:
            raise NotFound("channel", channel_id)
        # digest.cast 只包含此刻在场者；较早发言后离场的角色也必须可追溯。
        seats = {s.id: s for s in await self.seats.by_channel(channel_id)}
        entities = {e.id: e for e in await self.entities.by_ids([s.entity_id for s in seats.values() if s.entity_id])}
        ev_lines = []
        for event in events:
            seat = seats.get(event.author.seat_id) if event.author.seat_id else None
            entity = entities.get(seat.entity_id) if seat and seat.entity_id else None
            if event.author.kind == "driver" or (event.author.kind == "seat" and seat and seat.role == "driver"):
                name = channel.permissions.driver_label
            elif event.author.kind == "system":
                name = "系统"
            else:
                name = entity.name if entity else None
            ev_lines.append(_summary_event_line(event, name, entity.id if entity else None))
        fact_lines = [f"[{f.id}] {f.statement}" for f in facts]
        deps = self.host.deps(inst, attribution, author_lens=self._author_lens(attribution))
        res = await inst.summarize(direction.text if direction else "", ev_lines, fact_lines, digest.entity_index, deps)
        out, trace = res.output, res.trace
        return Summary(
            achievement=tuple(
                Achievement(
                    goal=a.goal, status=a.status, evidence_event_ids=tuple(EventId(i) for i in a.evidence_event_ids)
                )
                for a in out.achievement
            ),
            deviations=tuple(
                Deviation(kind=d.kind, text=d.text, evidence_event_ids=tuple(EventId(i) for i in d.evidence_event_ids))
                for d in out.deviations
            ),
            candidates=tuple(
                CandidateSketch(
                    statement=c.statement,
                    structured=Triple.from_dict(triple_dict(c.structured)),
                    gate1_reason=c.gate1_reason,
                    source_event_ids=tuple(EventId(i) for i in c.source_event_ids),
                )
                for c in out.candidates
            ),
            facts_invoked=tuple(FactId(i) for i in out.facts_invoked),
            model=None,
            usage=Usage(
                calls=1,
                tokens_in=trace.tokens_in,
                tokens_out=trace.tokens_out,
                cost_usd_micros=trace.cost_usd_micros,
            ),
        )


class HostedDirectionAssistant(_Hosted):
    async def suggest(
        self, axis: str, values: Sequence[str], digest: StateDigest, attribution: CallContext
    ) -> list[DirectionSuggestion]:
        inst = await self.host.direction_assistant(self._channel_id(attribution))
        deps = self.host.deps(inst, attribution, author_lens=self._author_lens(attribution))
        out = await inst.suggest(axis, values, digest.as_text(), deps)
        return [DirectionSuggestion(axis_value=s.axis_value, text=s.text) for s in out.suggestions]


class HostedDriverAgent(_Hosted):
    async def propose_direction(self, kind: str, digest: StateDigest, attribution: CallContext) -> Direction:
        inst = await self.host.driver(self._channel_id(attribution))
        deps = self.host.deps(inst, attribution, author_lens=self._author_lens(attribution))
        out = await inst.propose(kind, digest.as_text(), deps)
        text = out.text.strip() or "让局面向前推进一步。"
        return Direction(text=text, granularity=out.granularity, kind=kind)  # type: ignore[arg-type]


__all__ = [
    "HostedActorAgent",
    "HostedDirectionAssistant",
    "HostedDirectorAgent",
    "HostedDriverAgent",
    "HostedNarratorAgent",
    "HostedSummaryAgent",
]
