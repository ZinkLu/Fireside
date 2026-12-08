"""Invitation preview, revocation, reissuing links, rate limits and security boundaries."""

import sqlite3

from fastapi.testclient import TestClient
from fireside.access.tokens import hash_token
from fireside.bootstrap.config import load_settings
from fireside.server.app import create_app
from fireside_kernel.clock import Clock, FrozenClock

API = "/api/v1"
SAMPLE = "spring-pavilion"
_TEST_SETTINGS = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2}}}
_PREVIEW_KEYS = {
    "status",
    "expires_at",
    "game_title",
    "module_title",
    "seat_name",
    "seat_summary",
    "seat_portrait",
    "hosting_mode",
    "seated_count",
}


def make_client(tmp_path, overrides=None, *, clock=None):
    cfg = load_settings([], home=tmp_path, overrides={**_TEST_SETTINGS, **(overrides or {})})
    app = create_app(cfg, overrides={Clock: clock} if clock is not None else None)
    return TestClient(app, base_url="http://localhost")


def open_with_open_seat(client, *, title="", gm_occupant="ai", headers=None):
    hdrs = headers or {}
    version = client.post(f"{API}/play/samples/{SAMPLE}", headers=hdrs).json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby", headers=hdrs).json()
    seats = [{"entity_id": None, "occupant": gm_occupant}]
    seats.extend(
        {
            "entity_id": seat["entity_id"],
            "occupant": "me" if gm_occupant == "ai" and i == 0 else "open" if i == 1 else "ai",
        }
        for i, seat in enumerate(lobby["seats"])
    )
    payload = {"seats": seats}
    if title:
        payload["title"] = title
    detail = client.post(f"{API}/module-versions/{version}/games", json=payload, headers=hdrs).json()
    seat = next(s for s in detail["seats"] if s["waiting_for_player"])
    return detail, seat, lobby


def invite(client, gid, seat_id, *, headers=None, expires_in_days=None):
    body = {"expires_in_days": expires_in_days} if expires_in_days is not None else {}
    response = client.post(f"{API}/games/{gid}/seats/{seat_id}/invites", json=body, headers=headers or {})
    assert response.status_code == 201, response.text
    return response.json()


def token_of(url: str) -> str:
    return url.rsplit("/", 1)[-1]


def preview(client, token_or_url: str, *, headers=None):
    token = token_of(token_or_url) if "/" in token_or_url else token_or_url
    return client.get(f"{API}/invites/{token}", headers=headers or {})


def claim(client, url, name="Friend", *, headers=None):
    token = token_of(url)
    return client.post(f"{API}/invites/{token}/claim", json={"display_name": name}, headers=headers or {})


def test_invite_can_be_listed_and_revoked(client):
    detail, seat, _ = open_with_open_seat(client)
    gid = detail["id"]
    inv = invite(client, gid, seat["id"])
    listed = client.get(f"{API}/games/{gid}/invites")
    assert listed.status_code == 200, listed.text
    assert [i["id"] for i in listed.json()] == [inv["id"]]
    assert listed.json()[0]["claimed"] is False
    assert "url" not in listed.json()[0] and "token" not in listed.text
    assert client.delete(f"{API}/invites/{inv['id']}").status_code == 204
    assert client.get(f"{API}/games/{gid}/invites").json() == []
    assert preview(client, inv["url"]).status_code == 404, "A revoked invitation previews as 404"
    assert claim(client, inv["url"]).status_code == 404, "A revoked invitation cannot claim a seat"


def test_reissuing_an_invite_voids_the_old_link(client):
    detail, seat, _ = open_with_open_seat(client)
    gid = detail["id"]
    first = invite(client, gid, seat["id"])
    second = invite(client, gid, seat["id"])
    assert preview(client, first["url"]).status_code == 404
    assert preview(client, second["url"]).json()["status"] == "valid"
    assert claim(client, first["url"], "Old link").status_code == 404
    claimed = claim(client, second["url"], "New link")
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["seat_id"] == seat["id"]


