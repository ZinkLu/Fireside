"""Websocket authentication, resumption, visibility and draft updates."""

import json
import time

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
        client.post(f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "RT-First", "client_key": "a"})
        cursor = rt.until(_has_text("RT-First"))["id"]
    client.post(f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "RT-While offline", "client_key": "b"})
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
            c.post(f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "First", "client_key": "k0"})
            cursor = rt.until(_has_text("First"))["id"]
        for i in range(1, 12):
            c.post(f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "Backlog", "client_key": f"k{i}"})
        with connect_realtime(c) as rt:
            assert rt.subscribe("game", gid, cursor=cursor)["type"] == "subscribed"
            assert rt.until(lambda m: m["type"] == "resync")["reason"] == "evicted"
            c.post(f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "After resync", "client_key": "kafter"})
            assert rt.until(_has_text("After resync"))["type"] == "event"


def _until(condition, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while not condition():
        assert time.time() < deadline, "the condition did not hold in time"
        time.sleep(0.02)


def test_a_table_room_lives_while_anyone_watches_and_closes_after_the_last_viewer_leaves(
    tmp_path, monkeypatch, connect_realtime
):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    overrides = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2, "room_idle_grace_s": 0.2}}}
    app = create_app(load_settings([], home=tmp_path, overrides=overrides))
    with TestClient(app, base_url="http://localhost") as c:
        rooms = app.state.container.rooms
        gid = _open(c)["id"]
        settle(c, gid)
        # Nobody watched the opening, so its room closes once its work has ended and the grace has passed.
        _until(lambda: rooms.get(gid) is None)
        with connect_realtime(c) as first:
            assert first.subscribe("game", gid)["type"] == "subscribed"
            room = rooms.get(gid)
            assert room is not None
            with connect_realtime(c) as second:
                assert second.subscribe("game", gid)["type"] == "subscribed"
            time.sleep(0.6)
            assert rooms.get(gid) is room, "the first tab still watches the table"
        _until(lambda: rooms.get(gid) is None)
        # The closed room hears nothing more, and the next action on the table opens a new one.
        c.post(f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "Back again", "client_key": "back"})
        assert rooms.get(gid) not in (None, room) and not room.director.active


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
        client.post(
            f"{API}/games/{game['id']}/posts", json={"kind": "ooc", "speech": "RT-All heard", "client_key": "p"}
        )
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
        client.post(
            f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "RT-After handoff", "client_key": "after"}
        )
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
        client.post(
            f"{API}/games/{gid}/posts", json={"kind": "ooc", "speech": "RT-All heard", "client_key": "p"}, headers=guest
        )
        rt.until(_has_text("RT-All heard"))
    assert "RT-After sitting" not in json.dumps(rt.seen, ensure_ascii=False)


def test_seated_player_receives_public_working_signals(client, realtime):
    game = _open(client)
    gid = game["id"]
    settle(client, gid)
    gm = next(s["id"] for s in game["seats"] if s["role"] == "gm")
    known = {s["id"] for s in client.get(f"{API}/games/{gid}").json()["seats"]}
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
        # The seated player now sees the public table actors working, including the GM.
        rt.until(lambda m: m["type"] == "event" and m["event"] == "game.working" and not m["data"]["payload"]["busy"])
        working = rt.events("game.working")
        busy_actors = {m["data"]["payload"]["seat_id"] for m in working if m["data"]["payload"]["busy"]}
        assert gm in busy_actors
        assert busy_actors and busy_actors <= known
        assert all("id" not in m for m in rt.events("game.draft"))
        assert all("id" not in m for m in working)


