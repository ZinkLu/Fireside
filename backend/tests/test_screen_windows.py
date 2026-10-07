"""Windowed manuscript and direct private conversations preserve server visibility."""

import pytest
from fireside_channel.domain.model import Author, Content, Event
from fireside_kernel.ids import new_event_id
from fireside_store import transaction_scope
from fireside_timeline.application import TimelineService

API = "/api/v1"


@pytest.fixture()
def manuscript(client):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seats = [s for s in client.get(f"{API}/channels/{sample['channel_id']}/seats").json() if s["role"] == "character"]

    async def populate():
        timeline = await client.container.load(TimelineService)
        repos = client.container.repos
        act_id = sample["act_id"]
        act_ids = []
        for index in range(7):
            async with transaction_scope():
                act_ids.append(act_id)
                for seq, audience in enumerate((tuple(s["id"] for s in seats), (seats[1]["id"],)), start=1):
                    await repos.events.add(
                        Event(
                            id=new_event_id(),
                            channel_id=sample["channel_id"],
                            sub_channel_id=None,
                            act_id=act_id,
                            seq=seq,
                            kind="speech",
                            author=Author.seat(seats[1]["id"]),
                            content=Content(text=f"{'secret' if seq == 2 else 'public'}-{index}"),
                            audience_seat_ids=audience,
                            created_at=repos.clock.now(),
                        )
                    )
                await timeline.commit_apply(act_id)
                if index < 6:
                    act_id = (await timeline.open_draft(sample["branch_id"])).id
        return act_ids

    return sample, seats, client.portal.call(populate)


def test_windows_cover_history_without_duplicate_or_hidden_events(client, manuscript):
    sample, seats, act_ids = manuscript
    endpoint = f"{API}/channels/{sample['channel_id']}/screen"
    query = {"limit_acts": 2, "as_seat": seats[0]["id"]}
    seen = []
    while True:
        response = client.get(endpoint, params=query)
        assert response.status_code == 200, response.text
        result = response.json()
        assert len(result["acts"]) <= 2
        assert result["window"]["total_acts"] == 7
        seen[:0] = [block["act"]["id"] for block in result["acts"]]
        assert all(
            event["content"]["text"].startswith("public") for block in result["acts"] for event in block["events"]
        )
        if not result["window"]["has_more"]:
            break
        query["before_depth"] = result["window"]["before_depth"]
    assert seen == act_ids


def test_focus_is_within_selected_branch_and_limits_are_bounded(client, manuscript):
    sample, _, act_ids = manuscript
    endpoint = f"{API}/channels/{sample['channel_id']}/screen"
    response = client.get(endpoint, params={"limit_acts": 3, "focus_act_id": act_ids[2]})
    assert response.status_code == 200, response.text
    assert len(response.json()["acts"]) == 3
    assert act_ids[2] in [block["act"]["id"] for block in response.json()["acts"]]
    other = client.post(f"{API}/samples/neon-afterlife/install").json()
    assert client.get(endpoint, params={"focus_act_id": other["act_id"], "limit_acts": 3}).status_code == 404
    invalid = client.get(endpoint, params={"limit_acts": 101})
    assert invalid.status_code == 400 and invalid.json()["code"] == "E_VALIDATION"


def test_private_list_includes_empty_member_conversations_only(client):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seats = [s for s in client.get(f"{API}/channels/{sample['channel_id']}/seats").json() if s["role"] == "character"]
    endpoint = f"{API}/acts/{sample['act_id']}/sub-channels"
    first = client.post(endpoint, json={"kind": "private", "member_seat_ids": [seats[0]["id"], seats[1]["id"]]})
    second = client.post(endpoint, json={"kind": "private", "member_seat_ids": [seats[1]["id"], seats[2]["id"]]})
    assert first.status_code == second.status_code == 201
    member = client.get(endpoint, params={"as_seat": seats[0]["id"]})
    assert member.status_code == 200, member.text
    assert [item["id"] for item in member.json()] == [first.json()["id"]]
    assert member.json()[0]["can_message"] is False  # AI-seat preview has no human author.
    assert len(client.get(endpoint).json()) == 2
