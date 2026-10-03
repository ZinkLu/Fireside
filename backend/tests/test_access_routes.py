"""邀请领取到席位入口，以及作者工作区列表的 HTTP 权限边界。"""

import pytest

API = "/api/v1"


@pytest.fixture()
def invited(client):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seats = client.get(f"{API}/channels/{sample['channel_id']}/seats").json()
    characters = [seat for seat in seats if seat["role"] == "character"]
    invite = client.post(f"{API}/channels/{sample['channel_id']}/invites", json={"seat_id": characters[0]["id"]})
    assert invite.status_code == 201, invite.text
    invite_token = invite.json()["url"].rsplit("/", 1)[-1]
    claim = client.post(f"{API}/invites/{invite_token}/claim", json={"display_name": "来访的朋友"})
    assert claim.status_code == 200, claim.text
    claimed = claim.json()
    assert claimed["session"]["bound_seat_id"] == characters[0]["id"]
    return sample, characters, {"Authorization": f"Bearer {claimed['token']}"}


def test_claimed_guest_me_points_to_bound_channel_and_seat(client, invited):
    sample, characters, headers = invited
    response = client.get(f"{API}/me", headers=headers)
    assert response.status_code == 200, response.text
    me = response.json()
    assert me["view"] == "seat"
    assert me["is_guest"] is True
    assert me["principal"]["kind"] == "guest"
    assert me["channel_id"] == sample["channel_id"]
    assert me["seat_id"] == characters[0]["id"]
    assert me["entity_id"] == characters[0]["entity_id"]
    # 客人不能通过 as_seat 参数改变 /me 的入口目的地。
    alternate = client.get(f"{API}/me", params={"as_seat": characters[1]["id"]}, headers=headers)
    assert alternate.status_code == 200
    assert alternate.json()["seat_id"] == characters[0]["id"]
    assert alternate.json()["channel_id"] == sample["channel_id"]
    # 列表限制不能阻断邀请指定的剧本入口。
    assert client.get(f"{API}/channels/{sample['channel_id']}", headers=headers).status_code == 200
    assert client.get(f"{API}/channels/{sample['channel_id']}/screen", headers=headers).status_code == 200


@pytest.mark.parametrize("path", ["/worlds", "/channels"])
def test_guest_cannot_enumerate_author_workspace(client, invited, path):
    sample, characters, headers = invited
    for params in ({}, {"world": sample["world_id"], "include_archived": True, "as_seat": characters[1]["id"]}):
        response = client.get(f"{API}{path}", params=params, headers=headers)
        assert response.status_code == 403, response.text
        assert response.json()["code"] == "E_VISIBILITY_DENIED"


@pytest.mark.parametrize("path", ["/worlds", "/channels"])
def test_owner_in_seat_view_cannot_enumerate_author_workspace(client, invited, path):
    _, characters, _ = invited
    response = client.get(f"{API}{path}", params={"as_seat": characters[1]["id"]})
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "E_VISIBILITY_DENIED"


def test_author_workspace_remains_available_after_invite(client, invited):
    sample, characters, _ = invited
    world = client.post(f"{API}/worlds", json={"name": "作者自己的另一个世界"}).json()
    worlds = client.get(f"{API}/worlds")
    assert worlds.status_code == 200
    assert {sample["world_id"], world["id"]} <= {row["id"] for row in worlds.json()}
    channels = client.get(f"{API}/channels", params={"world": sample["world_id"]})
    assert channels.status_code == 200
    assert sample["channel_id"] in {row["id"] for row in channels.json()}
    author = client.get(f"{API}/me").json()
    assert author["view"] == "author" and author["channel_id"] is None
    seat_view = client.get(f"{API}/me", params={"as_seat": characters[1]["id"]}).json()
    assert seat_view["view"] == "seat" and seat_view["channel_id"] == sample["channel_id"]
