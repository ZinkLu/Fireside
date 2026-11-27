"""Websocket authentication, resumption, visibility and draft updates."""

import json

import pytest
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect
from fireside.server.app import create_app
from fireside.bootstrap.config import load_settings

from tests.conftest import settle

API = "/api/v1"
SAMPLE = "spring-pavilion"


def _has_text(text):
    return lambda m: m["type"] == "event" and text in json.dumps(m, ensure_ascii=False)


def _open(client, *, gm=False, friend=None):
    """Open a game, optionally reserving a seat for a guest."""
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    seats = []
    for i, seat in enumerate(lobby["seats"]):
        occupant = "open" if i == friend else "me" if i == 0 and not gm else "ai"
        seats.append({"entity_id": seat["entity_id"], "occupant": occupant})
    if gm:
        seats.append({"entity_id": None, "role": "gm", "occupant": "me"})
    response = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats})
    assert response.status_code == 201, response.text
    return response.json()


def _guest(client, game):
    seat = next(s for s in game["seats"] if s["waiting_for_player"])
    url = client.post(f"{API}/games/{game['id']}/seats/{seat['id']}/invites", json={}).json()["url"]
    claimed = client.post(f"{API}/invites/{url.rsplit('/', 1)[-1]}/claim", json={"display_name": "Visitor"})
    return seat, claimed.json()["token"]


@pytest.fixture()
def guarded(tmp_path, monkeypatch):
    """A token-protected server that allows a specified reverse proxy."""
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    overrides = {
        "model": "test",
        "server": {"token": "s3cret", "realtime": {"heartbeat_s": 0.2, "allowed_origins": ["https://proxy.example"]}},
    }
    with TestClient(
        create_app(load_settings([], home=tmp_path, overrides=overrides)), base_url="http://localhost"
    ) as c:
        yield c


def test_auth_is_required_when_a_token_is_set(guarded, connect_realtime):
    with guarded.websocket_connect(f"{API}/ws", headers={"host": "localhost", "origin": "http://localhost"}) as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        assert ws.receive_json()["code"] == "E_AUTH_REQUIRED"
    with connect_realtime(guarded, token="s3cret"):
        pass


def test_foreign_origin_is_refused(guarded):
    with pytest.raises(WebSocketDisconnect):
        with guarded.websocket_connect(
            f"{API}/ws", headers={"host": "localhost", "origin": "https://evil.example"}
        ) as ws:
            ws.receive_json()


def test_listed_proxy_origin_connects(guarded, connect_realtime):
    with connect_realtime(guarded, token="s3cret", headers={"origin": "https://proxy.example"}):
        pass


def test_bad_message_keeps_the_connection(client, realtime):
    game = _open(client)
    with realtime() as rt:
        rt.send(type="nonsense")
        assert rt.until(lambda m: m["type"] == "error")["code"] == "E_VALIDATION"
        assert rt.subscribe("game", "gam_missing")["code"] == "E_NOT_FOUND"
        assert rt.subscribe("game", game["id"])["type"] == "subscribed"


def test_cursor_replays_missed_frames_and_unknown_cursor_resyncs(client, realtime):
    game = _open(client)
    gid = game["id"]
    with realtime() as rt:
        rt.subscribe("game", gid)
        client.post(f"{API}/games/{gid}/posts", json={"speech": "RT-First", "client_key": "a"})
        cursor = rt.until(_has_text("RT-First"))["id"]
    client.post(f"{API}/games/{gid}/posts", json={"speech": "RT-While offline", "client_key": "b"})
    with realtime() as rt:
        assert rt.subscribe("game", gid, cursor=cursor)["type"] == "subscribed"
        assert rt.until(_has_text("RT-While offline"))["id"] > cursor
        assert not any("RT-First" in json.dumps(m, ensure_ascii=False) for m in rt.seen)
        resync = rt.subscribe("game", gid, sub="s2", cursor="frm_00000000000000000000000000")
        assert resync["type"] == "subscribed"
        assert rt.until(lambda m: m["type"] == "resync" and m["sub"] == "s2")["reason"] == "evicted"


def test_oversized_backlog_resyncs_instead_of_looping(tmp_path, monkeypatch, connect_realtime):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    overrides = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2, "queue_max": 8, "ring_size": 500}}}
    app = create_app(load_settings([], home=tmp_path, overrides=overrides))
    with TestClient(app, base_url="http://localhost") as c:
        gid = _open(c)["id"]
        with connect_realtime(c) as rt:
            rt.subscribe("game", gid)
            c.post(f"{API}/games/{gid}/posts", json={"speech": "First", "client_key": "k0"})
            cursor = rt.until(_has_text("First"))["id"]
        for i in range(1, 12):
            c.post(f"{API}/games/{gid}/posts", json={"speech": "Backlog", "client_key": f"k{i}"})
        with connect_realtime(c) as rt:
            assert rt.subscribe("game", gid, cursor=cursor)["type"] == "subscribed"
            assert rt.until(lambda m: m["type"] == "resync")["reason"] == "evicted"
            c.post(f"{API}/games/{gid}/posts", json={"speech": "After resync", "client_key": "kafter"})
            assert rt.until(_has_text("After resync"))["type"] == "event"


