"""草稿期决策：采纳 / 丢弃 / 裁决（08-curation.md §4.5 / §4.7）。决策可改，物化不可改。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.events import CandidateDecided, ConflictResolved
from fireside_world.domain.model import Knowledge, Layer, Presentation, default_presentation

from fireside_curation.application._common import decision_target, get_candidate, get_conflict, validate_knowledge
from fireside_curation.domain.candidate import Decision, FactCandidate
from fireside_curation.domain.conflict import RESOLUTION_CHOICES, Conflict, Resolution
from fireside_curation.domain.provenance_rules import default_knowledge
from fireside_curation.domain.results import AdoptResult, ResolveResult

logger = logging.getLogger(__name__)

_LAYERS = ("world", "channel")


def _check_undecided(c: FactCandidate) -> None:
    if c.materialized_fact_id:
        raise PreconditionFailed(
            ErrorCode.E_CANDIDATE_DECIDED,
            "这条候选已经写进设定了",
            {"candidate_id": c.id, "fact_id": c.materialized_fact_id},
        )


def _decide(
    uow: Any,
    c: FactCandidate,
    *,
    layer: Layer | None,
    knowledge: Knowledge | None,
    presentation: Presentation | None,
) -> tuple[FactCandidate, str | None, bool]:
    """把候选置为 adopted 并写决策；返回 (新候选, 迟采纳目标草稿 | None, 是否新开整理草稿)。"""
    prev = c.decision
    layer = layer or (prev.layer if prev else c.default_layer)
    if layer not in _LAYERS:
        raise ValidationError("未知的归属", {"layer": layer})
    if knowledge is None:
        if prev is not None and prev.layer == layer:
            knowledge, derived_pres = prev.knowledge, prev.presentation
        else:
            knowledge, derived_pres = default_knowledge(layer, c.author_role, c.default_known_by)
    else:
        knowledge = validate_knowledge(uow, c.world_id, knowledge)
        derived_pres = default_presentation(knowledge)
    if presentation is not None and presentation not in ("boxed", "gm_notes"):
        raise ValidationError("未知的排版层", {"presentation": presentation})
    target, late, opened = decision_target(uow, c)
    now = uow.clock.now()
    d = Decision(
        layer=layer,
        knowledge=knowledge,
        presentation=presentation or derived_pres,
        materialize_in_act_id=target,
        decided_at=now,
    )
    c2 = replace(c, status="adopted", decision=d, decided_at=now)
    uow.candidates.save(c2)
    logger.info(
        "candidate adopted id=%s layer=%s scope=%s target=%s late=%s opened=%s",
        c.id,
        layer,
        knowledge.scope,
        target,
        late,
        opened,
    )
    return c2, (target if late else None), opened


def adopt(
    uow: Any,
    candidate_id: str,
    *,
    layer: Layer | None = None,
    knowledge: Knowledge | None = None,
    presentation: Presentation | None = None,
) -> AdoptResult:
    """草稿期：出生于候选所在幕；幕已定稿：挂到其分支的草稿（无则开整理草稿，响应带 draft_act_id）。"""
    c = get_candidate(uow, candidate_id)
    logger.info("adopt candidate=%s status=%s layer=%s", candidate_id, c.status, layer)
    _check_undecided(c)
    if c.status == "discarded":
        raise PreconditionFailed(ErrorCode.E_CANDIDATE_DECIDED, "这条候选已经放弃了", {"candidate_id": c.id})
    open_structural = [
        k.id for k in uow.conflicts.list_for_candidate(c.id) if k.status == "open" and k.kind == "structural"
    ]
    if open_structural:
        raise ValidationError("先决定哪个作数，再采纳这条", {"conflict_ids": open_structural})
    c2, draft_act_id, opened = _decide(uow, c, layer=layer, knowledge=knowledge, presentation=presentation)
    uow.collect(CandidateDecided(channel_id=c.channel_id, act_id=c.act_id, candidate_id=c.id, status=c2.status))
    return AdoptResult(candidate=c2, draft_act_id=draft_act_id, draft_opened=opened)


def discard(uow: Any, candidate_id: str) -> FactCandidate:
    """丢弃；该候选尚未裁决的冲突一并按"保留原来的"了结。"""
    c = get_candidate(uow, candidate_id)
    logger.info("discard candidate=%s status=%s", candidate_id, c.status)
    _check_undecided(c)
    if c.status == "discarded":
        return c
    now = uow.clock.now()
    for k in uow.conflicts.list_for_candidate(c.id):
        if k.status == "open":
            k2 = replace(k, status="resolved", resolution=Resolution(choice="keep_existing", resolved_at=now))
            uow.conflicts.save(k2)
            uow.collect(
                ConflictResolved(channel_id=k.channel_id, act_id=k.act_id, conflict_id=k.id, choice="keep_existing")
            )
            logger.info("conflict %s closed as keep_existing because candidate %s was discarded", k.id, c.id)
    c2 = replace(c, status="discarded", decision=None, decided_at=now)
    uow.candidates.save(c2)
    uow.collect(CandidateDecided(channel_id=c.channel_id, act_id=c.act_id, candidate_id=c.id, status="discarded"))
    return c2


def resolve(uow: Any, conflict_id: str, choice: str) -> ResolveResult:
    """keep_existing / take_new / both_as_claim / both_hold（仅语义冲突）。已裁决 → E_CONFLICT_RESOLVED。"""
    k = get_conflict(uow, conflict_id)
    logger.info("resolve conflict=%s kind=%s choice=%s", conflict_id, k.kind, choice)
    if k.status == "resolved":
        raise PreconditionFailed(ErrorCode.E_CONFLICT_RESOLVED, "这处相抵已经决定过了", {"conflict_id": k.id})
    if choice not in RESOLUTION_CHOICES:
        raise ValidationError("未知的裁决选项", {"choice": choice, "allowed": sorted(RESOLUTION_CHOICES)})
    if choice == "both_hold" and k.kind != "semantic":
        raise ValidationError("这两条在结构上不可能同时成立，请选其一", {"conflict_id": k.id, "kind": k.kind})
    c = get_candidate(uow, k.candidate_id)
    _check_undecided(c)
    now = uow.clock.now()
    k2: Conflict = replace(k, status="resolved", resolution=Resolution(choice=choice, resolved_at=now))  # type: ignore[arg-type]
    draft_act_id: str | None = None
    opened = False
    uow.conflicts.save(k2)  # 先了结本条，_decide 内的结构冲突检查看到的是最新状态
    if choice in ("take_new", "both_hold"):
        c2, draft_act_id, opened = _decide(uow, c, layer=None, knowledge=None, presentation=None)
        if choice == "take_new":
            assert c2.decision is not None
            k2 = replace(k2, materialize_in_act_id=c2.decision.materialize_in_act_id)
            uow.conflicts.save(k2)
    else:
        remaining = [x for x in uow.conflicts.list_for_candidate(c.id) if x.status == "open" and x.id != k.id]
        if c.status == "adopted":
            c2 = c
        elif remaining:
            c2 = c
        else:
            c2 = replace(c, status="discarded", decision=None, decided_at=now)
            uow.candidates.save(c2)
    uow.collect(ConflictResolved(channel_id=k.channel_id, act_id=k.act_id, conflict_id=k.id, choice=choice))
    if c2 is not c:
        uow.collect(CandidateDecided(channel_id=c.channel_id, act_id=c.act_id, candidate_id=c.id, status=c2.status))
    logger.info("conflict resolved id=%s choice=%s candidate=%s → %s", k.id, choice, c.id, c2.status)
    return ResolveResult(conflict=k2, candidate=c2, draft_act_id=draft_act_id, draft_opened=opened)