def test_seated_player_never_sees_hidden_seat_working(client, realtime, monkeypatch):
    from fireside.models.play import Step
    from fireside.play.service.games import GameService
    from fireside.play.service.turns import TurnService

    game = _open(client, gm=True, friend=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    settle(client, gid)
    seat, token = _guest(client, game)
    present = next(
        s["id"] for s in client.get(base).json()["seats"] if s["role"] == "player" and s["occupant_kind"] == "ai"
    )
    assert client.post(base + "/scene", json={"title": "Hall", "members": [seat["id"], present]}).is_success
    hidden = next(s["id"] for s in client.get(base).json()["seats"] if s["occupant_kind"] == "ai" and not s["on_scene"])
    step = {"seat": None}

    async def fake_next_step(self, game_id):
        # The view's pending-work probe asks too, so the scripted turn is spent only when it starts.
        return Step(kind="seat", seat_id=step["seat"]) if step["seat"] else Step()

    real_run = TurnService.run

    async def run_once(self, game_id, seat_id, **kwargs):
        step["seat"] = None
        return await real_run(self, game_id, seat_id, **kwargs)

    monkeypatch.setattr(GameService, "next_step", fake_next_step)
    monkeypatch.setattr(TurnService, "run", run_once)
    with realtime(token=token) as rt:
        rt.subscribe("game", gid)
        # An off-scene character's turn stays invisible to the seated guest.
        step["seat"] = hidden
        assert client.post(base + "/continue").is_success
        rt.until(lambda m: m["type"] == "event" and m["event"] == "game.working" and not m["data"]["payload"]["busy"])
        assert all(m["data"]["payload"]["seat_id"] != hidden for m in rt.events("game.working"))
        assert not any(m["data"]["payload"]["busy"] for m in rt.events("game.working"))
        # Its live draft reaches only the GM and itself.
        assert all(m["data"]["payload"]["seat_id"] != hidden for m in rt.events("game.draft"))
        # A present character's turn is visible to the same guest.
        step["seat"] = present
        assert client.post(base + "/continue").is_success
        rt.until(
            lambda m: (
                m["type"] == "event"
                and m["event"] == "game.working"
                and m["data"]["payload"]["busy"]
                and m["data"]["payload"]["seat_id"] == present
            )
        )
        # So is its live draft: the first beat of its first block, without a tag.
        draft = rt.until(
            lambda m: m["type"] == "event" and m["event"] == "game.draft" and m["data"]["payload"]["seat_id"] == present
        )["data"]["payload"]
        assert draft["field"] == "action" and "Raises the lantern toward the passage.".startswith(draft["text"])


def test_public_turn_failure_broadcasts_sanitized_error_to_players(client, realtime, monkeypatch):
    from fireside_kernel.errors import ValidationError

    from fireside.models.play import Step
    from fireside.play.service.games import GameService
    from fireside.play.service.turns import TurnService
    from fireside.server.table_status import PUBLIC_TURN_ERROR

    game = _open(client, gm=True, friend=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    settle(client, gid)
    seat, token = _guest(client, game)
    present = next(
        s["id"] for s in client.get(base).json()["seats"] if s["role"] == "player" and s["occupant_kind"] == "ai"
    )
    assert client.post(base + "/scene", json={"title": "Hall", "members": [seat["id"], present]}).is_success
    step = {"seat": None}
    secret = "secret provider trace with prompt and tool arguments"

    async def fake_next_step(self, game_id):
        return Step(kind="seat", seat_id=step["seat"]) if step["seat"] else Step()

    async def failing_run(self, game_id, seat_id, **kwargs):
        step["seat"] = None
        raise ValidationError(secret)

    monkeypatch.setattr(GameService, "next_step", fake_next_step)
    monkeypatch.setattr(TurnService, "run", failing_run)
    with realtime(token=token) as guest, realtime() as owner:
        guest.subscribe("game", gid)
        owner.subscribe("game", gid)
        step["seat"] = present
        assert client.post(base + "/continue").is_success
        guest.until(lambda m: m["type"] == "event" and m["event"] == "game.working" and m["data"]["payload"]["error"])
        owner.until(
            lambda m: m["type"] == "event" and m["event"] == "game.working" and m["data"]["payload"]["error"] == secret
        )
        guest_errors = [
            m["data"]["payload"]["error"] for m in guest.events("game.working") if m["data"]["payload"]["error"]
        ]
        assert guest_errors and all(e == PUBLIC_TURN_ERROR for e in guest_errors)
        assert secret not in json.dumps(guest.seen, ensure_ascii=False)


def test_the_backstage_director_reaches_only_the_gm_and_leaves_a_players_error_in_place(client, realtime, monkeypatch):
    from fireside_kernel.errors import ValidationError

    from fireside.llm.testing import TestProviderControl
    from fireside.models.play import Step
    from fireside.play.service.games import GameService
    from fireside.play.service.turns import TurnService
    from fireside.server.table_status import PUBLIC_TURN_ERROR

    game = _open(client, gm=True, friend=0)
    gid, gm = game["id"], game["my_seat_id"]
    base = f"{API}/games/{gid}"
    settle(client, gid)
    for _ in range(500):
        view = client.get(base).json()
        if view["gm"]["director_brief"] and view["working_phase"] is None:
            break
        time.sleep(0.02)
    seat, token = _guest(client, game)
    guest_headers = {"Authorization": f"Bearer {token}"}
    present = next(
        s["id"] for s in client.get(base).json()["seats"] if s["role"] == "player" and s["occupant_kind"] == "ai"
    )
    assert client.post(base + "/scene", json={"title": "Hall", "members": [seat["id"], present]}).is_success
    step = {"seat": None}
    secret = "secret provider trace"

    async def fake_next_step(self, game_id):
        return Step(kind="seat", seat_id=step["seat"]) if step["seat"] else Step()

    async def failing_run(self, game_id, seat_id, **kwargs):
        step["seat"] = None
        raise ValidationError(secret)

    monkeypatch.setattr(GameService, "next_step", fake_next_step)
    monkeypatch.setattr(TurnService, "run", failing_run)
    broadcaster = client.container.broadcaster
    emit = broadcaster.emit
    frames: list[tuple[dict, frozenset]] = []

    def record(topic, event, data, vis, **kwargs):
        if event == "game.working":
            frames.append((data["payload"], vis.seats))
        return emit(topic, event, data, vis, **kwargs)

    monkeypatch.setattr(broadcaster, "emit", record)

    def working(message) -> bool:
        return message["type"] == "event" and message["event"] == "game.working"

    with realtime(token=token) as guest, realtime() as owner:
        guest.subscribe("game", gid)
        owner.subscribe("game", gid)
        step["seat"] = present
        assert client.post(base + "/continue").is_success
        guest.until(lambda m: working(m) and m["data"]["payload"]["error"] == PUBLIC_TURN_ERROR)
        owner.until(lambda m: working(m) and m["data"]["payload"]["error"] == secret)
        seen_by_guest = len(guest.events("game.working"))
        failed_turn = len(frames)
        # The GM asks the Director for guidance while the main stage is idle.
        TestProviderControl.latency(200)
        asked = client.post(base + "/director-requests", json={"instruction": "Plan the chase."})
        assert asked.is_success, asked.text
        started = owner.until(lambda m: working(m) and m["data"]["payload"]["phase"] == "preparing")
        ended = owner.until(lambda m: working(m) and m["data"]["payload"]["phase"] is None)
        TestProviderControl.latency(0)
        # The GM side learns that the Director prepares and when it is done, with its own error left as it was.
        assert started["data"]["payload"] == {"busy": False, "seat_id": None, "error": secret, "phase": "preparing"}
        assert ended["data"]["payload"] == {"busy": False, "seat_id": None, "error": secret, "phase": None}
        # Nothing of it reaches the seated player: no frame that would clear their error or show them busy.
        backstage = frames[failed_turn:]
        assert [audience for _, audience in backstage] == [frozenset({gm}), frozenset({gm})]
        assert len(guest.events("game.working")) == seen_by_guest
    player_view = client.get(base, headers=guest_headers).json()
    assert (player_view["error"], player_view["working_phase"]) == (PUBLIC_TURN_ERROR, None)
