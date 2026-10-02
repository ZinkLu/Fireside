"""用例共享的只读装载与观测缓存辅助（不持有任何模型端口）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from fireside_channel.application.queries import author_view_events
from fireside_channel.domain.model import Channel, Event
from fireside_kernel.errors import NotFound
from fireside_world.application.entities import NameTable, mention_index
from fireside_world.domain.effective import effective_facts
from fireside_world.domain.model import Fact, FactTermination
from pydantic import TypeAdapter

from fireside_insight.config import InsightConfig
from fireside_insight.domain.ports import DerivedCache

logger = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass(frozen=True, kw_only=True)
class WorldFacts:
    facts: tuple[Fact, ...]
    terminations: tuple[FactTermination, ...]

    @property
    def revision(self) -> str:
        """世界修订号：最大 fact / 终止记录 id（ULID 单调）+ 计数。"""
        mf = max((f.id for f in self.facts), default="-")
        mt = max((t.id for t in self.terminations), default="-")
        return f"{mf}.{mt}.{len(self.facts)}.{len(self.terminations)}"

    def effective(self, channel_id: str, lineage: Sequence[str]) -> list[Fact]:
        return sorted(effective_facts(self.facts, self.terminations, channel_id, lineage), key=lambda f: f.id)


def get_channel(uow: Any, channel_id: str) -> Channel:
    c = uow.channels.get(channel_id)
    if c is None:
        raise NotFound("channel", channel_id)
    return c


def load_world_facts(uow: Any, world_id: str, channel_id: str | None) -> WorldFacts:
    facts = list(uow.facts.by_world(world_id, layer="world"))
    if channel_id:
        facts += list(uow.facts.by_world(world_id, layer="channel", channel_id=channel_id))
    terms = list(uow.terminations.for_facts([f.id for f in facts]))
    return WorldFacts(facts=tuple(facts), terminations=tuple(terms))


def name_table(uow: Any, world_id: str) -> NameTable:
    return mention_index(uow, world_id, min_len=2)


def events_by_act(uow: Any, act_ids: Sequence[str]) -> dict[str, list[Event]]:
    """作者视图（insight 永不以某席位视角读取）。"""
    out: dict[str, list[Event]] = {a: [] for a in act_ids}
    for e in author_view_events(uow, list(act_ids)):
        out.setdefault(e.act_id, []).append(e)
    return out


def thresholds(channel: Channel, config: InsightConfig) -> tuple[int, int]:
    s = getattr(channel.settings, "insight", None)
    susp = getattr(s, "suspension_threshold", None) or config.suspension_threshold
    dead = getattr(s, "dead_fact_threshold", None) or config.dead_fact_threshold
    return int(susp), int(dead)


# ------------------------------------------------------------------ 观测缓存
def cache_get(uow: Any, cache: DerivedCache | None, key: str) -> str | None:
    try:
        if cache is not None:
            return cache.get(key)
        return uow.derived_cache.get(key)
    except Exception:  # noqa: BLE001 - 观测缓存可重算
        logger.warning("derived cache read failed key=%s", key, exc_info=True)
        return None


def cache_put(uow: Any, cache: DerivedCache | None, key: str, value: str, act_id: str | None) -> None:
    try:
        if cache is not None:
            cache.put(key, value, act_id)
        elif getattr(uow, "readonly", False):
            logger.debug("readonly uow and no standalone cache; observation not cached key=%s", key)
        else:
            uow.derived_cache.put(key, value, act_id)
    except Exception:  # noqa: BLE001
        logger.warning("derived cache write failed key=%s", key, exc_info=True)


def dump(tp: type[T], value: T) -> str:
    return TypeAdapter(tp).dump_json(value).decode("utf-8")


def load(tp: type[T], raw: str) -> T | None:
    try:
        return TypeAdapter(tp).validate_json(raw)
    except Exception:  # noqa: BLE001 - 版本不符的旧缓存当作未命中
        logger.warning("derived cache payload could not be decoded as %s", tp.__name__)
        return None
