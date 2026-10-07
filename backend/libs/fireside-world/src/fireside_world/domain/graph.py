"""图派生（03-world.md §4.4）：节点 = 实体；状态边 = 带三元组的 fact；事件边 = 带三元组的事件。零 LLM。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from fireside_kernel.ids import ActId, EntityId, EventId, FactId
from fireside_kernel.triple import Triple

from fireside_world.domain.model import Entity, Fact, FactTermination
from fireside_world.domain.predicates import single_value_slot


@dataclass(frozen=True, kw_only=True)
class GraphNode:
    id: EntityId
    kind: str
    name: str
    archived: bool = False
    avatar_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class StateEdge:
    fact_id: FactId
    subject: EntityId
    predicate: str
    object: EntityId | dict[str, str]
    qualifier: str | None
    start: int
    end: int | None
    layer: str
    knowledge_scope: str
    modality: Literal["asserted", "believed"] = "asserted"
    own: bool | None = None


@dataclass(frozen=True, kw_only=True)
class EventEdge:
    event_id: EventId
    subject: EntityId
    predicate: str
    object: EntityId | dict[str, str]
    at: int
    seq: int


@dataclass(frozen=True, kw_only=True)
class IntervalConflict:
    fact_a: FactId
    fact_b: FactId
    subject: EntityId
    predicate: str
    overlap: tuple[int, int | None]


@dataclass(frozen=True, kw_only=True)
class GraphView:
    nodes: list[GraphNode] = field(default_factory=list)
    state_edges: list[StateEdge] = field(default_factory=list)
    event_edges: list[EventEdge] = field(default_factory=list)
    conflicts: list[IntervalConflict] = field(default_factory=list)
    as_entity: EntityId | None = None


@dataclass(frozen=True, kw_only=True)
class StructuredEventRef:
    event_id: EventId
    act_id: ActId
    seq: int
    triple: Triple


def find_interval_conflicts(edges: Iterable[StateEdge], single_valued: frozenset[str]) -> list[IntervalConflict]:
    groups: dict[tuple[EntityId, str, str], list[StateEdge]] = defaultdict(list)
    for e in edges:
        if e.predicate in single_valued and e.modality == "asserted":
            groups[single_value_slot(e.subject, e.predicate, e.qualifier)].append(e)
    out: list[IntervalConflict] = []
    inf = 10**9
    for (subj, pred, _aspect), es in groups.items():
        es = sorted(es, key=lambda x: (x.start, x.fact_id))
        for i in range(len(es)):
            for j in range(i + 1, len(es)):
                a, b = es[i], es[j]
                if _obj_key(a.object) == _obj_key(b.object):
                    continue
                lo = max(a.start, b.start)
                hi_a = a.end if a.end is not None else inf
                hi_b = b.end if b.end is not None else inf
                hi = min(hi_a, hi_b)
                if lo < hi:
                    out.append(
                        IntervalConflict(
                            fact_a=a.fact_id,
                            fact_b=b.fact_id,
                            subject=subj,
                            predicate=pred,
                            overlap=(lo, None if hi >= inf else hi),
                        )
                    )
    return out


def _obj_key(o: str | dict[str, str]) -> str:
    return o if isinstance(o, str) else "lit:" + o.get("literal", "").strip().lower()


def _terminations_on_lineage(
    terminations: Iterable[FactTermination], lin: set[ActId], depth_of: Mapping[ActId, int]
) -> tuple[dict[FactId, FactTermination], set[FactId]]:
    """血统上每条 fact 最早的终止；``act_id is None`` 的终止全局生效。"""
    term_on_lin: dict[FactId, FactTermination] = {}
    globally_killed: set[FactId] = set()
    for t in terminations:
        if t.act_id is None:
            globally_killed.add(t.fact_id)
        elif t.act_id in lin:
            prev = term_on_lin.get(t.fact_id)
            if prev is None or depth_of.get(t.act_id, 0) < (depth_of.get(prev.act_id, 0) if prev.act_id else 0):
                term_on_lin[t.fact_id] = t
    return term_on_lin, globally_killed


def build_graph(
    *,
    entities: Sequence[Entity],
    facts: Sequence[Fact],
    terminations: Iterable[FactTermination],
    lineage: Sequence[ActId],
    depth_of: Mapping[ActId, int],
    structured_events: Sequence[StructuredEventRef],
    single_valued: frozenset[str],
    as_entity: EntityId | None = None,
) -> GraphView:
    lin = set(lineage)
    term_on_lin, globally_killed = _terminations_on_lineage(terminations, lin, depth_of)
    edges: list[StateEdge] = []
    referenced: set[EntityId] = set()
    for f in facts:
        if not f.structured or f.id in globally_killed:
            continue
        if as_entity is not None and not f.knowledge.knows(as_entity):
            continue
        born = f.born_act_id
        start = depth_of.get(born, 0) if born is not None and born in lin else 0
        t = term_on_lin.get(f.id)
        end = depth_of.get(t.act_id) if t and t.act_id else None
        believed = f.structured.predicate == "believes"
        edges.append(
            StateEdge(
                fact_id=f.id,
                subject=f.structured.subject,
                predicate=f.structured.predicate,
                object=f.structured.object,
                qualifier=f.structured.qualifier,
                start=start,
                end=end,
                layer=f.layer,
                knowledge_scope=f.knowledge.scope,
                modality="believed" if believed else "asserted",
                own=(f.structured.subject == as_entity) if (believed and as_entity) else None,
            )
        )
        referenced.add(f.structured.subject)
        if f.structured.object_entity:
            referenced.add(f.structured.object_entity)
    ev_edges = [
        EventEdge(
            event_id=r.event_id,
            subject=r.triple.subject,
            predicate=r.triple.predicate,
            object=r.triple.object,
            at=depth_of.get(r.act_id, 0),
            seq=r.seq,
        )
        for r in structured_events
    ]
    for e in ev_edges:
        referenced.add(e.subject)
        if isinstance(e.object, str):
            referenced.add(e.object)
    nodes = [
        GraphNode(id=e.id, kind=e.kind, name=e.name, archived=e.status == "archived", avatar_ref=e.avatar_ref)
        for e in entities
        if e.status == "active" or e.id in referenced
    ]
    conflicts = find_interval_conflicts([e for e in edges if e.modality == "asserted"], single_valued)
    return GraphView(nodes=nodes, state_edges=edges, event_edges=ev_edges, conflicts=conflicts, as_entity=as_entity)
