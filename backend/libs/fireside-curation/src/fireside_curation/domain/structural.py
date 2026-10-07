"""结构冲突检测（零 LLM，D-018；08-curation.md §4.3）。纯函数。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from fireside_kernel.ids import CandidateId, FactId
from fireside_kernel.triple import Triple
from fireside_world.domain.model import Fact
from fireside_world.domain.predicates import single_value_slot

from fireside_curation.domain.conflict import SINGLE_VALUED


@dataclass(frozen=True, kw_only=True)
class StructuralHit:
    candidate_id: CandidateId
    existing_fact_id: FactId


class StructuredCandidate(Protocol):
    @property
    def id(self) -> CandidateId: ...
    @property
    def structured(self) -> Triple | None: ...


def triple_key(t: Triple) -> tuple[str, str, str, str]:
    return t.key()


def _slot(t: Triple) -> tuple[str, str, str]:
    return single_value_slot(t.subject, t.predicate, t.qualifier)


def structural_conflicts(
    candidates: Iterable[StructuredCandidate], effective: Sequence[Fact], single_valued: Iterable[str] = SINGLE_VALUED
) -> tuple[list[StructuralHit], dict[CandidateId, FactId]]:
    """返回 (冲突命中, {candidate_id: duplicate_of_fact_id})。

    ``candidates`` 只需有 ``id`` 与 ``structured``。完全相同的三元组 → 重复（不是冲突）；
    单值谓词上同一槽位（subject, predicate[, 维度]）而 object 不同 → 每条相抵的生效 fact 一条命中。
    """
    sv = frozenset(single_valued)
    index: dict[tuple[str, str, str], list[Fact]] = {}
    exact: dict[tuple[str, str, str, str], FactId] = {}
    for f in effective:
        if f.structured is None:
            continue
        exact.setdefault(triple_key(f.structured), f.id)
        if f.structured.predicate in sv:
            index.setdefault(_slot(f.structured), []).append(f)
    hits: list[StructuralHit] = []
    duplicates: dict[CandidateId, FactId] = {}
    for c in candidates:
        t = c.structured
        cid = c.id
        if t is None:
            continue
        k = triple_key(t)
        if k in exact:
            duplicates[cid] = exact[k]
            continue
        if t.predicate in sv:
            for f in index.get(_slot(t), []):
                if f.structured is not None and f.structured.object_key() != t.object_key():
                    hits.append(StructuralHit(candidate_id=cid, existing_fact_id=f.id))
    return hits, duplicates


def single_valued_contradictions(
    candidates: Iterable[StructuredCandidate], single_valued: Iterable[str] = SINGLE_VALUED
) -> list[tuple[CandidateId, CandidateId]]:
    """同一批候选之间在单值谓词上互相矛盾的对（物化前置，§4.6）。"""
    sv = frozenset(single_valued)
    seen: dict[tuple[str, str, str], list[tuple[CandidateId, str]]] = {}
    pairs: list[tuple[CandidateId, CandidateId]] = []
    for c in candidates:
        t = c.structured
        if t is None or t.predicate not in sv:
            continue
        cid = c.id
        key = _slot(t)
        for other_id, other_obj in seen.get(key, []):
            if other_obj != t.object_key():
                pairs.append((other_id, cid))
        seen.setdefault(key, []).append((cid, t.object_key()))
    return pairs