def test_guest_is_bound_to_their_game_and_sees_only_their_seat(client, realtime):
    game = _open(client, friend=1)
    other = _open(client)
    _, token = _guest(client, game)
    world = client.post(f"{API}/worlds", json={"name": "Other world"}).json()
    session = client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()
    with realtime(token=token) as rt:
        assert rt.subscribe("game", game["id"], sub="own")["type"] == "subscribed"
        assert rt.subscribe("game", other["id"], sub="x")["code"] == "E_VISIBILITY_DENIED"
        assert rt.subscribe("world", world["id"], sub="y")["code"] == "E_VISIBILITY_DENIED"
        assert rt.subscribe("authoring", session["id"], sub="z")["code"] == "E_VISIBILITY_DENIED"
        rt.send(
            type="authoring.send",
            reply_id="guest-reply",
            session_id=session["id"],
            message={"content": "Draft a passage"},
        )
        refused = rt.until(lambda m: m["type"] == "error" and m.get("reply_id") == "guest-reply")
        assert refused["code"] == "E_VISIBILITY_DENIED"
        client.post(f"{API}/games/{game['id']}/whispers", json={"text": "RT-Private to other seat", "client_key": "w"})
        client.post(f"{API}/games/{game['id']}/posts", json={"speech": "RT-All heard", "client_key": "p"})
        rt.until(_has_text("RT-All heard"))
    assert "RT-Private to other seat" not in json.dumps(rt.seen, ensure_ascii=False)


def test_kicked_guest_stops_receiving_the_game(client, realtime):
    game = _open(client, friend=1)
    gid = game["id"]
    seat, token = _guest(client, game)
    with realtime(token=token) as rt:
        rt.subscribe("game", gid)
        client.put(f"{API}/games/{gid}/seats/{seat['id']}/occupant", json={"occupant": "ai"})
        rt.until(lambda m: m["type"] == "event" and m["event"] == "seat.changed")
        client.post(f"{API}/games/{gid}/posts", json={"speech": "RT-After handoff", "client_key": "after"})
        with pytest.raises(AssertionError):
            rt.until(_has_text("RT-After handoff"), timeout=1.5)


def test_seat_change_moves_the_live_view(client, realtime):
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()["seats"]
    seats = [{"entity_id": seat["entity_id"], "occupant": "open" if i == 1 else "ai"} for i, seat in enumerate(lobby)]
    game = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats}).json()
    gid = game["id"]
    _, token = _guest(client, game)
    guest = {"Authorization": f"Bearer {token}"}
    mine = next(s for s in game["seats"] if s["role"] == "player" and not s["waiting_for_player"])
    with realtime() as rt:
        rt.subscribe("game", gid)
        client.post(f"{API}/games/{gid}/whispers", json={"text": "RT-Before sitting"}, headers=guest)
        rt.until(_has_text("RT-Before sitting"))
        client.put(f"{API}/games/{gid}/seats/{mine['id']}/occupant", json={"occupant": "me"})
        rt.until(lambda m: m["type"] == "event" and m["event"] == "seat.changed")
        client.post(f"{API}/games/{gid}/whispers", json={"text": "RT-After sitting"}, headers=guest)
        client.post(f"{API}/games/{gid}/posts", json={"speech": "RT-All heard", "client_key": "p"}, headers=guest)
        rt.until(_has_text("RT-All heard"))
    assert "RT-After sitting" not in json.dumps(rt.seen, ensure_ascii=False)


def test_visible_drafts_arrive_without_other_seats_working_signals(client, realtime):
    game = _open(client)
    gid = game["id"]
    with realtime() as rt:
        rt.subscribe("game", gid)
        posted = client.post(f"{API}/games/{gid}/posts", json={"action": "Open the door.", "client_key": "go"})
        assert posted.is_success, posted.text
        rt.until(lambda m: m["type"] == "event" and m["event"] == "game.draft")
        rt.until(
            lambda m: (
                m["type"] == "event" and m["event"] == "game.event" and m["data"]["payload"]["kind"] == "narration"
            )
        )
        assert not rt.events("game.working")
        assert all("id" not in m for m in rt.events("game.draft"))
