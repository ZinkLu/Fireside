"""定稿事务内物化决策（08-curation.md §4.6）与弃稿 / 重推的清理（§4.9）。参与式、幂等。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_timeline.application import service as tl
from fireside_world.application.facts import create_fact, terminate_fact
from fireside_world.application.queries import effective_facts_query
from fireside_world.domain.model import FactDraft, Provenance

from fireside_curation.domain.results import Materialized
from fireside_curation.domain.structural import single_valued_contradictions

logger = logging.getLogger(__name__)


def materialize_adopted(uow: Any, act_id: str) -> Materialized:
    """把 ``materialize_in_act_id = act`` 的已采纳候选写成 Fact、take_new 冲突写成终止记录。

    前置：待物化集合内部无单值谓词矛盾，否则 ``E_VALIDATION(details.pairs)`` 阻止定稿。
    幂等键：``materialized_fact_id`` / ``materialized_termination_id``；重复调用无副作用。
    """
    act = tl.get_act(uow, act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿幕可以写入决定", {"act_id": act_id})
    cs = list(uow.candidates.list_to_materialize(act_id))
    ks = list(uow.conflicts.list_to_materialize(act_id))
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
        assert d is not None
        if c.duplicate_of_fact_id:
            if effective_ids is None:
                effective_ids = {f.id for f in effective_facts_query(uow, c.world_id, act.channel_id, act_id)}
            if c.duplicate_of_fact_id in effective_ids:
                uow.candidates.save(replace(c, materialized_fact_id=c.duplicate_of_fact_id))
                logger.info("candidate %s duplicates effective fact %s; no new fact", c.id, c.duplicate_of_fact_id)
                continue
        f = create_fact(
            uow,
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
        uow.candidates.save(replace(c, materialized_fact_id=f.id))
        out.facts.append(f)
        logger.debug("candidate %s → fact %s", c.id, f.id)
    lineage = set(uow.acts.lineage_ids(act_id))
    for k in ks:
        existing = [
            t for t in uow.terminations.for_facts([k.existing_fact_id]) if t.act_id is None or t.act_id in lineage
        ]
        if existing:
            uow.conflicts.save(replace(k, materialized_termination_id=existing[0].id))
            logger.info(
                "conflict %s: fact %s already ended on this line (%s)", k.id, k.existing_fact_id, existing[0].id
            )
            continue
        t = terminate_fact(uow, k.existing_fact_id, act_id=act_id, cause="resolution", cause_ref=k.id)
        uow.conflicts.save(replace(k, materialized_termination_id=t.id))
        out.terminations.append(t)
        logger.debug("conflict %s → termination %s", k.id, t.id)
    logger.info("materialized act=%s facts=%d terminations=%d", act_id, len(out.facts), len(out.terminations))
    return out


def clear_act_decisions(uow: Any, act_id: str, *, keep_picked: bool) -> None:
    """redo（keep_picked=True）/ 弃稿（False）。

    删除本幕候选与冲突；把指向本幕的他幕迟采纳决策重置（候选 → pending / conflicted，冲突 → open）；
    ``keep_picked=False`` 时再删除出生于本草稿的 fact、落在本草稿的终止记录与本幕批注。
    """
    act = tl.get_act(uow, act_id)
    if act.status == "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "定稿的幕不能清理", {"act_id": act_id})
    n_conf = uow.conflicts.delete_for_act(act_id)
    n_cand = uow.candidates.delete_for_act(act_id)
    reset_k = 0
    for k in uow.conflicts.list_by_materialize_target(act_id):
        if k.materialized_termination_id:
            continue
        uow.conflicts.save(replace(k, status="open", resolution=None, materialize_in_act_id=None))
        reset_k += 1
    reset_c = 0
    for c in uow.candidates.list_by_materialize_target(act_id):
        if c.materialized_fact_id:
            continue
        still_open = any(k.status == "open" for k in uow.conflicts.list_for_candidate(c.id))
        uow.candidates.save(
            replace(c, status="conflicted" if still_open else "pending", decision=None, decided_at=None)
        )
        reset_c += 1
    removed_facts: list[str] = []
    n_ann = 0
    if not keep_picked:
        removed_facts = list(uow.facts.delete_born_in_draft(act_id))
        uow.terminations.delete_for_draft(act_id)
        n_ann = uow.annotations.delete_for_act(act_id)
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
