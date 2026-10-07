"""悬置与死设定（09-insight.md §4.4 / §4.5）。零模型调用；本模块不持有任何模型端口。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, BranchId, ChannelId, WorldId
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository, BranchRepository
from fireside_world.domain.model import Fact
from fireside_world.domain.ports import FactReferenceRepository

from fireside_insight.application.common import EventsByAct, WorldFacts, thresholds
from fireside_insight.config import InsightConfig
from fireside_insight.domain.ports import EntityReads
from fireside_insight.domain.references import Suspension, mentions_by_act, suspensions
from fireside_insight.domain.references import dead_facts as _dead

if TYPE_CHECKING:
    from fireside_insight.application.common import InsightCommonService

logger = logging.getLogger(__name__)


class DeadFactsService(BaseService):
    """悬置与死设定（零模型调用）。"""

    common: InsightCommonService
    acts: ActRepository
    branches: BranchRepository
    entities: EntityReads
    fact_refs: FactReferenceRepository

    async def suspensions_on(
        self,
        world_id: WorldId,
        channel_id: ChannelId,
        lineage: Sequence[Act],
        wf: WorldFacts,
        *,
        threshold: int,
        tip_depth: int | None = None,
        events: EventsByAct | None = None,
    ) -> list[Suspension]:
        """血统 ``lineage`` 上实体的悬置；``tip_depth`` 缺省为血统末端深度。"""
        if not lineage:
            return []
        ids = [a.id for a in lineage]
        evs = events if events is not None else await self.common.events_by_act(ids)
        eff = wf.effective(channel_id, ids)
        lin = set(ids)
        facts_by: dict[ActId, list[Fact]] = {}
        for f in eff:
            if f.born_act_id is not None and f.born_act_id in lin:
                facts_by.setdefault(f.born_act_id, []).append(f)
        table = await self.common.name_table(world_id)
        mentions = mentions_by_act(lineage, evs, facts_by, table)
        labels = {e.id: e.name for e in await self.entities.list(world_id, include_archived=True)}
        tip = tip_depth if tip_depth is not None else lineage[-1].depth
        out = suspensions(lineage, mentions, labels, tip_depth=tip, threshold=threshold)
        logger.debug("suspensions world=%s tip_depth=%d threshold=%d → %d", world_id, tip, threshold, len(out))
        return out

    async def dead_facts_on(
        self,
        world_id: WorldId,
        channel_id: ChannelId,
        lineage: Sequence[Act],
        wf: WorldFacts,
        *,
        threshold: int,
        events: EventsByAct | None = None,
    ) -> tuple[list[Suspension], int]:
        """返回 (死设定, 因出生于其他线而排除的条数)。"""
        if not lineage:
            return [], 0
        ids = [a.id for a in lineage]
        lin = set(ids)
        eff = wf.effective(channel_id, ids)
        candidates = [f for f in eff if f.born_act_id is None or f.born_act_id in lin]
        excluded = sum(1 for f in eff if f.born_act_id is not None and f.born_act_id not in lin)
        refs = await self.fact_refs.invoked_in(ids)
        evs = events if events is not None else await self.common.events_by_act(ids)
        table = await self.common.name_table(world_id)
        out = _dead(lineage, candidates, refs, evs, table, tip_depth=lineage[-1].depth, threshold=threshold)
        logger.debug(
            "dead facts world=%s candidates=%d excluded=%d → %d", world_id, len(candidates), excluded, len(out)
        )
        return out, excluded

    async def dead_facts(
        self,
        world_id: WorldId,
        branch_id: BranchId,
        *,
        config: InsightConfig | None = None,
        threshold: int | None = None,
    ) -> list[Suspension]:
        """``GET /worlds/{id}/diagnostics/dead-facts?branch=``：自出生起从未产生后果的设定（只看定稿幕）。"""
        cfg = config or InsightConfig()
        b = await self.branches.get(branch_id)
        if b is None:
            raise NotFound("branch", branch_id)
        ch = await self.common.get_channel(b.channel_id)
        if ch.world_id != world_id:
            raise NotFound("branch", branch_id, "这条线不属于这个世界")
        if not b.tip_act_id:
            logger.info("dead facts: branch %s has no committed act", branch_id)
            return []
        th = threshold if threshold is not None else thresholds(ch, cfg).dead_fact
        lineage = list(await self.acts.lineage(b.tip_act_id))
        wf = await self.common.load_world_facts(world_id, ch.id)
        out, _ = await self.dead_facts_on(world_id, ch.id, lineage, wf, threshold=th)
        logger.info("dead facts world=%s branch=%s threshold=%d → %d", world_id, branch_id, th, len(out))
        return out
