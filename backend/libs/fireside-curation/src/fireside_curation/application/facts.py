"""捡回 / 收进世界 / 修订 / 撤回（08-curation.md §4.8；03-domain-model.md §11.8）。立即生效。"""

from __future__ import annotations

import logging

from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.triple import Triple
from fireside_timeline.application import service as tl
from fireside_world.application import facts as wf
from fireside_world.domain.model import Fact, FactDraft, FactTermination, Knowledge, Presentation, Provenance

from fireside_curation.application._common import ensure_draft, validate_knowledge, world_view
from fireside_curation.domain.ports import CurationRepos
from fireside_curation.domain.results import PickResult

logger = logging.getLogger(__name__)


async def pick(repos: CurationRepos, fact_id: str, target_branch_id: str) -> PickResult:
    """把另一条线的设定捡到目标线：出生于目标线草稿（无草稿则开整理草稿，D-014）。"""
    f = await wf.get_fact(world_view(repos), fact_id)
    logger.info("pick fact=%s → branch=%s", fact_id, target_branch_id)
    if f.layer != "channel":
        raise ValidationError("这条设定在所有线上都作数，不需要捡回", {"fact_id": f.id})
    b = await tl.get_branch(repos, target_branch_id)
    if b.channel_id != f.channel_id:
        raise ValidationError("只能在同一部剧本的线之间捡回设定", {"fact_id": f.id, "branch_id": b.id})
    head = b.draft_act_id or b.tip_act_id
    lineage = set(await repos.acts.lineage_ids(head)) if head else set()
    if f.born_act_id in lineage:
        raise ValidationError("这条设定已经在这条线上了", {"fact_id": f.id, "branch_id": b.id})
    target, opened = await ensure_draft(repos, b.id)
    g = await wf.create_fact(
        world_view(repos),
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
    repos: CurationRepos, fact_id: str, *, knowledge: Knowledge | None = None, presentation: Presentation | None = None
) -> Fact:
    """channel 层 → 世界层：新 fact 的 born_act_id 只是出处（D-027）；原 fact 全局撤回（note=promoted）。"""
    f = await wf.get_fact(world_view(repos), fact_id)
    logger.info("promote fact=%s layer=%s", fact_id, f.layer)
    if f.layer != "channel":
        raise PreconditionFailed(
            ErrorCode.E_FACT_NOT_CHANNEL_LAYER, "只有只属于这次的设定才能收进世界", {"fact_id": f.id}
        )
    k = await validate_knowledge(repos, f.world_id, knowledge) if knowledge is not None else f.knowledge
    pres = presentation or (f.presentation if knowledge is None else None)
    g = await wf.create_fact(
        world_view(repos),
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
    if any(t.act_id is None for t in await repos.terminations.for_facts([f.id])):
        logger.info("promote: fact %s was already ended everywhere; no new retraction", f.id)
    else:
        await wf.terminate_fact(world_view(repos), f.id, act_id=None, cause="retract", cause_ref=g.id, note="promoted")
    logger.info("promoted fact=%s → world fact=%s", f.id, g.id)
    return g


async def revise(
    repos: CurationRepos,
    fact_id: str,
    *,
    statement: str,
    structured: Triple | None = None,
    at_draft_act: str | None = None,
) -> Fact:
    """转交 world：世界层 → 全局终止旧版；channel 层 → 在 ``at_draft_act``（当前草稿）终止，无则全局。"""
    logger.info("revise fact=%s at_draft=%s", fact_id, at_draft_act)
    if at_draft_act is not None:
        a = await tl.get_act(repos, at_draft_act)
        if a.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "修订只能落在草稿幕", {"act_id": at_draft_act})
    return await wf.revise_fact(
        world_view(repos), fact_id, statement=statement, structured=structured, at_draft_act=at_draft_act
    )


async def retract(repos: CurationRepos, fact_id: str, *, note: str | None = None) -> FactTermination:
    logger.info("retract fact=%s", fact_id)
    return await wf.retract_fact(world_view(repos), fact_id, note=note)