def test_claim_cannot_take_an_occupied_seat(client):
    detail, seat, _ = open_with_open_seat(client)
    gid = detail["id"]
    first = invite(client, gid, seat["id"])
    guest1 = claim(client, first["url"], "First friend")
    assert guest1.status_code == 200, guest1.text
    headers1 = {"Authorization": "Bearer " + guest1.json()["token"]}
    third = invite(client, gid, seat["id"])
    occupied_preview = preview(client, third["url"])
    assert occupied_preview.status_code == 200, occupied_preview.text
    assert occupied_preview.json()["status"] == "seat_occupied"
    assert occupied_preview.json()["game_title"] is None
    assert occupied_preview.json()["seat_portrait"] is None
    refused = claim(client, third["url"], "Late friend")
    assert refused.status_code == 409 and refused.json()["code"] == "E_SEAT_IN_USE"
    me = client.get(f"{API}/me", headers=headers1)
    assert me.status_code == 200 and me.json()["seat_id"] == seat["id"]
    assert client.get(f"{API}/games/{gid}", headers=headers1).status_code == 200
    assert client.get(f"{API}/games/{gid}/invites", headers=headers1).status_code == 403
    assert client.delete(f"{API}/invites/{third['id']}", headers=headers1).status_code == 403


def test_claim_still_works_without_login(client):
    detail, seat, _ = open_with_open_seat(client)
    inv = invite(client, detail["id"], seat["id"])
    assert claim(client, inv["url"]).status_code == 200


def test_guest_sees_empty_occupant_name_for_unnamed_owner_and_verbatim_custom_name(client):
    detail, seat, _ = open_with_open_seat(client)
    inv = invite(client, detail["id"], seat["id"])
    guest = claim(client, inv["url"], "Robin").json()
    headers = {"Authorization": "Bearer " + guest["token"]}
    guest_view = client.get(f"{API}/games/{detail['id']}", headers=headers).json()
    owner_seat = next(s for s in guest_view["seats"] if s["id"] == detail["my_seat_id"])
    assert owner_seat["occupant_kind"] == "human" and owner_seat["occupant_name"] == ""

    for explicit in ("Owner", "Me", "Host Lin"):
        assert client.put(f"{API}/settings/preferences", json={"display_name": explicit}).status_code == 200
        custom_detail, custom_seat, _ = open_with_open_seat(client)
        custom_inv = invite(client, custom_detail["id"], custom_seat["id"])
        custom_guest = claim(client, custom_inv["url"], "Robin").json()
        custom_view = client.get(
            f"{API}/games/{custom_detail['id']}",
            headers={"Authorization": "Bearer " + custom_guest["token"]},
        ).json()
        custom_owner_seat = next(s for s in custom_view["seats"] if s["id"] == custom_detail["my_seat_id"])
        assert custom_owner_seat["occupant_name"] == explicit


