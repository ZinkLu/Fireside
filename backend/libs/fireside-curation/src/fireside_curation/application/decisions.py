"""草稿期决策：采纳 / 丢弃 / 裁决（08-curation.md §4.5 / §4.7）。决策可改，物化不可改。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Final, TypeGuard

from fireside_kernel.errors import ErrorCode, PreconditionFailed, ValidationError
from fireside_kernel.events import CandidateDecided, ConflictResolved
from fireside_world.domain.model import Knowledge, Layer, Presentation, default_presentation

from fireside_curation.application._common import decision_target, get_candidate, get_conflict, validate_knowledge
from fireside_curation.domain.candidate import Decision, FactCandidate
from fireside_curation.domain.conflict import RESOLUTION_CHOICES, Conflict, Resolution, ResolutionChoice
from fireside_curation.domain.ports import CurationRepos
from fireside_curation.domain.provenance_rules import default_knowledge
from fireside_curation.domain.results import AdoptResult, ResolveResult

logger = logging.getLogger(__name__)

_LAYERS: Final[tuple[str, ...]] = ("world", "channel")


def _is_choice(v: str) -> TypeGuard[ResolutionChoice]:
    return v in RESOLUTION_CHOICES


def _check_undecided(c: FactCandidate) -> None:
    if c.materialized_fact_id:
        raise PreconditionFailed(
            ErrorCode.E_CANDIDATE_DECIDED,
            "这条候选已经写进设定了",
            {"candidate_id": c.id, "fact_id": c.materialized_fact_id},
        )


async def _decide(
    repos: CurationRepos,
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
    derived_pres: Presentation
    if knowledge is None:
        if prev is not None and prev.layer == layer:
            knowledge, derived_pres = prev.knowledge, prev.presentation
        else:
            knowledge, derived_pres = default_knowledge(layer, c.author_role, c.default_known_by)
    else:
        knowledge = await validate_knowledge(repos, c.world_id, knowledge)
        derived_pres = default_presentation(knowledge)
    if presentation is not None and presentation not in ("boxed", "gm_notes"):
        raise ValidationError("未知的排版层", {"presentation": presentation})
    target, late, opened = await decision_target(repos, c)
    now = repos.clock.now()
    d = Decision(
        layer=layer,
        knowledge=knowledge,
        presentation=presentation or derived_pres,
        materialize_in_act_id=target,
        decided_at=now,
    )
    c2 = replace(c, status="adopted", decision=d, decided_at=now)
    await repos.candidates.save(c2)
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


async def adopt(
    repos: CurationRepos,
    candidate_id: str,
    *,
    layer: Layer | None = None,
    knowledge: Knowledge | None = None,
    presentation: Presentation | None = None,
) -> AdoptResult:
    """草稿期：出生于候选所在幕；幕已定稿：挂到其分支的草稿（无则开整理草稿，响应带 draft_act_id）。"""
    c = await get_candidate(repos, candidate_id)
    logger.info("adopt candidate=%s status=%s layer=%s", candidate_id, c.status, layer)
    _check_undecided(c)
    if c.status == "discarded":
        raise PreconditionFailed(ErrorCode.E_CANDIDATE_DECIDED, "这条候选已经放弃了", {"candidate_id": c.id})
    open_structural = [
        k.id for k in await repos.conflicts.list_for_candidate(c.id) if k.status == "open" and k.kind == "structural"
    ]
    if open_structural:
        logger.info("adopt blocked candidate=%s open structural conflicts=%s", c.id, open_structural)
        raise ValidationError("先决定哪个作数，再采纳这条", {"conflict_ids": open_structural})
    c2, draft_act_id, opened = await _decide(repos, c, layer=layer, knowledge=knowledge, presentation=presentation)
    repos.collect(CandidateDecided(channel_id=c.channel_id, act_id=c.act_id, candidate_id=c.id, status=c2.status))
    return AdoptResult(candidate=c2, draft_act_id=draft_act_id, draft_opened=opened)


async def discard(repos: CurationRepos, candidate_id: str) -> FactCandidate:
    """丢弃；该候选尚未裁决的冲突一并按"保留原来的"了结。"""
    c = await get_candidate(repos, candidate_id)
    logger.info("discard candidate=%s status=%s", candidate_id, c.status)
    _check_undecided(c)
    if c.status == "discarded":
        logger.debug("discard is idempotent candidate=%s", c.id)
        return c
    now = repos.clock.now()
    for k in await repos.conflicts.list_for_candidate(c.id):
        if k.status == "open":
            k2 = replace(k, status="resolved", resolution=Resolution(choice="keep_existing", resolved_at=now))
            await repos.conflicts.save(k2)
            repos.collect(
                ConflictResolved(channel_id=k.channel_id, act_id=k.act_id, conflict_id=k.id, choice="keep_existing")
            )
            logger.info("conflict %s closed as keep_existing because candidate %s was discarded", k.id, c.id)
    c2 = replace(c, status="discarded", decision=None, decided_at=now)
    await repos.candidates.save(c2)
    repos.collect(CandidateDecided(channel_id=c.channel_id, act_id=c.act_id, candidate_id=c.id, status="discarded"))
    return c2


async def resolve(repos: CurationRepos, conflict_id: str, choice: str) -> ResolveResult:
    """keep_existing / take_new / both_as_claim / both_hold（仅语义冲突）。已裁决 → E_CONFLICT_RESOLVED。"""
    k = await get_conflict(repos, conflict_id)
    logger.info("resolve conflict=%s kind=%s choice=%s", conflict_id, k.kind, choice)
    if k.status == "resolved":
        raise PreconditionFailed(ErrorCode.E_CONFLICT_RESOLVED, "这处相抵已经决定过了", {"conflict_id": k.id})
    if not _is_choice(choice):
        raise ValidationError("未知的裁决选项", {"choice": choice, "allowed": sorted(RESOLUTION_CHOICES)})
    if choice == "both_hold" and k.kind != "semantic":
        raise ValidationError("这两条在结构上不可能同时成立，请选其一", {"conflict_id": k.id, "kind": k.kind})
    c = await get_candidate(repos, k.candidate_id)
    _check_undecided(c)
    now = repos.clock.now()
    k2: Conflict = replace(k, status="resolved", resolution=Resolution(choice=choice, resolved_at=now))
    draft_act_id: str | None = None
    opened = False
    await repos.conflicts.save(k2)  # 先了结本条，_decide 内的结构冲突检查看到的是最新状态
    if choice in ("take_new", "both_hold"):
        c2, draft_act_id, opened = await _decide(repos, c, layer=None, knowledge=None, presentation=None)
        if choice == "take_new":
            k2 = replace(k2, materialize_in_act_id=c2.materialize_in_act_id)
            await repos.conflicts.save(k2)
    else:
        remaining = [x for x in await repos.conflicts.list_for_candidate(c.id) if x.status == "open" and x.id != k.id]
        if c.status == "adopted" or remaining:
            logger.debug("candidate %s kept as %s (remaining open conflicts=%d)", c.id, c.status, len(remaining))
            c2 = c
        else:
            c2 = replace(c, status="discarded", decision=None, decided_at=now)
            await repos.candidates.save(c2)
    repos.collect(ConflictResolved(channel_id=k.channel_id, act_id=k.act_id, conflict_id=k.id, choice=choice))
    if c2 is not c:
        repos.collect(CandidateDecided(channel_id=c.channel_id, act_id=c.act_id, candidate_id=c.id, status=c2.status))
    logger.info("conflict resolved id=%s choice=%s candidate=%s → %s", k.id, choice, c.id, c2.status)
    return ResolveResult(conflict=k2, candidate=c2, draft_act_id=draft_act_id, draft_opened=opened)
