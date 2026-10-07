"""Agent 工具的两种只读镜头（20-agents.md §4.1）。

- ``RepoSeatLens``（角色视角）：事件**只**经 ``channel.visible_events``、设定**只**经 ``world.facts_known_on_lineage``
  ——与 hydration 同一个入口，所以"工具查出来的"⊆"hydration 能看见的"（INV-1）。
- ``RepoAuthorLens``（作者视角）：导演 / 总结 / 方向助手 / 驱动席用，读此刻作数的全部设定与角色档案。

镜头只读、不开事务（工具在模型调用期间执行，绝不能在写事务里）。
镜头带本回合的运行时参数，每回合由持有依赖的 Service 现场构造（不是容器单例）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fireside_channel.domain.model import Event
from fireside_channel.domain.ports import ChannelRepository
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId, EntityId, SeatId, WorldId
from fireside_kernel.text import act_no_zh
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.ports import EntityRepository

from fireside_rehearsal.application.digest import INNER_KINDS, event_line

if TYPE_CHECKING:
    from fireside_channel.application.queries import ChannelQueryService
    from fireside_world.application.queries import WorldQueryService

    from fireside_rehearsal.application.digest import DigestService

logger = logging.getLogger(__name__)


def _grams(text: str) -> set[str]:
    t = "".join(text.split())
    if len(t) < 2:
        return {t} if t else set()
    return {t[i : i + 2] for i in range(len(t) - 1)}


def _rank(query: str, items: Sequence[tuple[str, str]], limit: int) -> list[str]:
    """二元组重叠的词法相关度；同分保持原序（更早的在前）。查询为空时取最后 limit 条。"""
    q = _grams(query)
    if not q:
        return [x for _, x in items][-limit:]
    scored = [(len(q & _grams(text)), i, x) for i, (text, x) in enumerate(items)]
    hits = [s for s in scored if s[0] > 0]
    hits.sort(key=lambda s: (-s[0], s[1]))
    return [x for _, _, x in sorted(hits[:limit], key=lambda s: s[1])]


class RepoSeatLens:
    def __init__(
        self,
        *,
        acts: ActRepository,
        entities: EntityRepository,
        channel_queries: ChannelQueryService,
        world_queries: WorldQueryService,
        digests: DigestService,
        seat_id: SeatId,
        entity_id: EntityId,
        name: str,
        channel_id: ChannelId,
        world_id: WorldId,
        act_id: ActId,
        upto_seq: int | None,
        surroundings: str = "",
    ) -> None:
        self.acts = acts
        self.entities = entities
        self.channel_queries = channel_queries
        self.world_queries = world_queries
        self.digests = digests
        self.seat_id = seat_id
        self.entity_id = entity_id
        self.name = name
        self.channel_id = channel_id
        self.world_id = world_id
        self.act_id = act_id
        self.upto_seq = upto_seq
        self._surroundings = surroundings

    async def _events(self) -> tuple[list[Event], dict[ActId, int]]:
        lineage = await self.acts.lineage_ids(self.act_id)
        depth = await self.acts.depth_of(lineage)
        upto = (self.act_id, self.upto_seq) if self.upto_seq is not None else None
        return await self.channel_queries.visible_events(self.seat_id, lineage, upto), depth

    async def recall(self, query: str, limit: int = 6) -> list[str]:
        events, depth = await self._events()
        names = await self.digests.speaker_names(self.channel_id)
        items = []
        for e in events:
            if e.kind in INNER_KINDS:
                continue
            # 第一人称台词未必自报姓名；只索引该可见事件的作者，不把幕号等展示标签当正文。
            speaker = names.get(e.author.seat_id, "") if e.author.kind == "seat" and e.author.seat_id else ""
            searchable = f"{speaker}：{e.content.text}" if speaker else e.content.text
            items.append((searchable, f"[{act_no_zh(depth.get(e.act_id, 0))}] {event_line(e, names)}"))
        out = _rank(query, items, limit)
        logger.debug("seat lens recall seat=%s query=%r → %d/%d", self.seat_id, query[:30], len(out), len(items))
        return out

    async def known_about(self, name: str, limit: int = 8) -> list[str]:
        lineage = await self.acts.lineage_ids(self.act_id)
        facts = await self.world_queries.facts_known_on_lineage(self.world_id, self.channel_id, lineage, self.entity_id)
        ents = {e.id: e for e in await self.entities.list(self.world_id, include_archived=True)}
        target = name.strip()
        ids = {eid for eid, e in ents.items() if target and (target in e.name or target in tuple(e.aliases))}
        out = []
        for f in facts:
            t = f.structured
            mentions = bool(t and (t.subject in ids or t.object_entity in ids))
            if mentions or (target and target in f.statement):
                out.append(f.statement)
        if not target:
            out = [f.statement for f in facts]
        logger.debug("seat lens known_about seat=%s name=%r → %d", self.seat_id, name, len(out))
        return out[:limit]

    async def surroundings(self) -> str:
        return self._surroundings

    async def recent_inner(self, limit: int = 3) -> list[str]:
        events, _ = await self._events()
        own = [e.content.text for e in events if e.kind in INNER_KINDS and e.author.seat_id == self.seat_id]
        return own[-limit:] if limit > 0 else []


class RepoAuthorLens:
    """``recipient_entity_id`` 给定时（导演写某一席的幕前指令）：设定只查这个角色知道的，
    别人的档案只给性格与口吻——指令会进收令者的 context，不能借工具把别人的秘密带过去。"""

    def __init__(
        self,
        *,
        acts: ActRepository,
        channels: ChannelRepository,
        entities: EntityRepository,
        world_queries: WorldQueryService,
        channel_id: ChannelId,
        act_id: ActId,
        recipient_entity_id: EntityId | None = None,
    ) -> None:
        self.acts = acts
        self.channels = channels
        self.entities = entities
        self.world_queries = world_queries
        self.channel_id = channel_id
        self.act_id = act_id
        self.recipient_entity_id = recipient_entity_id

    async def _world_id(self) -> WorldId:
        channel = await self.channels.get(self.channel_id)
        if channel is None:
            raise NotFound("channel", self.channel_id)
        return channel.world_id

    async def seat_profile(self, name: str) -> str:
        ents = [
            e
            for e in await self.entities.list(await self._world_id())
            if name and (name in e.name or name in e.aliases)
        ]
        if not ents:
            return f"没有叫{name}的角色。"
        e = ents[0]
        p = e.profile
        lines = [f"名字：{e.name}"]
        private = self.recipient_entity_id is not None and e.id != self.recipient_entity_id
        if p:
            fields = [("性格", p.persona), ("口吻", p.voice)]
            if not private:
                fields += [("动机", p.motivation), ("扮演备注（只给驱动席）", p.play_notes)]
            for label, value in fields:
                if value:
                    lines.append(f"{label}：{value}")
        return "\n".join(lines)

    async def search_facts(self, query: str, limit: int = 8) -> list[str]:
        world_id = await self._world_id()
        lineage = await self.acts.lineage_ids(self.act_id)
        if self.recipient_entity_id is not None:
            facts = await self.world_queries.facts_known_on_lineage(
                world_id, self.channel_id, lineage, self.recipient_entity_id
            )
        else:
            facts = await self.world_queries.effective_on_lineage(world_id, self.channel_id, lineage)
        items = [(f.statement, f"[{f.id}] {f.statement}") for f in facts]
        return _rank(query, items, limit)


__all__ = ["RepoAuthorLens", "RepoSeatLens"]
