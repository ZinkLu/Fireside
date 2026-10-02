"""总结 → 登记候选 → 冲突检测（08-curation.md §4.1 / §4.3 / §4.4 / §5.1）。参与式：加入调用方 UoW。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed
from fireside_kernel.ids import new_candidate_id, new_conflict_id
from fireside_kernel.triple import validate_triple_shape
from fireside_timeline.application import service as tl
from fireside_world.application.queries import effective_facts_query
from fireside_world.domain.model import Fact
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry

from fireside_curation.application.null_adapters import NullRetrieval, NullSemanticConflictJudge
from fireside_curation.domain.candidate import CandidateDraft, FactCandidate
from fireside_curation.domain.conflict import Conflict
from fireside_curation.domain.ports import Retrieval, SemanticConflictJudge
from fireside_curation.domain.provenance_rules import (
    CandidateRejected,
    author_role_of,
    default_known_by,
    default_layer,
)
from fireside_curation.domain.structural import structural_conflicts

logger = logging.getLogger(__name__)

SEMANTIC_TOP_K = 8


def seat_entity_map(uow: Any, channel_id: str) -> dict[str, str | None]:
    """席位 → 角色；驱动席映射为 None。"""
    return {s.id: (s.entity_id if s.role == "character" else None) for s in uow.seats.by_channel(channel_id)}


def _clean_structured(draft: CandidateDraft, registry: PredicateRegistry) -> Any:
    if draft.structured is None:
        return None
    try:
        validate_triple_shape(draft.structured)
        registry.validate(draft.structured)
    except DomainError as exc:
        logger.warning("candidate draft structured triple dropped (%s): %r", exc.message, draft.structured)
        return None
    return draft.structured


def register_candidates(
    uow: Any,
    act_id: str,
    drafts: Sequence[CandidateDraft],
    *,
    semantic_enabled: bool = False,
    judge: SemanticConflictJudge | None = None,
    retrieval: Retrieval | None = None,
    registry: PredicateRegistry = DEFAULT_REGISTRY,
) -> list[FactCandidate]:
    """草稿 → 候选（补 author_role / default_layer / default_known_by），再做冲突检测。

    无证据、证据都不在本幕、证据全为系统事件的草稿被拒（记 warning，不入库，不影响同批其他条）。
    语义检测关闭时，``judge`` / ``retrieval`` 一次都不会被调用（AC-CUR-01）。
    """
    act = tl.get_act(uow, act_id)
    if act.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿", {"act_id": act_id})
    channel = uow.channels.get(act.channel_id)
    if channel is None:
        raise NotFound("channel", act.channel_id)
    logger.info("register candidates act=%s drafts=%d semantic=%s", act_id, len(drafts), semantic_enabled)
    seat_map = seat_entity_map(uow, channel.id)
    now = uow.clock.now()
    out: list[FactCandidate] = []
    for i, d in enumerate(drafts):
        statement = (d.statement or "").strip()
        if not statement:
            logger.warning("candidate draft #%d rejected: empty statement act=%s", i, act_id)
            continue
        ids = tuple(dict.fromkeys(d.source_event_ids))
        events = [e for e in uow.events.get_many(ids) if e.act_id == act_id] if ids else []
        if len(events) < len(ids):
            logger.warning(
                "candidate draft #%d: %d evidence id(s) dropped (missing or not in act %s)",
                i,
                len(ids) - len(events),
                act_id,
            )
        try:
            role = author_role_of(events)
        except CandidateRejected as exc:
            logger.warning(
                "candidate draft #%d rejected act=%s reason=%s statement=%r", i, act_id, exc.reason, statement[:40]
            )
            continue
        order = {eid: n for n, eid in enumerate(ids)}
        events.sort(key=lambda e: order.get(e.id, 0))
        c = FactCandidate(
            id=new_candidate_id(),
            act_id=act_id,
            channel_id=channel.id,
            world_id=channel.world_id,
            statement=statement,
            structured=_clean_structured(d, registry),
            gate1_reason=d.gate1_reason,
            source_event_ids=tuple(e.id for e in events),
            author_role=role,
            default_layer=default_layer(role),
            default_known_by=default_known_by(events, seat_map),
            created_at=now,
        )
        logger.debug("candidate %s role=%s layer=%s known_by=%s", c.id, role, c.default_layer, c.default_known_by)
        out.append(c)
    if not out:
        logger.info("register candidates act=%s → none accepted", act_id)
        return []
    effective = effective_facts_query(uow, channel.world_id, channel.id, act_id)
    out, conflicts = detect_conflicts(
        uow,
        act_id,
        out,
        effective,
        semantic_enabled=semantic_enabled,
        judge=judge,
        retrieval=retrieval,
        single_valued=registry.single_valued,
    )
    uow.candidates.add_many(out)
    if conflicts:
        uow.conflicts.add_many(conflicts)
    logger.info(
        "register candidates act=%s → %d candidate(s), %d conflict(s), %d duplicate(s)",
        act_id,
        len(out),
        len(conflicts),
        sum(1 for c in out if c.duplicate_of_fact_id),
    )
    return out


def detect_conflicts(
    uow: Any,
    act_id: str,
    candidates: Sequence[FactCandidate],
    effective: Sequence[Fact],
    *,
    semantic_enabled: bool = False,
    judge: SemanticConflictJudge | None = None,
    retrieval: Retrieval | None = None,
    single_valued: Any = None,
) -> tuple[list[FactCandidate], list[Conflict]]:
    """结构冲突（零 LLM）+ 可选语义冲突。返回 (带 status / conflict_ids / duplicate 的候选, 新冲突)。不落库。"""
    now = uow.clock.now()
    kw = {"single_valued": single_valued} if single_valued is not None else {}
    hits, duplicates = structural_conflicts(candidates, effective, **kw)
    conflicts: list[Conflict] = []
    by_cand: dict[str, list[str]] = {}
    for h in hits:
        c = next(x for x in candidates if x.id == h.candidate_id)
        k = Conflict(
            id=new_conflict_id(),
            channel_id=c.channel_id,
            act_id=act_id,
            candidate_id=c.id,
            existing_fact_id=h.existing_fact_id,
            kind="structural",
            created_at=now,
        )
        conflicts.append(k)
        by_cand.setdefault(c.id, []).append(k.id)
        logger.info("structural conflict %s candidate=%s existing=%s", k.id, c.id, h.existing_fact_id)
    if semantic_enabled:
        judge = judge or NullSemanticConflictJudge()
        retrieval = retrieval or NullRetrieval()
        facts_by_id = {f.id: f for f in effective}
        for c in candidates:
            if c.id in by_cand or c.id in duplicates:
                continue
            try:
                ids = list(retrieval.similar_facts(c.world_id, c.statement, SEMANTIC_TOP_K, list(facts_by_id)))
                allowed = [i for i in dict.fromkeys(ids) if i in facts_by_id]
                if not allowed:
                    continue
                verdicts = judge.judge(c, [facts_by_id[i] for i in allowed])
            except Exception:  # noqa: BLE001 - 语义检测是可选的，失败不阻塞登记
                logger.exception("semantic conflict detection failed candidate=%s; skipped", c.id)
                continue
            seen: set[str] = set()
            for v in verdicts:
                if v.existing_fact_id not in allowed:
                    logger.warning(
                        "semantic verdict dropped: fact %s not in retrieval set (candidate=%s)",
                        v.existing_fact_id,
                        c.id,
                    )
                    continue
                if v.existing_fact_id in seen:
                    continue
                seen.add(v.existing_fact_id)
                k = Conflict(
                    id=new_conflict_id(),
                    channel_id=c.channel_id,
                    act_id=act_id,
                    candidate_id=c.id,
                    existing_fact_id=v.existing_fact_id,
                    kind="semantic",
                    note=v.reason or None,
                    created_at=now,
                )
                conflicts.append(k)
                by_cand.setdefault(c.id, []).append(k.id)
                logger.info("semantic conflict %s candidate=%s existing=%s", k.id, c.id, v.existing_fact_id)
    else:
        logger.debug("semantic conflict detection disabled act=%s", act_id)
    out = []
    for c in candidates:
        ks = by_cand.get(c.id)
        out.append(
            replace(
                c,
                status="conflicted" if ks else c.status,
                conflict_ids=tuple(c.conflict_ids) + tuple(ks or ()),
                duplicate_of_fact_id=duplicates.get(c.id, c.duplicate_of_fact_id),
            )
        )
    return out, conflicts
