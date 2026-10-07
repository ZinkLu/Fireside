"""规范性查询（03-world.md §3.2）：生效设定、角色已知、模组出生值、详情、图。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId, SeatId, WorldId

from fireside_world.domain.effective import effective_facts, facts_known, module_facts, terminated_on_lineage
from fireside_world.domain.graph import GraphView, build_graph
from fireside_world.domain.model import Fact, FactTermination
from fireside_world.domain.ports import (
    EntityRepository,
    EventsForGraphQuery,
    FactRepository,
    LineageProvider,
    TerminationRepository,
)
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry

if TYPE_CHECKING:
    from fireside_world.application.facts import FactService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class FactWithStatus:
    fact: Fact
    effective: bool
    terminated_at_act: ActId | None = None
    born_depth: int | None = None


@dataclass(frozen=True, kw_only=True)
class FactDetail:
    fact: Fact
    terminations: list[FactTermination] = field(default_factory=list)
    revision_chain: list[Fact] = field(default_factory=list)


class WorldQueryService(BaseService):
    """规范性查询：生效设定、角色已知、模组出生值、详情、图。"""

    acts: LineageProvider
    entities: EntityRepository
    events: EventsForGraphQuery
    facts: FactRepository
    terminations: TerminationRepository
    fact_service: FactService

    async def lineage_of(self, act_id: ActId | None) -> list[ActId]:
        return await self.acts.lineage_ids(act_id) if act_id else []

    async def _load(self, world_id: WorldId, channel_id: ChannelId | None) -> tuple[list[Fact], list[FactTermination]]:
        facts = list(await self.facts.by_world(world_id, layer="world"))
        if channel_id:
            facts += list(await self.facts.by_world(world_id, layer="channel", channel_id=channel_id))
        terms = list(await self.terminations.for_facts([f.id for f in facts]))
        return facts, terms

    async def effective_facts_query(
        self, world_id: WorldId, channel_id: ChannelId | None, act_id: ActId | None
    ) -> list[Fact]:
        """§11.2；``act_id`` 为空 → 血统为空集，只剩世界层且无全局终止的 fact。"""
        lin = await self.lineage_of(act_id)
        facts, terms = await self._load(world_id, channel_id)
        out = effective_facts(facts, terms, channel_id, lin)
        logger.debug("effective facts world=%s channel=%s act=%s → %d", world_id, channel_id, act_id, len(out))
        return out

    async def effective_on_lineage(
        self, world_id: WorldId, channel_id: ChannelId | None, lineage: Sequence[ActId]
    ) -> list[Fact]:
        facts, terms = await self._load(world_id, channel_id)
        return effective_facts(facts, terms, channel_id, lineage)

    async def facts_query(
        self,
        world_id: WorldId,
        *,
        channel_id: ChannelId | None = None,
        act_id: ActId | None = None,
        layer: str | None = None,
        effective: bool | None = None,
        q: str | None = None,
    ) -> list[FactWithStatus]:
        """``GET /worlds/{id}/facts``：给出 ``effective`` 与 ``terminated_at_act``。"""
        lin = await self.lineage_of(act_id)
        facts, terms = await self._load(world_id, channel_id)
        if q:
            hit = {f.id for f in await self.facts.search(world_id, q, limit=500)}
            facts = [f for f in facts if f.id in hit]
        eff = {f.id for f in effective_facts(facts, terms, channel_id, lin)}
        on_lin = terminated_on_lineage(terms, lin)
        depth = await self.acts.depth_of([f.born_act_id for f in facts if f.born_act_id])
        out: list[FactWithStatus] = []
        for f in facts:
            if layer and f.layer != layer:
                continue
            if f.layer == "channel" and f.born_act_id not in set(lin) and act_id:
                continue
            is_eff = f.id in eff
            if effective is True and not is_eff:
                continue
            if effective is False and is_eff:
                continue
            t = on_lin.get(f.id)
            out.append(
                FactWithStatus(
                    fact=f,
                    effective=is_eff,
                    terminated_at_act=t.act_id if t else None,
                    born_depth=depth.get(f.born_act_id) if f.born_act_id else None,
                )
            )
        out.sort(key=lambda x: (x.born_depth or 0, x.fact.created_at, x.fact.id))
        return out

    async def facts_known_query(
        self, world_id: WorldId, channel_id: ChannelId | None, act_id: ActId | None, entity_id: EntityId
    ) -> list[Fact]:
        return facts_known(await self.effective_facts_query(world_id, channel_id, act_id), entity_id)

    async def facts_known_on_lineage(
        self, world_id: WorldId, channel_id: ChannelId | None, lineage: Sequence[ActId], entity_id: EntityId
    ) -> list[Fact]:
        return facts_known(await self.effective_on_lineage(world_id, channel_id, lineage), entity_id)

    async def module_facts_query(self, world_id: WorldId) -> list[Fact]:
        facts = list(await self.facts.by_world(world_id, layer="world"))
        terms = await self.terminations.for_facts([f.id for f in facts])
        return module_facts(facts, terms)

    async def fact_detail(self, fact_id: FactId) -> FactDetail:
        f = await self.fact_service.get_fact(fact_id)
        return FactDetail(
            fact=f,
            terminations=list(await self.terminations.for_facts([fact_id])),
            revision_chain=list(await self.facts.revision_chain(fact_id)),
        )

    async def graph_query(
        self,
        world_id: WorldId,
        *,
        channel_id: ChannelId | None = None,
        act_id: ActId | None = None,
        as_entity: EntityId | None = None,
        as_seat: SeatId | None = None,
        registry: PredicateRegistry = DEFAULT_REGISTRY,
    ) -> GraphView:
        """全知图（as_entity 为空）或个人图（以 facts_known(entity) 为输入重构，D-052）。"""
        lin = await self.lineage_of(act_id)
        facts, terms = await self._load(world_id, channel_id)
        lin_set = set(lin)
        # 血统上生效过的全部：世界层 + 出生于血统的 channel 层
        candidates = [f for f in facts if f.layer == "world" or f.born_act_id in lin_set]
        depth: dict[ActId, int] = await self.acts.depth_of(lin) if lin else {}
        events = await self.events.structured_events(lin, as_seat=as_seat) if lin else []
        view = build_graph(
            entities=list(await self.entities.list(world_id, include_archived=True)),
            facts=candidates,
            terminations=terms,
            lineage=lin,
            depth_of=depth,
            structured_events=events,
            single_valued=registry.single_valued,
            as_entity=as_entity,
        )
        logger.info(
            "graph world=%s act=%s as_entity=%s nodes=%d edges=%d conflicts=%d",
            world_id,
            act_id,
            as_entity,
            len(view.nodes),
            len(view.state_edges),
            len(view.conflicts),
        )
        return view
