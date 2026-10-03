"""事件图 HTTP：草稿与分支血统，受众权限先于派生及统计。"""

import pytest
from fireside_channel.domain.model import Author, Content, Event
from fireside_kernel.ids import new_event_id
from fireside_kernel.triple import Triple
from fireside_store import transaction_scope
from fireside_timeline.application import TimelineService

API = "/api/v1"


@pytest.fixture()
def graph_sample(client):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seats = [
        seat
        for seat in client.get(f"{API}/channels/{sample['channel_id']}/seats").json()
        if seat["role"] == "character"
    ]

    async def append():
        repos = client.container.repos
        async with transaction_scope():
            public = Event(
                id=new_event_id(),
                channel_id=sample["channel_id"],
                sub_channel_id=None,
                act_id=sample["act_id"],
                seq=1,
                kind="speech",
                author=Author.seat(seats[0]["id"]),
                content=Content(text="所有人都听见的话"),
                audience_seat_ids=tuple(seat["id"] for seat in seats),
                created_at=repos.clock.now(),
            )
            private = Event(
                id=new_event_id(),
                channel_id=sample["channel_id"],
                sub_channel_id=None,
                act_id=sample["act_id"],
                seq=2,
                kind="inner_monologue",
                author=Author.seat(seats[1]["id"]),
                content=Content(
                    text="不向旁人透露的关系",
                    structured=Triple(subject=seats[1]["entity_id"], predicate="knows", object=seats[2]["entity_id"]),
                ),
                audience_seat_ids=(seats[1]["id"],),
                created_at=repos.clock.now(),
            )
            await repos.events.add(public)
            await repos.events.add(private)
        return public.id, private.id

    public_id, private_id = client.portal.call(append)
    return sample, seats, public_id, private_id


