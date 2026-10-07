"""对照与衰减（09-insight.md §4.2 / §4.3，03-domain-model.md §8.2 / §11.11）。纯函数，输入是已取好的集合。

所有字段都是 id、计数、幕号或引文——没有任何评判字段（INV-8）。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from fireside_channel.domain.model import Event
from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, EventId, FactId
from fireside_world.domain.model import Fact

from fireside_insight.domain.predicates import STATUS
from fireside_insight.domain.state import EquivalenceClass, StateKey, diff_count, fact_key, triple_key


@dataclass(frozen=True, kw_only=True)
class DepthCount:
    depth: int
    count: int


@dataclass(frozen=True, kw_only=True)
class BranchHead:
    branch_id: BranchId
    name: str
    tip_act_id: ActId
    depth: int


@dataclass(frozen=True, kw_only=True)
class FactBrief:
    fact_id: FactId
    statement: str


@dataclass(frozen=True, kw_only=True)
class TerminalDiff:
    entity_id: EntityId | None
    a_facts: tuple[FactBrief, ...] = ()
    b_facts: tuple[FactBrief, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ExclusiveEvent:
    branch_id: BranchId
    act_id: ActId
    act_depth: int
    event_id: EventId
    fact_ids: tuple[FactId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Fate:
    entity_id: EntityId
    a_status: str | None = None
    b_status: str | None = None


@dataclass(frozen=True, kw_only=True)
class Comparison:
    channel_id: ChannelId
    fork_act_id: ActId | None
    fork_depth: int
    a: BranchHead
    b: BranchHead
    per_depth_diff: tuple[DepthCount, ...] = ()
    terminal_diffs: tuple[TerminalDiff, ...] = ()
    exclusive_events: tuple[ExclusiveEvent, ...] = ()
    fates: tuple[Fate, ...] = ()
    note: str | None = None


def decay_series(
    states_a: Mapping[int, frozenset[StateKey]], states_b: Mapping[int, frozenset[StateKey]], depths: Iterable[int]
) -> tuple[DepthCount, ...]:
    """``per_depth_diff``：逐深度 |SA Δ SB|。"""
    return tuple(DepthCount(depth=d, count=diff_count(states_a[d], states_b[d])) for d in depths)


def terminal_diffs(
    fa: Sequence[Fact], fb: Sequence[Fact], *, eq: EquivalenceClass, entity_of: Callable[[Fact], EntityId | None]
) -> tuple[TerminalDiff, ...]:
    ka = {fact_key(f, eq) for f in fa}
    kb = {fact_key(f, eq) for f in fb}
    only_a = sorted((f for f in fa if fact_key(f, eq) not in kb), key=lambda f: f.id)
    only_b = sorted((f for f in fb if fact_key(f, eq) not in ka), key=lambda f: f.id)
    groups: dict[EntityId | None, tuple[list[FactBrief], list[FactBrief]]] = {}
    for f in only_a:
        groups.setdefault(entity_of(f), ([], []))[0].append(FactBrief(fact_id=f.id, statement=f.statement))
    for f in only_b:
        groups.setdefault(entity_of(f), ([], []))[1].append(FactBrief(fact_id=f.id, statement=f.statement))
    return tuple(
        TerminalDiff(entity_id=e, a_facts=tuple(a), b_facts=tuple(b))
        for e, (a, b) in sorted(groups.items(), key=lambda kv: kv[0] or "~")
    )


def facts_born_from(e: Event, facts: Iterable[Fact]) -> tuple[FactId, ...]:
    return tuple(sorted(f.id for f in facts if f.born_act_id == e.act_id and e.id in f.provenance.source_event_ids))


def exclusive_events(
    *,
    branch_a: BranchId,
    branch_b: BranchId,
    events_a: Sequence[Event],
    events_b: Sequence[Event],
    depth_of: Mapping[ActId, int],
    facts_a: Sequence[Fact],
    facts_b: Sequence[Fact],
) -> tuple[ExclusiveEvent, ...]:
    """分岔后仅一侧出现的带三元组的事件；同一三元组两侧都发生则不算独占（语义 diff 而非文本 diff）。"""
    sa = [(e, t) for e in events_a if (t := e.content.structured) is not None]
    sb = [(e, t) for e in events_b if (t := e.content.structured) is not None]
    ka = {triple_key(t) for _, t in sa}
    kb = {triple_key(t) for _, t in sb}
    out: list[ExclusiveEvent] = []
    for branch, evs, other, facts in ((branch_a, sa, kb, facts_a), (branch_b, sb, ka, facts_b)):
        for e, t in evs:
            if triple_key(t) not in other:
                out.append(
                    ExclusiveEvent(
                        branch_id=branch,
                        act_id=e.act_id,
                        act_depth=depth_of.get(e.act_id, 0),
                        event_id=e.id,
                        fact_ids=facts_born_from(e, facts),
                    )
                )
    return tuple(out)


def status_map(state: Iterable[StateKey]) -> dict[str, str]:
    return {k[1]: k[3] for k in sorted(state) if k[2] == STATUS and k[0] in ("fact", "evt_state")}


def _label(object_key: str | None) -> str | None:
    if object_key is None:
        return None
    return object_key[4:] if object_key.startswith("lit:") else object_key


def fates(state_a: Iterable[StateKey], state_b: Iterable[StateKey], characters: Iterable[EntityId]) -> tuple[Fate, ...]:
    ma, mb = status_map(state_a), status_map(state_b)
    out = []
    for ent in sorted(set(characters)):
        a, b = ma.get(ent), mb.get(ent)
        if a != b:
            out.append(Fate(entity_id=ent, a_status=_label(a), b_status=_label(b)))
    return tuple(out)
