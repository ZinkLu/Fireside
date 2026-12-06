"""Invitation revocation, reissuing links and occupied seats."""

API = "/api/v1"
SAMPLE = "spring-pavilion"


def open_with_open_seat(client):
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    seats = [
        {"entity_id": seat["entity_id"], "occupant": "me" if i == 0 else "open" if i == 1 else "ai"}
        for i, seat in enumerate(lobby["seats"])
    ]
    detail = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats}).json()
    seat = next(s for s in detail["seats"] if s["waiting_for_player"])
    return detail, seat


def invite(client, gid, seat_id):
    response = client.post(f"{API}/games/{gid}/seats/{seat_id}/invites", json={})
    assert response.status_code == 201, response.text
    return response.json()


def claim(client, url, name="Friend"):
    token = url.rsplit("/", 1)[-1]
    return client.post(f"{API}/invites/{token}/claim", json={"display_name": name})


def test_invite_can_be_listed_and_revoked(client):
    detail, seat = open_with_open_seat(client)
    gid = detail["id"]
    inv = invite(client, gid, seat["id"])
    listed = client.get(f"{API}/games/{gid}/invites")
    assert listed.status_code == 200, listed.text
    assert [i["id"] for i in listed.json()] == [inv["id"]]
    assert listed.json()[0]["claimed"] is False
    assert "url" not in listed.json()[0] and "token" not in listed.text
    assert client.delete(f"{API}/invites/{inv['id']}").status_code == 204
    assert client.get(f"{API}/games/{gid}/invites").json() == []
    assert claim(client, inv["url"]).status_code == 404, "A revoked invitation cannot claim a seat"


def test_reissuing_an_invite_voids_the_old_link(client):
    detail, seat = open_with_open_seat(client)
    gid = detail["id"]
    first = invite(client, gid, seat["id"])
    second = invite(client, gid, seat["id"])
    assert claim(client, first["url"], "Old link").status_code == 404
    claimed = claim(client, second["url"], "New link")
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["seat_id"] == seat["id"]


def test_claim_cannot_take_an_occupied_seat(client):
    detail, seat = open_with_open_seat(client)
    gid = detail["id"]
    first = invite(client, gid, seat["id"])
    guest1 = claim(client, first["url"], "First friend")
    assert guest1.status_code == 200, guest1.text
    headers1 = {"Authorization": "Bearer " + guest1.json()["token"]}
    third = invite(client, gid, seat["id"])
    refused = claim(client, third["url"], "Late friend")
    assert refused.status_code == 409 and refused.json()["code"] == "E_SEAT_IN_USE"
    me = client.get(f"{API}/me", headers=headers1)
    assert me.status_code == 200 and me.json()["seat_id"] == seat["id"]
    assert client.get(f"{API}/games/{gid}", headers=headers1).status_code == 200
    assert client.get(f"{API}/games/{gid}/invites", headers=headers1).status_code == 403
    assert client.delete(f"{API}/invites/{third['id']}", headers=headers1).status_code == 403


def test_claim_still_works_without_login(client):
    detail, seat = open_with_open_seat(client)
    inv = invite(client, detail["id"], seat["id"])
    assert claim(client, inv["url"]).status_code == 200


def test_guest_sees_empty_occupant_name_for_unnamed_owner_and_verbatim_custom_name(client):
    detail, seat = open_with_open_seat(client)
    inv = invite(client, detail["id"], seat["id"])
    guest = claim(client, inv["url"], "Robin").json()
    headers = {"Authorization": "Bearer " + guest["token"]}
    guest_view = client.get(f"{API}/games/{detail['id']}", headers=headers).json()
    owner_seat = next(s for s in guest_view["seats"] if s["id"] == detail["my_seat_id"])
    assert owner_seat["occupant_kind"] == "human" and owner_seat["occupant_name"] == ""

    for explicit in ("Owner", "Me", "Host Lin"):
        assert client.put(f"{API}/settings/preferences", json={"display_name": explicit}).status_code == 200
        custom_detail, custom_seat = open_with_open_seat(client)
        custom_inv = invite(client, custom_detail["id"], custom_seat["id"])
        custom_guest = claim(client, custom_inv["url"], "Robin").json()
        custom_view = client.get(
            f"{API}/games/{custom_detail['id']}",
            headers={"Authorization": "Bearer " + custom_guest["token"]},
        ).json()
        custom_owner_seat = next(s for s in custom_view["seats"] if s["id"] == custom_detail["my_seat_id"])
        assert custom_owner_seat["occupant_name"] == explicit
