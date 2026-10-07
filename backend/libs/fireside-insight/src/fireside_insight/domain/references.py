"""提及、悬置与死设定（09-insight.md §4.4 / §4.5，03-domain-model.md §11.12）。纯函数，零 LLM。

提及 = 结构化三元组的主宾实体 ∪ 文本中名与别名的精确匹配（长度 ≥ 2，由 ``NameTable`` 保证）。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from fireside_channel.domain.model import Event
from fireside_kernel.ids import ActId, EntityId, FactId
from fireside_kernel.text import normalize_statement
from fireside_kernel.triple import Triple
from fireside_world.domain.model import Fact

SubjectKind = Literal["entity", "fact"]


class MentionMatcher(Protocol):
    def find(self, text: str) -> set[EntityId]: ...


class ActRef(Protocol):
    @property
    def id(self) -> ActId: ...

    @property
    def depth(self) -> int: ...


@dataclass(frozen=True, kw_only=True)
class Suspension:
    subject_kind: SubjectKind
    subject_id: str
    label: str
    introduced_act_id: ActId | None
    introduced_depth: int
    last_referenced_act_id: ActId | None
    last_referenced_depth: int
    suspended_for: int


def triple_entities(t: Triple | None) -> set[EntityId]:
    if t is None:
        return set()
    out = {t.subject}
    if t.object_entity:
        out.add(t.object_entity)
    return out


def event_mentions(e: Event, matcher: MentionMatcher) -> set[EntityId]:
    return triple_entities(e.content.structured) | matcher.find(e.content.text)


def fact_mentions(f: Fact, matcher: MentionMatcher) -> set[EntityId]:
    return triple_entities(f.structured) | matcher.find(f.statement)


def text_mentions(text: str, structured: Triple | None, matcher: MentionMatcher) -> set[EntityId]:
    return triple_entities(structured) | matcher.find(text or "")


def mentions_by_act(
    lineage: Sequence[ActRef],
    events_by_act: Mapping[ActId, Sequence[Event]],
    facts_by_act: Mapping[ActId, Sequence[Fact]],
    matcher: MentionMatcher,
) -> dict[ActId, set[EntityId]]:
    out: dict[ActId, set[EntityId]] = {}
    for a in lineage:
        m: set[EntityId] = set()
        for e in events_by_act.get(a.id, ()):
            m |= event_mentions(e, matcher)
        for f in facts_by_act.get(a.id, ()):
            m |= fact_mentions(f, matcher)
        out[a.id] = m
    return out


def suspensions(
    lineage: Sequence[ActRef],
    mentions: Mapping[ActId, set[EntityId]],
    labels: Mapping[EntityId, str],
    *,
    tip_depth: int,
    threshold: int,
) -> list[Suspension]:
    """``suspended_for = depth(tip) − last_ref_depth(E)``；≥ 阈值者按悬置幕数降序（平局按 id）。"""
    first: dict[EntityId, ActRef] = {}
    last: dict[EntityId, ActRef] = {}
    for a in sorted(lineage, key=lambda x: x.depth):
        for ent in mentions.get(a.id, ()):
            first.setdefault(ent, a)
            last[ent] = a
    out = []
    for ent, f in first.items():
        lr = last[ent]
        gap = tip_depth - lr.depth
        if gap >= threshold:
            out.append(
                Suspension(
                    subject_kind="entity",
                    subject_id=ent,
                    label=labels.get(ent, ent),
                    introduced_act_id=f.id,
                    introduced_depth=f.depth,
                    last_referenced_act_id=lr.id,
                    last_referenced_depth=lr.depth,
                    suspended_for=gap,
                )
            )
    out.sort(key=lambda s: (-s.suspended_for, s.subject_id))
    return out


def last_reference(lineage: Sequence[ActRef], mentions: Mapping[ActId, set[EntityId]]) -> dict[EntityId, ActRef]:
    last: dict[EntityId, ActRef] = {}
    for a in sorted(lineage, key=lambda x: x.depth):
        for ent in mentions.get(a.id, ()):
            last[ent] = a
    return last


def cooccur(t: Triple, events: Iterable[Event], matcher: MentionMatcher) -> bool:
    """主宾同现：某条事件同时提及主语与宾语（宾语为字面量时看规范化文本包含）。"""
    lit = normalize_statement(t.object_literal) if t.object_literal is not None else None
    for e in events:
        m = event_mentions(e, matcher)
        if t.subject not in m:
            continue
        if t.object_entity is not None:
            if t.object_entity in m:
                return True
        elif lit and lit in normalize_statement(e.content.text):
            return True
    return False


def dead_facts(
    lineage: Sequence[ActRef],
    candidates: Sequence[Fact],
    refs: Mapping[ActId, frozenset[FactId]],
    events_by_act: Mapping[ActId, Sequence[Event]],
    matcher: MentionMatcher,
    *,
    tip_depth: int,
    threshold: int,
) -> list[Suspension]:
    """``dead(f) = ∀ X ∈ lineage, depth(X) > birth : ¬referenced(f, X)``，且悬置幕数 ≥ 阈值。"""
    depth = {a.id: a.depth for a in lineage}
    out = []
    for f in candidates:
        birth = depth.get(f.born_act_id, 1) if f.born_act_id else 1
        referenced = False
        for a in lineage:
            if a.depth <= birth:
                continue
            if f.id in refs.get(a.id, frozenset()):
                referenced = True
                break
            if f.structured is not None and cooccur(f.structured, events_by_act.get(a.id, ()), matcher):
                referenced = True
                break
        gap = tip_depth - birth
        if not referenced and gap >= threshold:
            out.append(
                Suspension(
                    subject_kind="fact",
                    subject_id=f.id,
                    label=f.statement,
                    introduced_act_id=f.born_act_id,
                    introduced_depth=birth,
                    last_referenced_act_id=f.born_act_id,
                    last_referenced_depth=birth,
                    suspended_for=gap,
                )
            )
    out.sort(key=lambda s: (-s.suspended_for, s.subject_id))
    return out
