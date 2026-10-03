"""事件图的关系语义、确定性、有界遍历与时间过滤。"""

from dataclasses import replace
from datetime import UTC, datetime

from fireside_channel.domain.event_graph import (
    EventGraphEntity,
    EventGraphOptions,
    EventGraphSearchContext,
    build_event_graph,
)
from fireside_channel.domain.model import Author, Content, Event
from fireside_kernel.triple import Triple


ENTITIES = (
    EventGraphEntity(id="ent_a", name="甲", kind="character"),
    EventGraphEntity(id="ent_b", name="乙", kind="character"),
    EventGraphEntity(id="ent_unused", name="未被提及", kind="place"),
)


def event(number, *, act="act_1", actor="seat_a", triple=None):
    return Event(
        id=f"evt_{number:04}",
        channel_id="ch_1",
        sub_channel_id=None,
        act_id=act,
        seq=number,
        kind="action",
        author=Author.seat(actor),
        content=Content(text=f"事件 {number}", structured=triple),
        audience_seat_ids=("seat_a", "seat_b"),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def graph(events, **options):
    return build_event_graph(
        branch_id="branch_1",
        events=events,
        depth_of={"act_1": 1, "act_2": 2},
        entities=ENTITIES,
        entity_of_seat={"seat_a": "ent_a", "seat_b": "ent_b"},
        options=EventGraphOptions(**options),
    )


def test_prose_events_are_nodes_and_chronology_is_not_causality():
    view = graph([event(2), event(1)])
    assert [node.id for node in view.nodes if node.kind == "event"] == ["evt_0001", "evt_0002"]
    assert {node.id for node in view.nodes if node.kind == "entity"} == {"ent_a"}
    assert [(edge.source, edge.target) for edge in view.edges if edge.kind == "chronological"] == [
        ("evt_0001", "evt_0002")
    ]
    assert len([edge for edge in view.edges if edge.kind == "participation"]) == 2
    assert not any(edge.kind == "relation" for edge in view.edges)
    assert view.meta.total_nodes == 3 and view.schema_version == 1


def test_only_explicit_entity_triples_create_relation_edges():
    view = graph(
        [
            event(1, triple=Triple(subject="ent_a", predicate="knows", object="ent_b")),
            event(2, triple=Triple(subject="ent_a", predicate="believes", object={"literal": "明日下雨"})),
        ]
    )
    relations = [edge for edge in view.edges if edge.kind == "relation"]
    assert len(relations) == 1
    assert (relations[0].source, relations[0].target, relations[0].predicate, relations[0].event_id) == (
        "ent_a",
        "ent_b",
        "knows",
        "evt_0001",
    )
    assert not any(node.id == "ent_unused" for node in view.nodes)
    assert {edge.target for edge in view.edges if edge.source == "ent_b"} == {"evt_0001"}


def test_focused_bfs_respects_hops_and_direction():
    events = [event(number, actor="system") for number in range(1, 6)]
    outgoing = graph(events, focus="evt_0003", hops=1, direction="outgoing")
    assert {node.id for node in outgoing.nodes} == {"evt_0003", "evt_0004"}
    incoming = graph(events, focus="evt_0003", hops=2, direction="incoming")
    assert {node.id for node in incoming.nodes} == {"evt_0001", "evt_0002", "evt_0003"}
    isolated = graph(events, focus="evt_0003", hops=0)
    assert [node.id for node in isolated.nodes] == ["evt_0003"]
    assert not isolated.edges and not outgoing.meta.truncated


def test_entity_hub_bfs_is_bounded_and_deterministic():
    events = [event(number) for number in range(1, 1001)]
    first = graph(events, focus="ent_a", hops=3, limit=8)
    second = graph(list(reversed(events)), focus="ent_a", hops=3, limit=8)
    assert first == second
    assert len(first.nodes) == 8 and first.meta.truncated
    assert first.meta.total_nodes == 1001
    assert {node.id for node in first.nodes} == {"ent_a", *(f"evt_{number:04}" for number in range(1, 8))}
    node_ids = {node.id for node in first.nodes}
    assert all(edge.source in node_ids and edge.target in node_ids for edge in first.edges)


def test_default_window_keeps_recent_events_and_participants():
    view = graph([event(number) for number in range(1, 10)], limit=4)
    assert {node.id for node in view.nodes} == {"ent_a", "evt_0007", "evt_0008", "evt_0009"}
    assert view.meta.returned_nodes == 4 and view.meta.truncated


def test_depth_and_edge_filters_apply_before_traversal_and_totals():
    events = [event(1), event(2, act="act_2", actor="seat_b"), event(3, act="sibling", actor="seat_a")]
    view = graph(events, from_depth=2, to_depth=2, edge_kinds=("chronological",))
    assert [node.id for node in view.nodes] == ["evt_0002"]
    assert view.meta.total_nodes == 1 and view.meta.total_edges == 0
    assert graph(events, focus="evt_0001", from_depth=2).nodes == ()
    assert graph(events, focus="unknown").nodes == ()
    assert graph(events, from_depth=3).nodes == ()


def test_relation_edges_are_also_capped_without_dangling_endpoints():
    events = [event(number, triple=Triple(subject="ent_a", predicate="knows", object="ent_b")) for number in range(100)]
    view = graph(events, focus="ent_a", hops=1, edge_kinds=("relation",), limit=2)
    assert {node.id for node in view.nodes} == {"ent_a", "ent_b"}
    assert len(view.edges) == 12 and view.meta.truncated
    assert view.meta.total_edges == 100


def test_missing_entity_reference_does_not_create_phantom_node_or_edge():
    original = event(1, triple=Triple(subject="ent_missing", predicate="knows", object="ent_b"))
    view = graph([replace(original, author=Author.system())])
    assert {node.id for node in view.nodes} == {original.id, "ent_b"}
    assert not any(edge.kind == "relation" for edge in view.edges)


def test_maximum_node_budget_is_enforced_even_for_internal_callers():
    view = graph([event(number) for number in range(1000)], focus="ent_a", hops=3, limit=1000)
    assert len(view.nodes) == 300 and view.meta.truncated
    assert len(view.edges) <= 1800


def test_search_and_author_filters_run_before_entity_hub_cap():
    events = [event(number) for number in range(100)]
    events[-1] = replace(events[-1], content=Content(text="需要找到的关键事件"))
    view = graph(events, focus="ent_a", hops=1, limit=4, q="关键事件", kind="action", author="seat_a")
    assert {node.id for node in view.nodes} == {"ent_a", events[-1].id}
    assert view.meta.total_nodes == 2 and not view.meta.truncated
    assert graph(events, q="关键事件", author="seat_b").nodes == ()


def test_search_matches_author_act_title_time_and_place():
    context = EventGraphSearchContext(act_text={"act_1": ("标题", "黄昏", "旧码头")}, author_names={"seat_a": "ALICE"})
    for query in (" 标题 ", "黄昏", "旧码头", "alice"):
        view = build_event_graph(
            branch_id="branch_1",
            events=[event(1)],
            entities=ENTITIES,
            depth_of={"act_1": 1},
            entity_of_seat={"seat_a": "ent_a"},
            search_context=context,
            options=EventGraphOptions(q=query),
        )
        assert view.meta.total_nodes == 2


def test_dense_older_relations_cannot_disconnect_late_focused_event():
    events = [event(number, triple=Triple(subject="ent_a", predicate="knows", object="ent_b")) for number in range(100)]
    view = graph(events, focus=events[-1].id, hops=1, limit=4)
    assert view.meta.truncated
    assert len(view.edges) <= 24
    participants = {edge.source for edge in view.edges if edge.kind == "participation" and edge.target == events[-1].id}
    assert participants == {"ent_a", "ent_b"}
    assert any(edge.source == events[-2].id and edge.target == events[-1].id for edge in view.edges)
