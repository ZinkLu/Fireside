"""StateDigest：驱动席侧的全知摘要（07-rehearsal.md §2.6）。作者视图，零模型调用。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_channel.domain.model import Channel, Event
from fireside_channel.domain.ports import ChannelRepository, SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId, SeatId, WorldId
from fireside_kernel.text import act_no_zh
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.ports import EntityRepository

from fireside_rehearsal.domain.ports import ActRecordRepository, SeatInfo, StateDigest

if TYPE_CHECKING:
    from fireside_channel.application.queries import ChannelQueryService
    from fireside_world.application.queries import WorldQueryService

logger = logging.getLogger(__name__)

#: 只属于某个角色心里的事件种类；作者侧的摘要、总结输入都不含它们。
INNER_KINDS: frozenset[str] = frozenset({"inner_monologue"})

# 历史只放已经发生的叙事与裁定；旧导演指令、请求及控制事件不是新幕的事实依据。
HISTORY_KINDS: frozenset[str] = frozenset({"speech", "action", "narration", "adjudication_result"})
HISTORY_TRUNCATED = "〔本条因预算截断，未展示的部分不可据此推断。〕"


def _history_prefix(line: str, fits: Callable[[str], bool]) -> str | None:
    line = line.removesuffix(HISTORY_TRUNCATED)
    low, high = 0, len(line)
    while low < high:
        mid = (low + high + 1) // 2
        if fits(line[:mid] + HISTORY_TRUNCATED):
            low = mid
        else:
            high = mid - 1
    return line[:low] + HISTORY_TRUNCATED if low else None


def bound_visible_history(
    digest: StateDigest,
    *,
    event_limit: int = 64,
    char_limit: int = 6000,
    token_limit: int | None = None,
    count_tokens: Callable[[str], int] | None = None,
) -> StateDigest:
    """只裁前幕可见历史：保留最新事件、恢复原序，并显式记录整条省略及原文截断。"""
    if char_limit < 128:
        raise ValueError("前幕历史字符预算至少为128")
    source = digest.visible_history_events
    kept = source[-event_limit:] if event_limit > 0 else ()
    omitted = digest.visible_history_omitted_events + len(source) - len(kept)

    def candidate(lines: tuple[str, ...], skipped: int) -> StateDigest:
        return replace(
            digest,
            visible_history_events=lines,
            visible_history_omitted_events=skipped,
            visible_history_suppressed=False,
        )

    def fits(value: StateDigest) -> bool:
        text = value.history_text()
        return len(text) <= char_limit and (
            token_limit is None or count_tokens is None or count_tokens(text) <= token_limit
        )

    if fits(candidate(kept, omitted)):
        return candidate(kept, omitted)
    # 最低提示也放不下时只保留省略元信息；不能为了说明省略而越过请求预算。
    if not fits(candidate((), digest.visible_history_omitted_events + len(source))):
        return replace(
            candidate((), digest.visible_history_omitted_events + len(source)), visible_history_suppressed=True
        )

    while kept and not fits(candidate(kept, omitted)):
        if len(kept) > 1:
            kept = kept[1:]
            omitted += 1
            continue
        # 单条最新事件也超额时，保留有明确标记的原文前缀；不生成新的摘要断言。
        prefix = _history_prefix(kept[0], lambda text, skipped=omitted: fits(candidate((text,), skipped)))
        if prefix:
            kept = (prefix,)
        else:
            kept = ()
            omitted += 1
        break
    return candidate(kept, omitted)


def event_line(e: Event, names: dict[SeatId, str]) -> str:
    who = (
        (names.get(e.author.seat_id, "") if e.author.seat_id else "")
        if e.author.kind == "seat"
        else ("旁白" if e.author.kind == "driver" else "")
    )
    scope = f"（私下·{e.sub_channel_kind}）" if e.sub_channel_id else ""
    if e.kind == "speech":
        return f"{scope}{who}：「{e.content.text}」"
    if e.kind == "action":
        return f"{scope}{who}{e.content.text}"
    if e.kind == "narration":
        return f"{scope}（旁白）{e.content.text}"
    return f"{scope}[{e.kind}] {e.content.text}"


class DigestService(BaseService):
    """驱动席侧的状态摘要与席位信息（零模型调用）。"""

    acts: ActRepository
    channels: ChannelRepository
    seats: SeatRepository
    entities: EntityRepository
    act_records: ActRecordRepository
    channel_query_service: ChannelQueryService
    world_query_service: WorldQueryService

    async def _act_channel(self, act_id: ActId) -> tuple[Act, Channel]:
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        channel = await self.channels.get(act.channel_id)
        if channel is None:
            raise NotFound("channel", act.channel_id)
        return act, channel

    async def seat_infos(
        self, channel_id: ChannelId, seat_ids: list[SeatId] | tuple[SeatId, ...] | None = None
    ) -> list[SeatInfo]:
        seats = await self.seats.by_channel(channel_id)
        ents = {e.id: e for e in await self.entities.by_ids([s.entity_id for s in seats if s.entity_id])}
        out = []
        for s in seats:
            if s.role != "character" or (seat_ids is not None and s.id not in seat_ids):
                continue
            e = ents.get(s.entity_id) if s.entity_id else None
            out.append(
                SeatInfo(
                    seat_id=s.id,
                    entity_id=s.entity_id,
                    name=e.name if e else "某人",
                    persona=(e.profile.persona if e and e.profile else ""),
                    occupant_kind=s.occupant.kind,
                )
            )
        if seat_ids is not None:
            order = {sid: i for i, sid in enumerate(seat_ids)}
            out.sort(key=lambda x: order.get(x.seat_id, 999))
        return out

    async def speaker_names(self, channel_id: ChannelId) -> dict[SeatId, str]:
        seats = await self.seats.by_channel(channel_id)
        ents = {e.id: e for e in await self.entities.by_ids([s.entity_id for s in seats if s.entity_id])}
        out = {}
        for s in seats:
            if s.role == "driver":
                out[s.id] = "驱动席"
            else:
                e = ents.get(s.entity_id) if s.entity_id else None
                out[s.id] = e.name if e else "某人"
        return out

    async def entity_index(self, world_id: WorldId) -> list[str]:
        return [f"{e.name}({e.id})" for e in await self.entities.list(world_id)]

    async def build_digest(self, act_id: ActId, *, fact_limit: int = 40, recent: int = 3) -> StateDigest:
        act, channel = await self._act_channel(act_id)
        lineage = await self.acts.lineage_ids(act_id)
        depth = await self.acts.depth_of(lineage)
        facts = await self.world_query_service.effective_on_lineage(channel.world_id, channel.id, lineage)
        facts.sort(key=lambda f: (-(depth.get(f.born_act_id, 0) if f.born_act_id is not None else 0), f.id))
        records = await self.act_records.by_ids([a for a in lineage if a != act_id])
        summaries = []
        for a in reversed([x for x in lineage if x != act_id]):
            rec = records.get(a)
            if rec and rec.summary:
                summaries.append(
                    {
                        "depth": depth.get(a),
                        "achievement": [{"goal": x.goal, "status": x.status} for x in rec.summary.achievement],
                        "deviations": [{"kind": x.kind, "text": x.text} for x in rec.summary.deviations],
                    }
                )
            if len(summaries) >= recent:
                break
        names = await self.speaker_names(channel.id)
        events = await self.channel_query_service.author_view_events([act_id])
        rec = await self.act_records.get(act_id)
        scene = ""
        if act.scene:
            scene = " · ".join(x for x in (act.scene.time, act.scene.setting, act.scene.place) if x)
        title = f"{act_no_zh(act.depth)}{'·' + act.title if act.title else ''}"
        return StateDigest(
            effective_facts=[f.statement for f in facts[:fact_limit]],
            recent_summaries=summaries,
            # 内心独白不是台上发生的事：导演 / 旁白 / 驱动席的摘要里不放（20-agents.md §5）
            current_act_events=[event_line(e, names) for e in events if e.kind not in INNER_KINDS],
            cast=await self.seat_infos(channel.id, list(rec.present_seat_ids) if rec else None),
            scene=f"{title} {scene}".strip(),
            entity_index=await self.entity_index(channel.world_id),
        )

    async def recipient_digest(
        self,
        act_id: ActId,
        seat: SeatInfo,
        base: StateDigest,
        *,
        fact_limit: int = 40,
        history_event_limit: int = 64,
        history_char_limit: int = 6000,
    ) -> StateDigest:
        """收令者知道的设定、本幕可见事件与有界前幕经历；不带全知的作者总结。

        导演本身是全知的（05-channel.md §2），但幕前指令会进收令者的 context——这里按收令者收窄，
        否则只有别人知道的秘密会经由指令漏给他（INV-1）。
        """
        act, channel = await self._act_channel(act_id)
        lineage = await self.acts.lineage_ids(act_id)
        depth = await self.acts.depth_of(lineage)
        facts = (
            await self.world_query_service.facts_known_on_lineage(channel.world_id, channel.id, lineage, seat.entity_id)
            if seat.entity_id
            else []
        )
        facts.sort(key=lambda f: (-(depth.get(f.born_act_id, 0) if f.born_act_id is not None else 0), f.id))
        names = await self.speaker_names(channel.id)
        visible = [
            e
            for e in await self.channel_query_service.visible_events(seat.seat_id, lineage, None)
            if e.kind not in INNER_KINDS
        ]
        scoped = replace(
            base,
            effective_facts=[f.statement for f in facts[:fact_limit]],
            recent_summaries=[],
            current_act_events=[event_line(e, names) for e in visible if e.act_id == act_id],
            visible_history_events=tuple(
                f"{act_no_zh(depth[e.act_id])} #{e.seq}：{event_line(e, names)}"
                for e in visible
                if e.act_id != act_id and e.kind in HISTORY_KINDS
            ),
            visible_history_omitted_events=0,
            visible_history_suppressed=False,
            director_execution_context="",
        )
        return bound_visible_history(scoped, event_limit=history_event_limit, char_limit=history_char_limit)

    async def public_digest(self, act_id: ActId, base: StateDigest, *, fact_limit: int = 40) -> StateDigest:
        """公屏旁白用的摘要：只有众所周知的设定与公屏上发生的事。旁白人人听得见，不能带出任何人的秘密（INV-1）。"""
        act, channel = await self._act_channel(act_id)
        lineage = await self.acts.lineage_ids(act_id)
        depth = await self.acts.depth_of(lineage)
        facts = [
            f
            for f in await self.world_query_service.effective_on_lineage(channel.world_id, channel.id, lineage)
            if f.knowledge.scope == "common"
        ]
        facts.sort(key=lambda f: (-(depth.get(f.born_act_id, 0) if f.born_act_id is not None else 0), f.id))
        names = await self.speaker_names(channel.id)
        events = [
            e
            for e in await self.channel_query_service.author_view_events([act_id])
            if e.sub_channel_id is None and e.kind not in INNER_KINDS
        ]
        return replace(
            base,
            effective_facts=[f.statement for f in facts[:fact_limit]],
            recent_summaries=[],
            current_act_events=[event_line(e, names) for e in events],
            visible_history_events=(),
            visible_history_omitted_events=0,
            visible_history_suppressed=False,
            director_execution_context="",
        )
