"""语义冲突的缺省端口实现（Q-007 缺省关闭语义检测）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.ids import FactId, WorldId
from fireside_world.domain.model import Fact

from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.ports import SemanticVerdict

logger = logging.getLogger(__name__)


class NullSemanticConflictJudge:
    """永不产生冲突。"""

    async def judge(
        self, candidate: FactCandidate, existing: Sequence[Fact], *, attribution: ModelAttribution = ModelAttribution()
    ) -> Sequence[SemanticVerdict]:
        logger.debug("null semantic judge candidate=%s existing=%d", candidate.id, len(existing))
        return []


class NullRetrieval:
    """不做相似度排序：按给定顺序取前 k 条。"""

    async def similar_facts(
        self, world_id: WorldId, text: str, k: int, candidate_fact_ids: Sequence[FactId]
    ) -> Sequence[FactId]:
        logger.debug("null retrieval world=%s k=%d pool=%d", world_id, k, len(candidate_fact_ids))
        return list(candidate_fact_ids)[:k]
