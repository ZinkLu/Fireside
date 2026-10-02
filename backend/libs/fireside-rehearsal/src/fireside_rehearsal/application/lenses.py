"""Agent 工具的两种只读镜头（20-agents.md §4.1）。

- ``UowSeatLens``（角色视角）：事件**只**经 ``channel.visible_events``、设定**只**经 ``world.facts_known_on_lineage``
  ——与 hydration 同一个入口，所以"工具查出来的"⊆"hydration 能看见的"（INV-1）。
- ``UowAuthorLens``（作者视角）：导演 / 总结 / 方向助手 / 驱动席用，读此刻作数的全部设定与角色档案。

镜头每次查询开一个只读 UoW（工具在模型调用期间执行，绝不能在写事务里）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from fireside_channel.application.queries import visible_events
from fireside_kernel.text import act_no_zh
from fireside_world.application.queries import effective_on_lineage, facts_known_on_lineage

from fireside_rehearsal.application.digest import INNER_KINDS, event_line, speaker_names

logger = logging.getLogger(__name__)


def _grams(text: str) -> set[str]:
    t = "".join(text.split())
    if len(t) < 2:
        return {t} if t else set()
    return {t[i : i + 2] for i in range(len(t) - 1)}


def _rank(query: str, items: Sequence[tuple[str, Any]], limit: int) -> list[Any]:
    """二元组重叠的词法相关度；同分保持原序（更早的在前）。查询为空时取最后 limit 条。"""
    q = _grams(query)
    if not q:
        return [x for _, x in items][-limit:]
    scored = [(len(q & _grams(text)), i, x) for i, (text, x) in enumerate(items)]
    hits = [s for s in scored if s[0] > 0]
    hits.sort(key=lambda s: (-s[0], s[1]))
    return [x for _, _, x in sorted(hits[:limit], key=lambda s: s[1])]


class UowSeatLens:
    def __init__(
        self,
        uow_factory: Callable[..., Any],
        *,
        seat_id: str,
        entity_id: str,
        name: str,
        channel_id: str,
        world_id: str,
        act_id: str,
        upto_seq: int | None,
        surroundings: str = "",
    ) -> None:
        self.uow_factory = uow_factory
        self.seat_id = seat_id
        self.entity_id = entity_id
        self.name = name
        self.channel_id = channel_id
        self.world_id = world_id
        self.act_id = act_id
        self.upto_seq = upto_seq
        self._surroundings = surroundings

    def _events(self, u: Any) -> tuple[list[Any], dict[str, int]]:
        lineage = u.acts.lineage_ids(self.act_id)
        depth = u.acts.depth_of(lineage)
        upto = (self.act_id, self.upto_seq) if self.upto_seq is not None else None
        return visible_events(u, self.seat_id, lineage, upto), depth

    def recall(self, query: str, limit: int = 6) -> list[str]:
        with self.uow_factory(readonly=True) as u:
            events, depth = self._events(u)
            names = speaker_names(u, self.channel_id)
        items = [
            (e.content.text, f"[{act_no_zh(depth.get(e.act_id, 0))}] {event_line(e, names)}")
            for e in events
            if e.kind not in INNER_KINDS
        ]
        out = _rank(query, items, limit)
        logger.debug("seat lens recall seat=%s query=%r → %d/%d", self.seat_id, query[:30], len(out), len(items))
        return out

    def known_about(self, name: str, limit: int = 8) -> list[str]:
        with self.uow_factory(readonly=True) as u:
            lineage = u.acts.lineage_ids(self.act_id)
            facts = facts_known_on_lineage(u, self.world_id, self.channel_id, lineage, self.entity_id)
            ents = {e.id: e for e in u.entities.list(self.world_id, include_archived=True)}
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

    def surroundings(self) -> str:
        return self._surroundings

    def recent_inner(self, limit: int = 3) -> list[str]:
        with self.uow_factory(readonly=True) as u:
            events, _ = self._events(u)
        own = [e.content.text for e in events if e.kind in INNER_KINDS and e.author.seat_id == self.seat_id]
        return own[-limit:] if limit > 0 else []


class UowAuthorLens:
    def __init__(self, uow_factory: Callable[..., Any], *, channel_id: str, act_id: str) -> None:
        self.uow_factory = uow_factory
        self.channel_id = channel_id
        self.act_id = act_id

    def seat_profile(self, name: str) -> str:
        with self.uow_factory(readonly=True) as u:
            channel = u.channels.get(self.channel_id)
            ents = [e for e in u.entities.list(channel.world_id) if name and (name in e.name or name in e.aliases)]
        if not ents:
            return f"没有叫{name}的角色。"
        e = ents[0]
        p = e.profile
        lines = [f"名字：{e.name}"]
        if p:
            for label, value in (
                ("性格", p.persona),
                ("口吻", p.voice),
                ("动机", p.motivation),
                ("扮演备注（只给驱动席）", p.play_notes),
            ):
                if value:
                    lines.append(f"{label}：{value}")
        return "\n".join(lines)

    def search_facts(self, query: str, limit: int = 8) -> list[str]:
        with self.uow_factory(readonly=True) as u:
            channel = u.channels.get(self.channel_id)
            lineage = u.acts.lineage_ids(self.act_id)
            facts = effective_on_lineage(u, channel.world_id, channel.id, lineage)
        items = [(f.statement, f"[{f.id}] {f.statement}") for f in facts]
        return _rank(query, items, limit)


__all__ = ["UowAuthorLens", "UowSeatLens"]
