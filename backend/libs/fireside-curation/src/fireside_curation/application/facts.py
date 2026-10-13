"""捡回 / 收进世界 / 修订 / 撤回（08-curation.md §4.8；03-domain-model.md §11.8）。立即生效。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId, BranchId, FactId
from fireside_kernel.triple import Triple
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.model import Fact, FactDraft, FactTermination, Knowledge, Presentation, Provenance
from fireside_world.domain.ports import TerminationRepository

from fireside_curation.domain.results import PickResult

if TYPE_CHECKING:
    from fireside_timeline.application.service import TimelineService
    from fireside_world.application.facts import FactService

    from fireside_curation.application._common import CurationCommonService

logger = logging.getLogger(__name__)


class CurationFactService(BaseService):
    """捡回 / 收进世界 / 修订 / 撤回。"""

    acts: ActRepository
    terminations: TerminationRepository
    timeline_service: TimelineService
    fact_service: FactService
    curation_common_service: CurationCommonService

    async def pick(self, fact_id: FactId, target_branch_id: BranchId) -> PickResult:
        """把另一条线的设定捡到目标线：出生于目标线草稿（无草稿则开整理草稿，D-014）。"""
        f = await self.fact_service.get_fact(fact_id)
        logger.info("pick fact=%s → branch=%s", fact_id, target_branch_id)
        if f.layer != "channel":
            raise ValidationError("这条设定在所有故事线上都有效，不需要采纳到正传", {"fact_id": f.id})
        b = await self.timeline_service.get_branch(target_branch_id)
        if b.channel_id != f.channel_id:
            raise ValidationError("只能在同一部剧本的故事线之间采纳设定", {"fact_id": f.id, "branch_id": b.id})
        head = b.draft_act_id or b.tip_act_id
        lineage = set(await self.acts.lineage_ids(head)) if head else set()
        if f.born_act_id in lineage:
            raise ValidationError("这条设定已经在这条线上了", {"fact_id": f.id, "branch_id": b.id})
        target, opened = await self.curation_common_service.ensure_draft(b.id)
        g = await self.fact_service.create_fact(
            FactDraft(
                world_id=f.world_id,
                layer="channel",
                channel_id=b.channel_id,
                born_act_id=target.id,
                statement=f.statement,
                structured=f.structured,
                knowledge=f.knowledge,
                presentation=f.presentation,
                tags=f.tags,
                provenance=Provenance(kind="picked", author_role=f.provenance.author_role, source_fact_id=f.id),
            ),
        )
        logger.info("picked fact=%s → new=%s draft=%s opened=%s", f.id, g.id, target.id, opened)
        return PickResult(fact=g, draft_act_id=target.id, draft_opened=opened)

    async def promote(
        self, fact_id: FactId, *, knowledge: Knowledge | None = None, presentation: Presentation | None = None
    ) -> Fact:
        """channel 层 → 世界层：新 fact 的 born_act_id 只是出处（D-027）；原 fact 全局撤回（note=promoted）。"""
        f = await self.fact_service.get_fact(fact_id)
        logger.info("promote fact=%s layer=%s", fact_id, f.layer)
        if f.layer != "channel":
            raise PreconditionFailed(
                ErrorCode.E_FACT_NOT_CHANNEL_LAYER, "只有剧本设定才能加入世界设定", {"fact_id": f.id}
            )
        k = (
            await self.curation_common_service.validate_knowledge(f.world_id, knowledge)
            if knowledge is not None
            else f.knowledge
        )
        pres = presentation or (f.presentation if knowledge is None else None)
        g = await self.fact_service.create_fact(
            FactDraft(
                world_id=f.world_id,
                layer="world",
                channel_id=None,
                born_act_id=f.born_act_id,
                statement=f.statement,
                structured=f.structured,
                knowledge=k,
                presentation=pres,
                tags=f.tags,
                provenance=Provenance(kind="promoted", author_role=f.provenance.author_role, source_fact_id=f.id),
            ),
        )
        if any(t.act_id is None for t in await self.terminations.for_facts([f.id])):
            logger.info("promote: fact %s was already ended everywhere; no new retraction", f.id)
        else:
            await self.fact_service.terminate_fact(f.id, act_id=None, cause="retract", cause_ref=g.id, note="promoted")
        logger.info("promoted fact=%s → world fact=%s", f.id, g.id)
        return g

    async def revise(
        self,
        fact_id: FactId,
        *,
        statement: str,
        structured: Triple | None = None,
        at_draft_act: ActId | None = None,
    ) -> Fact:
        """转交 world：世界层 → 全局终止旧版；channel 层 → 在 ``at_draft_act``（当前草稿）终止，无则全局。"""
        logger.info("revise fact=%s at_draft=%s", fact_id, at_draft_act)
        if at_draft_act is not None:
            a = await self.timeline_service.get_act(at_draft_act)
            if a.status != "draft":
                raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "修订只能落在草稿幕", {"act_id": at_draft_act})
        return await self.fact_service.revise_fact(
            fact_id, statement=statement, structured=structured, at_draft_act=at_draft_act
        )

    async def retract(self, fact_id: FactId, *, note: str | None = None) -> FactTermination:
        logger.info("retract fact=%s", fact_id)
        return await self.fact_service.retract_fact(fact_id, note=note)
