"""用例共享的只读装载与观测缓存辅助（不持有任何模型端口）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeVar

from fireside_channel.domain.model import Channel, Event
from fireside_channel.domain.ports import ChannelRepository, EventRepository
from fireside_ioc import BaseService
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId, WorldId
from fireside_world.application.entities import NameTable
from fireside_world.domain.effective import effective_facts
from fireside_world.domain.model import Fact, FactTermination
from fireside_world.domain.ports import TerminationRepository
from pydantic import TypeAdapter

from fireside_insight.config import InsightConfig
from fireside_insight.domain.ports import DerivedCache, EntityReads, FactReads

logger = logging.getLogger(__name__)

T = TypeVar("T")

EventsByAct = dict[ActId, list[Event]]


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

    def effective(self, channel_id: ChannelId, lineage: Sequence[ActId]) -> list[Fact]:
        return sorted(effective_facts(self.facts, self.terminations, channel_id, lineage), key=lambda f: f.id)


@dataclass(frozen=True, kw_only=True)
class Thresholds:
    """悬置 / 死设定的幕数阈值（剧本设置优先，回退配置缺省）。"""

    suspension: int
    dead_fact: int


def thresholds(channel: Channel, config: InsightConfig) -> Thresholds:
    s = channel.settings.insight
    return Thresholds(
        suspension=s.suspension_threshold or config.suspension_threshold,
        dead_fact=s.dead_fact_threshold or config.dead_fact_threshold,
    )


class InsightCommonService(BaseService):
    """用例共享的只读装载与观测缓存辅助。"""

    channels: ChannelRepository
    events: EventRepository
    entities: EntityReads
    facts: FactReads
    terminations: TerminationRepository
    derived_cache: DerivedCache

    async def get_channel(self, channel_id: ChannelId) -> Channel:
        c = await self.channels.get(channel_id)
        if c is None:
            raise NotFound("channel", channel_id)
        return c

    async def load_world_facts(self, world_id: WorldId, channel_id: ChannelId | None) -> WorldFacts:
        facts = list(await self.facts.by_world(world_id, layer="world"))
        if channel_id:
            facts += list(await self.facts.by_world(world_id, layer="channel", channel_id=channel_id))
        terms = list(await self.terminations.for_facts([f.id for f in facts]))
        logger.debug(
            "world facts loaded world=%s channel=%s facts=%d terminations=%d",
            world_id,
            channel_id,
            len(facts),
            len(terms),
        )
        return WorldFacts(facts=tuple(facts), terminations=tuple(terms))

    async def name_table(self, world_id: WorldId) -> NameTable:
        """全部实体（含归档）的名与别名，长度 ≥ 2（与 ``fireside_world.mention_index`` 相同）。"""
        return NameTable(list(await self.entities.list(world_id, include_archived=True)), min_len=2)

    async def events_by_act(self, act_ids: Sequence[ActId]) -> EventsByAct:
        """作者视图（insight 永不以某席位视角读取）。"""
        out: EventsByAct = {a: [] for a in act_ids}
        if not act_ids:
            return out
        for e in await self.events.by_acts(list(act_ids)):
            out.setdefault(e.act_id, []).append(e)
        logger.debug("events loaded acts=%d events=%d", len(act_ids), sum(len(v) for v in out.values()))
        return out

    # -------------------------------------------------------------- 观测缓存
    async def cache_get(self, cache: DerivedCache | None, key: str) -> str | None:
        try:
            value = await cache.get(key) if cache is not None else await self.derived_cache.get(key)
        except Exception:  # noqa: BLE001 - 观测缓存可重算
            logger.warning("derived cache read failed key=%s", key, exc_info=True)
            return None
        logger.debug("derived cache %s key=%s", "hit" if value is not None else "miss", key)
        return value

    async def cache_put(self, cache: DerivedCache | None, key: str, value: str, act_id: ActId | None) -> None:
        """有独立缓存就用它（自己开短事务）；否则只在调用方的写事务里经 ``derived_cache`` 写，只读路径不写。"""
        try:
            if cache is not None:
                await cache.put(key, value, act_id)
            elif not write_transaction.get():
                logger.debug("read-only path and no standalone cache; observation not cached key=%s", key)
                return
            else:
                await self.derived_cache.put(key, value, act_id)
        except Exception:  # noqa: BLE001 - 观测缓存可重算
            logger.warning("derived cache write failed key=%s", key, exc_info=True)
            return
        logger.debug("derived cache stored key=%s act=%s", key, act_id)


def dump(tp: type[T], value: T) -> str:
    return TypeAdapter(tp).dump_json(value).decode("utf-8")


def load(tp: type[T], raw: str) -> T | None:
    try:
        return TypeAdapter(tp).validate_json(raw)
    except Exception:  # noqa: BLE001 - 版本不符的旧缓存当作未命中
        logger.warning("derived cache payload could not be decoded as %s", tp.__name__)
        return None
