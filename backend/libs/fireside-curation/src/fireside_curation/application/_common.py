"""用例共享的读取与草稿辅助。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId, AnnotationId, BranchId, CandidateId, ConflictId, WorldId
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.model import Knowledge
from fireside_world.domain.ports import EntityRepository

from fireside_curation.domain.annotation import Annotation
from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict
from fireside_curation.domain.ports import AnnotationRepository, CandidateRepository, ConflictRepository

if TYPE_CHECKING:
    from fireside_timeline.application.service import TimelineService

logger = logging.getLogger(__name__)


class CurationCommonService(BaseService):
    """curation 用例共享的读取与草稿辅助。"""

    acts: ActRepository
    annotations: AnnotationRepository
    candidates: CandidateRepository
    conflicts: ConflictRepository
    entities: EntityRepository
    timeline_service: TimelineService

    async def get_candidate(self, candidate_id: CandidateId) -> FactCandidate:
        c = await self.candidates.get(candidate_id)
        if c is None:
            raise NotFound("candidate", candidate_id)
        return c

    async def get_conflict(self, conflict_id: ConflictId) -> Conflict:
        k = await self.conflicts.get(conflict_id)
        if k is None:
            raise NotFound("conflict", conflict_id)
        return k

    async def get_annotation(self, annotation_id: AnnotationId) -> Annotation:
        a = await self.annotations.get(annotation_id)
        if a is None:
            raise NotFound("annotation", annotation_id)
        return a

    async def ensure_draft(self, branch_id: BranchId) -> tuple[Act, bool]:
        """分支已有草稿 → 用之；否则开一幕整理草稿（reason="tidy"，D-014）。返回 (草稿, 是否新开)。"""
        b = await self.timeline_service.get_branch(branch_id)
        if b.draft_act_id:
            logger.debug("ensure_draft reuse branch=%s draft=%s", branch_id, b.draft_act_id)
            return await self.timeline_service.get_act(b.draft_act_id), False
        act = await self.timeline_service.open_draft(branch_id, reason="tidy", force=True)
        logger.info("tidy draft opened branch=%s act=%s", branch_id, act.id)
        return act, True

    async def decision_target(self, c: FactCandidate) -> tuple[ActId, bool, bool]:
        """决策的物化目标幕：草稿期 = 候选所在幕；幕已定稿 = 其创建分支的草稿（无则开整理草稿）。

        返回 (目标幕 id, 是否迟采纳, 是否新开了整理草稿)。已有决策且其目标仍是草稿时沿用。
        """
        act = await self.timeline_service.get_act(c.act_id)
        if act.status == "draft":
            return act.id, False, False
        if act.status != "committed":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经弃掉了", {"act_id": act.id})
        if c.decision is not None and c.decision.materialize_in_act_id != act.id:
            prev = await self.acts.get(c.decision.materialize_in_act_id)
            if prev is not None and prev.status == "draft":
                logger.debug("decision target reuse previous draft=%s candidate=%s", prev.id, c.id)
                return prev.id, True, False
        target, opened = await self.ensure_draft(act.branch_id)
        return target.id, True, opened

    async def validate_knowledge(self, world_id: WorldId, k: Knowledge) -> Knowledge:
        """尽早拦下非法的知晓者（定稿时 world 还会再校验一次）。"""
        if k.scope == "common":
            if k.known_by:
                raise ValidationError("公共知识不需要列出知晓者", {"known_by": list(k.known_by)})
            return k
        if k.scope != "secret":
            raise ValidationError("未知的知晓范围", {"scope": k.scope})
        known = tuple(dict.fromkeys(k.known_by))
        for eid in known:
            e = await self.entities.get(eid)
            if e is None or e.world_id != world_id or e.kind != "character":
                raise ValidationError("知晓者必须是本世界的人物", {"entity_id": eid})
        return Knowledge(scope="secret", known_by=known)
