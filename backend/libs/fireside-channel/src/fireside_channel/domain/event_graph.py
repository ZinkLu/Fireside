"""事件图 v1：可见事件、参与实体与明确三元组；顺序边不代表因果关系。"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from fireside_kernel.ids import ActId, BranchId, EntityId, EventId, SeatId

from fireside_channel.domain.model import Event, EventKind

logger = logging.getLogger(__name__)

EventGraphEdgeKind = Literal["chronological", "participation", "relation"]
EventGraphDirection = Literal["both", "incoming", "outgoing"]
EDGE_KINDS: tuple[EventGraphEdgeKind, ...] = ("chronological", "participation", "relation")


@dataclass(frozen=True, kw_only=True)
class EventGraphEntity:
    id: EntityId
    name: str
    kind: str
    avatar_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class EventGraphNode:
    id: str
    kind: Literal["event", "entity"]
    label: str
    event_id: EventId | None = None
    act_id: ActId | None = None
    depth: int | None = None
    seq: int | None = None
    event_kind: EventKind | None = None
    text: str | None = None
    entity_kind: str | None = None
    avatar_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class EventGraphEdge:
    id: str
    source: str
    target: str
    kind: EventGraphEdgeKind
    label: str
    event_id: EventId | None = None
    predicate: str | None = None


@dataclass(frozen=True, kw_only=True)
class EventGraphMeta:
    total_nodes: int
    total_edges: int
    returned_nodes: int
    returned_edges: int
    truncated: bool
    focus: str | None
    hops: int


@dataclass(frozen=True, kw_only=True)
class EventGraphView:
    schema_version: Literal[1] = 1
    branch_id: BranchId
    nodes: tuple[EventGraphNode, ...]
    edges: tuple[EventGraphEdge, ...]
    meta: EventGraphMeta


@dataclass(frozen=True, kw_only=True)
class EventGraphOptions:
    focus: str | None = None
    hops: int = 1
    direction: EventGraphDirection = "both"
    edge_kinds: tuple[EventGraphEdgeKind, ...] = EDGE_KINDS
    from_depth: int | None = None
    to_depth: int | None = None
    limit: int = 160
    q: str | None = None
    kind: EventKind | None = None
    author: str | None = None


@dataclass(frozen=True, kw_only=True)
class EventGraphSearchContext:
    act_text: Mapping[ActId, tuple[str, ...]]
    author_names: Mapping[str, str]


def _matches(event: Event, options: EventGraphOptions, context: EventGraphSearchContext | None) -> bool:
    author = event.author.seat_id if event.author.kind == "seat" else f"role:{event.author.kind}"
    if options.kind is not None and event.kind != options.kind:
        return False
    if options.author is not None and author != options.author:
        return False
    query = (options.q or "").strip().lower()
    if not query:
        return True
    values = [event.content.text]
    if context is not None:
        values.extend(context.act_text.get(event.act_id, ()))
        values.append(context.author_names.get(author or "", ""))
    return any(query in value.lower() for value in values)


def _event_edges(event: Event, actor: str | None, entity_ids: set[EntityId]) -> list[EventGraphEdge]:
    triple = event.content.structured
    participants = {actor} if actor in entity_ids else set()
    if triple:
        participants.update(p for p in (triple.subject, triple.object_entity) if p in entity_ids)
    edges = [
        EventGraphEdge(
            id=f"{event.id}:participant:{entity_id}",
            source=entity_id,
            target=event.id,
            kind="participation",
            label="发起" if entity_id == actor else "涉及",
            event_id=event.id,
        )
        for entity_id in sorted(p for p in participants if p is not None)
    ]
    if triple and triple.subject in entity_ids and triple.object_entity in entity_ids:
        edges.append(
            EventGraphEdge(
                id=f"{event.id}:relation",
                source=triple.subject,
                target=triple.object_entity or "",
                kind="relation",
                label=triple.predicate,
                event_id=event.id,
                predicate=triple.predicate,
            )
        )
    return edges


def _adjacency(
    edges: Sequence[EventGraphEdge], direction: EventGraphDirection, order: Mapping[str, int]
) -> dict[str, tuple[str, ...]]:
    neighbours: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if direction in ("both", "outgoing"):
            neighbours[edge.source].add(edge.target)
        if direction in ("both", "incoming"):
            neighbours[edge.target].add(edge.source)
    return {node: tuple(sorted(adjacent, key=lambda node_id: order[node_id])) for node, adjacent in neighbours.items()}


def _explore(focus: str, adjacency: Mapping[str, Sequence[str]], *, hops: int, limit: int) -> tuple[set[str], bool]:
    """稳定的广度优先遍历；最多访问 limit + 1 个节点来判断是否截断。"""
    selected = {focus}
    pending = deque([(focus, 0)])
    while pending:
        node, distance = pending.popleft()
        if distance >= hops:
            continue
        for neighbour in adjacency.get(node, ()):
            if neighbour in selected:
                continue
            if len(selected) >= limit:
                return selected, True
            selected.add(neighbour)
            pending.append((neighbour, distance + 1))
    return selected, False


def _recent_nodes(nodes: Sequence[EventGraphNode], edges: Sequence[EventGraphEdge], limit: int) -> set[str]:
    participants: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.kind == "participation":
            participants[edge.target].append(edge.source)
    priority: list[str] = []
    for node in reversed(nodes):
        if node.kind == "event":
            priority.append(node.id)
            priority.extend(participants.get(node.id, ()))
    # 关系筛选可能留下没有参与边的实体。
    priority.extend(node.id for node in nodes)
    return set(list(dict.fromkeys(priority))[:limit])


def _edge_adjacency(
    edges: Sequence[EventGraphEdge], direction: EventGraphDirection
) -> dict[str, list[tuple[str, EventGraphEdge]]]:
    adjacency: dict[str, list[tuple[str, EventGraphEdge]]] = defaultdict(list)
    for edge in edges:
        if direction in ("both", "outgoing"):
            adjacency[edge.source].append((edge.target, edge))
        if direction in ("both", "incoming"):
            adjacency[edge.target].append((edge.source, edge))
    return adjacency


def _bounded_edges(
    edges: Sequence[EventGraphEdge], selected: set[str], options: EventGraphOptions, limit: int
) -> tuple[EventGraphEdge, ...]:
    # 先保留遍历骨架，避免早期重复关系占满预算后把焦点事件与参与实体断开。
    priority = sorted(edges, key=lambda edge: edge.event_id not in selected and edge.kind != "chronological")
    adjacency = _edge_adjacency(priority, options.direction)
    starts = ([options.focus] if options.focus in selected else []) + sorted(selected)
    visited: set[str] = set()
    chosen: dict[str, EventGraphEdge] = {}
    for start in starts:
        if start is None or start in visited:
            continue
        pending = deque([start])
        visited.add(start)
        while pending:
            for target, edge in adjacency.get(pending.popleft(), ()):
                if target in visited:
                    continue
                visited.add(target)
                chosen[edge.id] = edge
                pending.append(target)
    for edge in priority:
        if len(chosen) >= limit:
            break
        chosen[edge.id] = edge
    # 保留原有确定性边顺序；优先级只影响哪些边被截断。
    return tuple(edge for edge in edges if edge.id in chosen)


def build_event_graph(
    *,
    branch_id: BranchId,
    events: Sequence[Event],
    depth_of: Mapping[ActId, int],
    entities: Sequence[EventGraphEntity],
    entity_of_seat: Mapping[SeatId, EntityId],
    options: EventGraphOptions = EventGraphOptions(),
    search_context: EventGraphSearchContext | None = None,
) -> EventGraphView:
    """调用者先完成血统和受众过滤；元数据与遍历均只使用可见事件。"""
    visible = sorted(
        (
            event
            for event in events
            if event.act_id in depth_of
            and _matches(event, options, search_context)
            and (options.from_depth is None or depth_of[event.act_id] >= options.from_depth)
            and (options.to_depth is None or depth_of[event.act_id] <= options.to_depth)
        ),
        key=lambda event: (depth_of[event.act_id], event.seq, event.id),
    )
    entity_ids = {entity.id for entity in entities}
    nodes: list[EventGraphNode] = []
    edges: list[EventGraphEdge] = []
    for index, event in enumerate(visible):
        nodes.append(
            EventGraphNode(
                id=event.id,
                kind="event",
                label=" ".join(event.content.text.split())[:64] or event.kind,
                event_id=event.id,
                act_id=event.act_id,
                depth=depth_of[event.act_id],
                seq=event.seq,
                event_kind=event.kind,
                text=event.content.text,
            )
        )
        if index:
            previous = visible[index - 1]
            edges.append(
                EventGraphEdge(
                    id=f"{previous.id}:next:{event.id}",
                    source=previous.id,
                    target=event.id,
                    kind="chronological",
                    label="先后",
                )
            )
        actor = entity_of_seat.get(event.author.seat_id) if event.author.seat_id is not None else None
        edges.extend(_event_edges(event, actor, entity_ids))
    edges = [edge for edge in edges if edge.kind in options.edge_kinds]
    referenced = {id for edge in edges for id in (edge.source, edge.target)}
    nodes.extend(
        EventGraphNode(
            id=entity.id, kind="entity", label=entity.name, entity_kind=entity.kind, avatar_ref=entity.avatar_ref
        )
        for entity in sorted(entities, key=lambda entity: (entity.name, entity.id))
        if entity.id in referenced
    )
    order = {node.id: index for index, node in enumerate(nodes)}
    limit = max(1, min(options.limit, 300))
    hops = max(0, min(options.hops, 3))
    if options.focus is not None:
        selected, truncated = (
            _explore(options.focus, _adjacency(edges, options.direction, order), hops=hops, limit=limit)
            if options.focus in order
            else (set(), False)
        )
    else:
        selected = _recent_nodes(nodes, edges, limit)
        truncated = len(nodes) > limit
    selected_nodes = tuple(node for node in nodes if node.id in selected)
    selected_edges = [edge for edge in edges if edge.source in selected and edge.target in selected]
    edge_limit = limit * 6
    truncated = truncated or len(selected_edges) > edge_limit
    bounded_edges = _bounded_edges(selected_edges, selected, options, edge_limit)
    logger.debug("event graph branch=%s nodes=%d edges=%d", branch_id, len(selected_nodes), len(bounded_edges))
    return EventGraphView(
        branch_id=branch_id,
        nodes=selected_nodes,
        edges=bounded_edges,
        meta=EventGraphMeta(
            total_nodes=len(nodes),
            total_edges=len(edges),
            returned_nodes=len(selected_nodes),
            returned_edges=len(bounded_edges),
            truncated=truncated,
            focus=options.focus,
            hops=hops,
        ),
    )