def _get(client, sample, **params):
    response = client.get(f"{API}/channels/{sample['channel_id']}/event-graph", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_graph_includes_prose_draft_and_explicit_relations(client, graph_sample):
    sample, seats, public_id, private_id = graph_sample
    result = _get(client, sample)
    assert result["schema_version"] == 1 and result["branch_id"] == sample["branch_id"]
    assert {node["event_id"] for node in result["nodes"] if node["kind"] == "event"} == {public_id, private_id}
    assert all(node["depth"] == 1 for node in result["nodes"] if node["kind"] == "event")
    assert any(edge["kind"] == "relation" and edge["event_id"] == private_id for edge in result["edges"])
    assert result["meta"]["total_nodes"] == 5 and not result["meta"]["truncated"]


def test_seat_filter_precedes_nodes_edges_counts_and_focus(client, graph_sample):
    sample, seats, public_id, private_id = graph_sample
    result = _get(client, sample, as_seat=seats[0]["id"])
    assert {node["id"] for node in result["nodes"]} == {public_id, seats[0]["entity_id"]}
    assert result["meta"]["total_nodes"] == 2 and result["meta"]["total_edges"] == 1
    assert not any(edge["kind"] == "relation" for edge in result["edges"])
    hidden = _get(client, sample, as_seat=seats[0]["id"], focus=private_id, hops=3)
    unknown = _get(client, sample, as_seat=seats[0]["id"], focus="evt_not_real", hops=3)
    assert hidden["nodes"] == unknown["nodes"] == []
    assert hidden["edges"] == unknown["edges"] == []
    assert hidden["meta"]["total_nodes"] == unknown["meta"]["total_nodes"] == 2


def test_guest_cannot_widen_seat_or_channel_scope(client, graph_sample):
    sample, seats, public_id, _ = graph_sample
    invite = client.post(f"{API}/channels/{sample['channel_id']}/invites", json={"seat_id": seats[0]["id"]}).json()
    claimed = client.post(
        f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": "访客"}
    ).json()
    headers = {"Authorization": f"Bearer {claimed['token']}"}
    result = client.get(
        f"{API}/channels/{sample['channel_id']}/event-graph", params={"as_seat": seats[1]["id"]}, headers=headers
    )
    assert result.status_code == 200, result.text
    assert {node["id"] for node in result.json()["nodes"]} == {public_id, seats[0]["entity_id"]}
    other = client.post(f"{API}/samples/neon-afterlife/install").json()
    denied = client.get(f"{API}/channels/{other['channel_id']}/event-graph", headers=headers)
    assert denied.status_code == 403
    foreign = client.get(f"{API}/channels/{sample['channel_id']}/event-graph", params={"branch": other["branch_id"]})
    assert foreign.status_code == 404


def test_branch_lineage_excludes_sibling_and_respects_depth(client, graph_sample):
    sample, seats, public_id, private_id = graph_sample

    async def fork():
        repos = client.container.repos
        timelines = await client.container.load(TimelineService)
        async with transaction_scope():
            await timelines.commit_apply(sample["act_id"])
            branch = await timelines.branch_from(sample["act_id"], name="另一条线")
            main_draft = await timelines.open_draft(sample["branch_id"])
            alternate = await timelines.open_draft(branch.id)
            event_ids = []
            for act in (main_draft, alternate):
                item = Event(
                    id=new_event_id(),
                    channel_id=sample["channel_id"],
                    sub_channel_id=None,
                    act_id=act.id,
                    seq=1,
                    kind="action",
                    author=Author.seat(seats[0]["id"]),
                    content=Content(text=act.id),
                    audience_seat_ids=(seats[0]["id"],),
                    created_at=repos.clock.now(),
                )
                await repos.events.add(item)
                event_ids.append(item.id)
        return branch.id, event_ids

    branch_id, (main_id, alternate_id) = client.portal.call(fork)
    main = _get(client, sample, branch=sample["branch_id"])
    alternate = _get(client, sample, branch=branch_id)
    main_ids = {node["event_id"] for node in main["nodes"] if node["kind"] == "event"}
    alternate_ids = {node["event_id"] for node in alternate["nodes"] if node["kind"] == "event"}
    assert main_ids == {public_id, private_id, main_id}
    assert alternate_ids == {public_id, private_id, alternate_id}
    later = _get(client, sample, branch=branch_id, from_depth=2, to_depth=2)
    assert {node["event_id"] for node in later["nodes"] if node["kind"] == "event"} == {alternate_id}


@pytest.mark.parametrize(
    "params", [{"hops": 4}, {"limit": 301}, {"direction": "sideways"}, {"edge_kinds": "causes"}, {"from_depth": -1}]
)
def test_exploration_parameters_are_validated(client, graph_sample, params):
    sample, *_ = graph_sample
    result = client.get(f"{API}/channels/{sample['channel_id']}/event-graph", params=params)
    assert result.status_code == 400
    assert result.json()["code"] == "E_VALIDATION"


def test_reverse_depth_range_is_rejected(client, graph_sample):
    sample, *_ = graph_sample
    result = client.get(f"{API}/channels/{sample['channel_id']}/event-graph", params={"from_depth": 3, "to_depth": 1})
    assert result.status_code == 400
    assert result.json()["code"] == "E_VALIDATION"


def test_http_focus_filters_and_limit_match_schema(client, graph_sample):
    sample, seats, public_id, private_id = graph_sample
    focused = _get(client, sample, focus=public_id, direction="outgoing", hops=1, edge_kinds="chronological")
    assert {node["id"] for node in focused["nodes"]} == {public_id, private_id}
    assert len(focused["edges"]) == 1 and focused["edges"][0]["kind"] == "chronological"
    assert focused["meta"]["focus"] == public_id and focused["meta"]["hops"] == 1
    capped = _get(client, sample, limit=2)
    assert capped["meta"]["returned_nodes"] == 2 and capped["meta"]["truncated"]
    returned = {node["id"] for node in capped["nodes"]}
    assert all(edge["source"] in returned and edge["target"] in returned for edge in capped["edges"])


def test_query_author_and_kind_filters_apply_before_meta_and_traversal(client, graph_sample):
    sample, seats, public_id, private_id = graph_sample
    matching = _get(
        client, sample, q="所有人", kind="speech", author=seats[0]["id"], focus=seats[0]["entity_id"], limit=2
    )
    assert {node["id"] for node in matching["nodes"]} == {public_id, seats[0]["entity_id"]}
    assert matching["meta"]["total_nodes"] == 2 and not matching["meta"]["truncated"]
    author_name = seats[1]["entity"]["name"]
    by_name = _get(client, sample, q=author_name, author=seats[1]["id"])
    assert {node["id"] for node in by_name["nodes"] if node["kind"] == "event"} == {private_id}
    hidden = _get(client, sample, q="不向旁人", as_seat=seats[0]["id"])
    assert hidden["nodes"] == [] and hidden["meta"]["total_nodes"] == 0
    mismatch = _get(client, sample, q="所有人", kind="action")
    assert mismatch["nodes"] == []
