"""状态键（09-insight.md §4.1，03-domain-model.md §11.11）：对照与衰减的比较单位。纯函数。"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Iterable, Mapping, Sequence

from fireside_channel.domain.model import Event
from fireside_kernel.text import normalize_statement
from fireside_kernel.triple import Triple
from fireside_world.domain.model import Fact
from fireside_world.domain.predicates import single_value_slot

from fireside_insight.domain.predicates import SINGLE_VALUED

StateKey = tuple[str, str, str, str, str]
EquivalenceClass = Callable[[Fact], str]


def statement_class(statement: str) -> str:
    """缺省等价类：``sha1(normalize_statement(s))``。"""
    return hashlib.sha1(normalize_statement(statement).encode("utf-8")).hexdigest()  # noqa: S324 - 非安全用途


def default_equivalence(f: Fact) -> str:
    return statement_class(f.statement)


def fact_key(f: Fact, eq: EquivalenceClass = default_equivalence) -> StateKey:
    t = f.structured
    if t is not None:
        return ("fact", t.subject, t.predicate, t.object_key(), t.qualifier or "")
    return ("stmt", eq(f), "", "", "")


def triple_key(t: Triple) -> tuple[str, str, str]:
    return (t.subject, t.predicate, t.object_key())


def state_of(
    effective: Iterable[Fact], events_upto: Sequence[Event], eq: EquivalenceClass = default_equivalence
) -> frozenset[StateKey]:
    """生效 fact 的键 ∪ 事件边推导的单值状态（fact 优先，事件边补位）。``events_upto`` 已按 (血统, seq) 排序。"""
    keys = {fact_key(f, eq) for f in effective}
    covered = {single_value_slot(k[1], k[2], k[4]) for k in keys if k[0] == "fact" and k[2] in SINGLE_VALUED}
    last: dict[tuple[str, str, str], str] = {}
    for e in events_upto:
        t = e.content.structured
        if t is None or t.predicate not in SINGLE_VALUED:
            continue
        slot = single_value_slot(t.subject, t.predicate, t.qualifier)
        if slot not in covered:
            last[slot] = t.object_key()
    keys |= {("evt_state", s, p, o, a) for (s, p, a), o in last.items()}
    return frozenset(keys)


def diff_count(a: frozenset[StateKey], b: frozenset[StateKey]) -> int:
    return len(a ^ b)


def jaccard(a: frozenset[StateKey], b: frozenset[StateKey]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def merge_equivalence(
    statements: Sequence[str], vectors: Mapping[str, Sequence[float]], threshold: float
) -> dict[str, str]:
    """并查集：余弦 ≥ 阈值的语句并为一类，代表元取最小哈希。``vectors`` 以语句为键，缺失的语句只用哈希。"""
    hashes = {s: statement_class(s) for s in statements}
    parent = {h: h for h in hashes.values()}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    have = [s for s in dict.fromkeys(statements) if s in vectors]
    for i, s in enumerate(have):
        for t in have[i + 1 :]:
            if _cos(vectors[s], vectors[t]) >= threshold:
                ra, rb = find(hashes[s]), find(hashes[t])
                if ra != rb:
                    lo, hi = sorted((ra, rb))
                    parent[hi] = lo
    return {s: find(h) for s, h in hashes.items()}