def test_invite_preview_repeated_readonly_then_claim_and_post_claim_states(client):
    detail, seat, lobby = open_with_open_seat(client, title="Night at the Pavilion", gm_occupant="me")
    gid = detail["id"]
    inv = invite(client, gid, seat["id"])
    lobby_seat = next(item for item in lobby["seats"] if item["entity_id"] == seat["entity_id"])

    # Repeated preview does not consume the invite and returns only public preview fields.
    for _ in range(5):
        resp = preview(client, inv["url"])
        assert resp.status_code == 200, resp.text
        assert resp.headers.get("cache-control") == "no-store"
        body = resp.json()
        assert set(body) == _PREVIEW_KEYS
        assert body["status"] == "valid"
        assert body["game_title"] == "Night at the Pavilion"
        assert body["module_title"] == lobby["title"]
        assert body["seat_name"] == seat["name"]
        assert body["seat_summary"] == lobby_seat["summary"]
        assert body["hosting_mode"] == "human"
        assert body["seated_count"] == 1
        assert body["expires_at"]
        portrait = body["seat_portrait"]
        assert portrait is not None
        assert portrait == lobby_seat["avatar"]
        assert set(portrait) == {"key", "width", "height", "face", "portrait_frame"}
        img_resp = client.get(f"{API}/media/img/{portrait['key']}/{portrait['face']}.webp")
        assert img_resp.status_code == 200

    # Preview stays read-only and does not take SQLite's write lock.
    holder = sqlite3.connect(client.container.db_path, timeout=0.2)
    try:
        holder.execute("BEGIN IMMEDIATE")
        holder.execute("CREATE TABLE IF NOT EXISTS _preview_lock_probe (x INTEGER)")
        locked_resp = preview(client, inv["url"])
        assert locked_resp.status_code == 200, locked_resp.text
    finally:
        holder.rollback()
        holder.close()

    # Switching GM to AI updates hosting_mode and seated_count immediately.
    gm_id = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
    assert client.put(f"{API}/games/{gid}/seats/{gm_id}/occupant", json={"occupant": "ai"}).status_code == 200
    ai_body = preview(client, inv["url"]).json()
    assert ai_body["hosting_mode"] == "ai"
    assert ai_body["seated_count"] == 0

    # Claim succeeds after repeated previews; subsequent preview shows claimed with no live data.
    claimed = claim(client, inv["url"], "Joining Friend")
    assert claimed.status_code == 200, claimed.text
    after = preview(client, inv["url"])
    assert after.status_code == 200, after.text
    after_body = after.json()
    assert set(after_body) == _PREVIEW_KEYS
    assert after_body["status"] == "claimed"
    assert after_body["expires_at"] == ai_body["expires_at"]
    for hidden_key in (
        "game_title",
        "module_title",
        "seat_name",
        "seat_summary",
        "seat_portrait",
        "hosting_mode",
        "seated_count",
    ):
        assert after_body[hidden_key] is None

    # Unknown token returns 404 with no-store.
    missing = preview(client, "totally-unknown-token")
    assert missing.status_code == 404
    assert missing.headers.get("cache-control") == "no-store"


def test_invite_preview_expired_state(tmp_path):
    clock = FrozenClock()
    with make_client(tmp_path, clock=clock) as c:
        detail, seat, _ = open_with_open_seat(c)
        inv = invite(c, detail["id"], seat["id"], expires_in_days=1)
        assert preview(c, inv["url"]).json()["status"] == "valid"

        clock.tick(2 * 86400)
        resp = preview(c, inv["url"])
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert set(body) == _PREVIEW_KEYS
        assert body["status"] == "expired"
        assert body["expires_at"]
        for hidden_key in (
            "game_title",
            "module_title",
            "seat_name",
            "seat_summary",
            "seat_portrait",
            "hosting_mode",
            "seated_count",
        ):
            assert body[hidden_key] is None
        assert claim(c, inv["url"]).status_code == 404


def test_invite_preview_unauthenticated_while_owner_routes_stay_protected(tmp_path):
    overrides = {"access": {"token": "owner-secret-passphrase"}}
    owner = {"Authorization": "Bearer owner-secret-passphrase"}
    remote = {"X-Forwarded-For": "203.0.113.50"}

    with make_client(tmp_path, overrides) as c:
        detail, seat, _ = open_with_open_seat(c, headers=owner)
        gid = detail["id"]
        inv = invite(c, gid, seat["id"], headers=owner)

        # Unauthenticated remote client can preview (even if sending a stale bearer token).
        ok = preview(c, inv["url"], headers=remote)
        assert ok.status_code == 200 and ok.json()["status"] == "valid"
        stale_ok = preview(c, inv["url"], headers={**remote, "Authorization": "Bearer stale-guest-token"})
        assert stale_ok.status_code == 200 and stale_ok.json()["status"] == "valid"

        # Owner-only invite routes still require authentication and reject unauthenticated/guest requests.
        assert c.delete(f"{API}/invites/{inv['id']}", headers=remote).status_code == 401
        assert c.get(f"{API}/games/{gid}/invites", headers=remote).status_code == 401

        claimed = claim(c, inv["url"], "Remote Guest", headers=remote)
        assert claimed.status_code == 200, claimed.text
        guest_headers = {**remote, "Authorization": f"Bearer {claimed.json()['token']}"}
        assert c.delete(f"{API}/invites/{inv['id']}", headers=guest_headers).status_code == 403
        assert c.get(f"{API}/games/{gid}/invites", headers=guest_headers).status_code == 403


