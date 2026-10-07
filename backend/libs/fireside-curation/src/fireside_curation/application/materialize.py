"""定稿事务内物化决策（08-curation.md §4.6）与弃稿 / 重推的清理（§4.9）。参与式、幂等。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.ids import ActId
from fireside_timeline.domain.ports import ActRepository
from fireside_world.domain.model import FactDraft, Provenance
from fireside_world.domain.ports import FactRepository, TerminationRepository

from fireside_curation.domain.ports import AnnotationRepository, CandidateRepository, ConflictRepository
from fireside_curation.domain.results import Materialized
from fireside_curation.domain.structural import single_valued_contradictions

if TYPE_CHECKING:
    from fireside_timeline.application.service import TimelineService
    from fireside_world.application.facts import FactService
    from fireside_world.application.queries import WorldQueryService

logger = logging.getLogger(__name__)


class MaterializeService(BaseService):
    """定稿事务内物化决策；弃稿 / 重推的清理。"""

    acts: ActRepository
    annotations: AnnotationRepository
    candidates: CandidateRepository
    conflicts: ConflictRepository
    facts: FactRepository
    terminations: TerminationRepository
    timeline_service: TimelineService
    fact_service: FactService
    world_query_service: WorldQueryService

    async def materialize_adopted(self, act_id: ActId) -> Materialized:
        """把 ``materialize_in_act_id = act`` 的已采纳候选写成 Fact、take_new 冲突写成终止记录。

        前置：待物化集合内部无单值谓词矛盾，否则 ``E_VALIDATION(details.pairs)`` 阻止定稿。
        幂等键：``materialized_fact_id`` / ``materialized_termination_id``；重复调用无副作用。
        """
        act = await self.timeline_service.get_act(act_id)
        if act.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿幕可以写入决定", {"act_id": act_id})
        cs = list(await self.candidates.list_to_materialize(act_id))
        ks = list(await self.conflicts.list_to_materialize(act_id))
        logger.info("materialize act=%s candidates=%d terminations=%d", act_id, len(cs), len(ks))
        pairs = single_valued_contradictions(cs)
        if pairs:
            logger.info("materialize blocked act=%s contradictory pairs=%s", act_id, pairs)
            raise ValidationError(
                "有几条要采纳的设定互相矛盾，先放弃其中一条",
                {
                    "pairs": [list(p) for p in pairs],
                    "blockers": [{"kind": "contradictory_candidates", "candidate_ids": list(p)} for p in pairs],
                },
            )
        out = Materialized()
        effective_ids: set[str] | None = None
        for c in cs:
            d = c.decision
            if d is None:  # list_to_materialize 只返回已采纳的候选；防御性跳过
                logger.warning("candidate %s adopted without decision; skipped", c.id)
                continue
            if c.duplicate_of_fact_id:
                if effective_ids is None:
                    effective_ids = {
                        f.id
                        for f in await self.world_query_service.effective_facts_query(
                            c.world_id, act.channel_id, act_id
                        )
                    }
                if c.duplicate_of_fact_id in effective_ids:
                    await self.candidates.save(replace(c, materialized_fact_id=c.duplicate_of_fact_id))
                    logger.info("candidate %s duplicates effective fact %s; no new fact", c.id, c.duplicate_of_fact_id)
                    continue
            f = await self.fact_service.create_fact(
                FactDraft(
                    world_id=c.world_id,
                    layer=d.layer,
                    statement=c.statement,
                    structured=c.structured,
                    channel_id=act.channel_id if d.layer == "channel" else None,
                    born_act_id=act_id,
                    knowledge=d.knowledge,
                    presentation=d.presentation,
                    provenance=Provenance(
                        kind="driver" if c.author_role == "driver" else "adopted",
                        author_role=c.author_role,
                        source_event_ids=c.source_event_ids,
                        source_candidate_id=c.id,
                    ),
                ),
            )
            await self.candidates.save(replace(c, materialized_fact_id=f.id))
            out.facts.append(f)
            logger.debug("candidate %s → fact %s", c.id, f.id)
        lineage = set(await self.acts.lineage_ids(act_id))
        for k in ks:
            existing = [
                t
                for t in await self.terminations.for_facts([k.existing_fact_id])
                if t.act_id is None or t.act_id in lineage
            ]
            if existing:
                await self.conflicts.save(replace(k, materialized_termination_id=existing[0].id))
                logger.info(
                    "conflict %s: fact %s already ended on this line (%s)", k.id, k.existing_fact_id, existing[0].id
                )
                continue
            t = await self.fact_service.terminate_fact(
                k.existing_fact_id, act_id=act_id, cause="resolution", cause_ref=k.id
            )
            await self.conflicts.save(replace(k, materialized_termination_id=t.id))
            out.terminations.append(t)
            logger.debug("conflict %s → termination %s", k.id, t.id)
        logger.info("materialized act=%s facts=%d terminations=%d", act_id, len(out.facts), len(out.terminations))
        return out

    async def clear_act_decisions(self, act_id: ActId, *, keep_picked: bool) -> None:
        """redo（keep_picked=True）/ 弃稿（False）。

        删除本幕候选与冲突；把指向本幕的他幕迟采纳决策重置（候选 → pending / conflicted，冲突 → open）；
        ``keep_picked=False`` 时再删除出生于本草稿的 fact、落在本草稿的终止记录与本幕批注。
        """
        act = await self.timeline_service.get_act(act_id)
        if act.status == "committed":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "定稿的幕不能清理", {"act_id": act_id})
        n_conf = await self.conflicts.delete_for_act(act_id)
        n_cand = await self.candidates.delete_for_act(act_id)
        reset_k = 0
        for k in await self.conflicts.list_by_materialize_target(act_id):
            if k.materialized_termination_id:
                continue
            await self.conflicts.save(replace(k, status="open", resolution=None, materialize_in_act_id=None))
            reset_k += 1
        reset_c = 0
        for c in await self.candidates.list_by_materialize_target(act_id):
            if c.materialized_fact_id:
                continue
            still_open = any(k.status == "open" for k in await self.conflicts.list_for_candidate(c.id))
            await self.candidates.save(
                replace(c, status="conflicted" if still_open else "pending", decision=None, decided_at=None)
            )
            reset_c += 1
        removed_facts: list[str] = []
        n_ann = 0
        if not keep_picked:
            removed_facts = list(await self.facts.delete_born_in_draft(act_id))
            await self.terminations.delete_for_draft(act_id)
            n_ann = await self.annotations.delete_for_act(act_id)
        logger.info(
            "act decisions cleared act=%s keep_picked=%s candidates=%d conflicts=%d reset_candidates=%d "
            "reset_conflicts=%d facts_removed=%d annotations_removed=%d",
            act_id,
            keep_picked,
            n_cand,
            n_conf,
            reset_c,
            reset_k,
            len(removed_facts),
            n_ann,
        )