def test_invite_preview_rate_limiting(tmp_path):
    overrides = {"server": {"preview_rate_per_minute": 3, "claim_rate_per_minute": 2}}
    with make_client(tmp_path, overrides) as c:
        detail, seat, _ = open_with_open_seat(c)
        inv = invite(c, detail["id"], seat["id"])
        client_a = {"X-Forwarded-For": "198.51.100.1, 203.0.113.10"}
        spoofed_a = {"X-Forwarded-For": "192.0.2.99, 203.0.113.10"}
        client_b = {"X-Forwarded-For": "203.0.113.20"}

        # Valid and unknown probes both count against the per-source preview budget.
        assert preview(c, inv["url"], headers=client_a).status_code == 200
        assert preview(c, "guess-1", headers=client_a).status_code == 404
        assert preview(c, "guess-2", headers=client_a).status_code == 404

        blocked = preview(c, inv["url"], headers=client_a)
        assert blocked.status_code == 429
        assert blocked.json()["details"]["reason"] == "rate_limited"
        assert 1 <= int(blocked.headers["Retry-After"]) <= 60
        assert blocked.headers.get("cache-control") == "no-store"

        # Left-side X-Forwarded-For spoofing cannot bypass the limit.
        assert preview(c, inv["url"], headers=spoofed_a).status_code == 429

        # Independent client B is not affected.
        assert preview(c, inv["url"], headers=client_b).status_code == 200

        # Claim uses its own limiter so previewing does not lock out legitimate claiming.
        assert claim(c, inv["url"], "Valid Guest", headers=client_a).status_code == 200


def test_invite_preview_never_leaks_private_content(tmp_path):
    owner_secret = "OWNER_SECRET_CREDENTIAL_98765"  # noqa: S105
    owner_headers = {"Authorization": f"Bearer {owner_secret}"}
    clock = FrozenClock()

    with make_client(tmp_path, {"access": {"token": owner_secret}}, clock=clock) as c:
        mod_resp = c.post(
            f"{API}/modules",
            json={"title": "Harbor Mystery", "seed": "MODULE_SEED_SPOILER_MARKER"},
            headers=owner_headers,
        )
        assert mod_resp.status_code == 201, mod_resp.text
        mod = mod_resp.json()
        mod_id = mod["module"]["id"]
        mod_world = mod["world"]["id"]

        imported = c.post(
            f"{API}/worlds/{mod_world}/entries/markdown",
            json={
                "files": [
                    {
                        "filename": "Target Hero.md",
                        "text": (
                            "---\n"
                            "type: character\n"
                            "seat: player\n"
                            "summary: Public one-line introduction.\n"
                            "---\n\n"
                            "PRIVATE_CHARACTER_PROSE_MARKER secret dagger in boot.\n"
                        ),
                    },
                    {
                        "filename": "OTHER_CHARACTER_NAME_MARKER.md",
                        "text": (
                            "---\n"
                            "type: character\n"
                            "seat: player\n"
                            "summary: Other character summary.\n"
                            "---\n\n"
                            "OTHER_CHARACTER_PROSE_MARKER\n"
                        ),
                    },
                ]
            },
            headers=owner_headers,
        )
        assert imported.status_code == 200, imported.text
        target_id, other_id = imported.json()["created"]
        version_resp = c.post(f"{API}/modules/{mod_id}/versions", json={"label": "v1"}, headers=owner_headers)
        assert version_resp.status_code == 201, version_resp.text
        version_id = version_resp.json()["id"]

        game_resp = c.post(
            f"{API}/module-versions/{version_id}/games",
            json={
                "title": "Public Table Title",
                "seats": [
                    {"entity_id": None, "occupant": "me"},
                    {"entity_id": target_id, "occupant": "open"},
                    {"entity_id": other_id, "occupant": "open"},
                ],
            },
            headers=owner_headers,
        )
        assert game_resp.status_code == 201, game_resp.text
        game = game_resp.json()
        gid = game["id"]
        target_seat = next(s for s in game["seats"] if s["entity_id"] == target_id)
        other_seat = next(s for s in game["seats"] if s["entity_id"] == other_id)

        # Seat another human participant and populate private GM notes, plan, narration, whisper, and clue.
        other_inv = invite(c, gid, other_seat["id"], headers=owner_headers)
        assert claim(c, other_inv["url"], "OTHER_PARTICIPANT_DISPLAY_NAME").status_code == 200
        assert (
            c.put(
                f"{API}/games/{gid}/gm-notes",
                json={"notes": "GM_PRIVATE_NOTE_MARKER", "plan": "GM_PRIVATE_PLAN_MARKER"},
                headers=owner_headers,
            ).status_code
            == 200
        )
        assert (
            c.post(
                f"{API}/games/{gid}/narration",
                json={"text": "STORY_EVENT_NARRATION_MARKER"},
                headers=owner_headers,
            ).status_code
            == 200
        )
        assert (
            c.post(
                f"{API}/games/{gid}/whispers",
                json={"seat_id": other_seat["id"], "text": "PRIVATE_WHISPER_MARKER"},
                headers=owner_headers,
            ).status_code
            == 200
        )
        assert (
            c.post(
                f"{API}/games/{gid}/reveals",
                json={"seats": [other_seat["id"]], "title": "CLUE_TITLE_MARKER", "text": "CLUE_BODY_MARKER"},
                headers=owner_headers,
            ).status_code
            == 201
        )

        target_inv = invite(c, gid, target_seat["id"], headers=owner_headers, expires_in_days=1)
        raw_token = token_of(target_inv["url"])
        forbidden_substrings = (
            "PRIVATE_CHARACTER_PROSE_MARKER",
            "OTHER_CHARACTER_NAME_MARKER",
            "OTHER_CHARACTER_PROSE_MARKER",
            "OTHER_PARTICIPANT_DISPLAY_NAME",
            "MODULE_SEED_SPOILER_MARKER",
            "GM_PRIVATE_NOTE_MARKER",
            "GM_PRIVATE_PLAN_MARKER",
            "STORY_EVENT_NARRATION_MARKER",
            "PRIVATE_WHISPER_MARKER",
            "CLUE_TITLE_MARKER",
            "CLUE_BODY_MARKER",
            owner_secret,
            raw_token,
            hash_token(raw_token),
            gid,
            target_seat["id"],
            target_inv["id"],
        )

        def assert_clean_response(resp, expected_status_code: int, expected_state: str | None = None):
            assert resp.status_code == expected_status_code, resp.text
            raw = resp.text
            for marker in forbidden_substrings:
                assert marker not in raw, f"Leaked {marker!r} in response: {raw}"
            if expected_status_code == 200:
                body = resp.json()
                assert set(body) == _PREVIEW_KEYS
                if expected_state is not None:
                    assert body["status"] == expected_state

        # Valid preview: only permitted public fields, seated_count == 2 (human GM + other human player).
        valid_resp = preview(c, target_inv["url"])
        assert_clean_response(valid_resp, 200, "valid")
        assert valid_resp.json()["seated_count"] == 2
        assert valid_resp.json()["seat_name"] == "Target Hero"
        assert valid_resp.json()["seat_summary"] == "Public one-line introduction."

        # Unknown token 404.
        assert_clean_response(preview(c, "unknown-token"), 404)

        # Expired invite.
        expiring_inv = invite(c, gid, target_seat["id"], headers=owner_headers, expires_in_days=1)
        clock.tick(2 * 86400)
        assert_clean_response(preview(c, expiring_inv["url"]), 200, "expired")

        # Claimed invite + seat_occupied invite.
        fresh_inv = invite(c, gid, target_seat["id"], headers=owner_headers, expires_in_days=1)
        assert claim(c, fresh_inv["url"], "SECOND_PARTICIPANT_NAME").status_code == 200
        claimed_resp = preview(c, fresh_inv["url"])
        assert_clean_response(claimed_resp, 200, "claimed")
        assert "SECOND_PARTICIPANT_NAME" not in claimed_resp.text

        occupied_inv = invite(c, gid, target_seat["id"], headers=owner_headers, expires_in_days=1)
        occupied_resp = preview(c, occupied_inv["url"])
        assert_clean_response(occupied_resp, 200, "seat_occupied")
        assert "SECOND_PARTICIPANT_NAME" not in occupied_resp.text
