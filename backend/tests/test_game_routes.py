"""Exercise normal table HTTP entry points using a bundled adventure."""

from pathlib import Path

from fastapi.testclient import TestClient
from fireside.server.app import create_app
from fireside.bootstrap.config import load_settings

from tests.conftest import settle
from tests.support.models import tool_less_model

API = "/api/v1"


def sample_seat_aliases(slug):
    """Seat aliases declared in the sample's character front matter (kept out of test literals)."""
    import yaml
    import fireside.samples

    seats = {}
    for path in (Path(fireside.samples.__file__).parent / "play" / slug).rglob("*.md"):
        text = path.read_text()
        if not text.startswith("---"):
            continue
        front = yaml.safe_load(text.split("---")[1])
        seat = (front.get("meta") or {}).get("seat") if isinstance(front, dict) else None
        if seat:
            seats[front["name"]] = front.get("aliases") or []
    return seats


def install(client):
    sample = client.post(f"{API}/play/samples/sunken-belfry")
    assert sample.status_code == 201, sample.text
    return sample.json()["module_version_id"]


def open_game(client, version, *, human_gm=False, key="open"):
    data = {"seats": [{"occupant": "me", "role": "gm"}] if human_gm else [], "client_key": key}
    result = client.post(f"{API}/module-versions/{version}/games", json=data)
    assert result.status_code == 201, result.text
    return result.json()


def test_spectator_and_controller_have_separate_permissions(client):
    version = install(client)
    assert install(client) == version
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    assert lobby["seats"] and all("body_markdown" not in s for s in lobby["seats"])
    assert {s["name"]: s["aliases"] for s in lobby["seats"]} == sample_seat_aliases("sunken-belfry")
    game = open_game(client, version)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    assert open_game(client, version)["id"] == gid
    detail = settle(client, gid)
    assert detail["error"] is None and detail["gm"]["director_brief"]
    assert client.get(base + "/book").status_code == 200
    assert client.post(base + "/narration", json={"text": "Forbidden."}).status_code == 403
    events = client.get(base + "/events").json()["events"]
    # One kick runs one GM beat, then the seats it called on, and stops before a second GM beat.
    called = [s["id"] for s in detail["seats"] if s["role"] != "gm" and s["on_scene"]]
    assert len([e for e in events if e["kind"] == "narration"]) == 1
    assert [e["author_seat_id"] for e in events if e["kind"] == "speech"] == called
    assert detail["pending_speakers"] == []
    client.post(base + "/continue")
    assert settle(client, gid)["error"] is None
    story = client.get(base + "/events").json()["events"]
    assert sum(e["kind"] == "narration" for e in story) == 2
    assert len([e for e in story if e["kind"] == "speech"]) == 2 * len(called)
    gm = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
    assert client.put(base + f"/seats/{gm}/occupant", json={"occupant": "me"}).json()["my_seat_id"] == gm
    assert client.post(base + "/narration", json={"text": "Thunder."}).status_code == 200
    assert client.post(base + "/pace", json={"pace": "paused"}).status_code == 200
    assert client.post(base + "/posts", json={"kind": "ooc", "speech": "Tea?"}).status_code == 200
    assert [e["text"] for e in client.get(base + "/events?channel=ooc").json()["events"]] == ["Tea?"]
    assert all(e["kind"] != "ooc" for e in client.get(base + "/events").json()["events"])


def test_seat_models_without_tool_calling_are_refused_before_the_table_changes(client):
    plain = tool_less_model(client)
    version = install(client)
    seats = [{"role": "gm", "occupant": "ai", "model_id": plain}]
    refused = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats, "client_key": "plain"})
    assert refused.status_code == 400 and refused.json()["details"]["reason"] == "tools_unsupported", refused.text
    assert client.get(f"{API}/games").json()["items"] == []
    gid = open_game(client, version)["id"]
    seat = next(s for s in settle(client, gid)["seats"] if s["role"] != "gm")
    url = f"{API}/games/{gid}/seats/{seat['id']}/model"
    refused = client.put(url, json={"model_id": plain})
    assert refused.status_code == 400 and refused.json()["details"]["reason"] == "tools_unsupported", refused.text
    assert (
        next(s for s in client.get(f"{API}/games/{gid}").json()["seats"] if s["id"] == seat["id"])["model_id"] is None
    )
    assert client.put(url, json={"model_id": "test:default"}).status_code == 200


def test_human_gm_dice_retries_and_notebook_handoff(client):
    version = install(client)
    detail = open_game(client, version, human_gm=True)
    base = f"{API}/games/{detail['id']}"
    first = next(s for s in detail["seats"] if s["role"] == "player")
    gm = detail["my_seat_id"]
    roll = {"actor": "Scout", "formula": "2d20kh1+3", "target": 15, "secret": True, "client_key": "once"}
    one = client.post(base + "/gm-rolls", json=roll)
    two = client.post(base + "/gm-rolls", json=roll)
    assert one.is_success and one.json()["id"] == two.json()["id"]
    assert first["on_scene"] is True
    assert client.post(
        base + "/roll-requests", json={"seat_id": first["id"], "formula": "1d6", "reason": "Search"}
    ).is_success
    # The request queues the check; the worker rolls for the AI seat without the human GM asking it to continue.
    assert settle(client, detail["id"])["pending_roll"] is None
    rolls = [e for e in client.get(base + "/events").json()["events"] if e["author_seat_id"] == first["id"]]
    assert [e["kind"] for e in rolls] == ["roll"]
    notebook = {"markdown": "A free-form note."}
    assert client.put(base + f"/seats/{gm}/note", json=notebook).is_success
    back = client.put(base + f"/seats/{gm}/occupant", json={"occupant": "ai"})
    assert back.json()["gm"]["notes"] == notebook["markdown"]
    taken = client.put(base + f"/seats/{first['id']}/occupant", json={"occupant": "me"})
    assert taken.json()["me"]["body_markdown"] and taken.json()["gm"] is None
    events = client.get(base + "/events").json()["events"]
    assert sum(e["detail"]["mechanics"].get("screen_roll", False) for e in events) == 1
    assert all(e["detail"]["roll"] is None or not e["detail"]["roll"]["secret"] for e in events)
    assert client.get(base + "/book").status_code == 403


def test_gm_scene_controls_address_one_shared_scene(client):
    detail = open_game(client, install(client), human_gm=True)
    base = f"{API}/games/{detail['id']}"
    gm = detail["my_seat_id"]
    players = [s["id"] for s in detail["seats"] if s["role"] == "player"]
    assert "scene_group" not in detail
    assert {s["id"]: s["on_scene"] for s in detail["seats"]} == dict.fromkeys([gm, *players], True)
    scene = client.post(base + "/scene", json={"title": "Belfry", "time": "Dusk", "members": players[:2]})
    assert scene.is_success
    assert (scene.json()["scene_title"], scene.json()["scene_time"]) == ("Belfry", "Dusk")
    assert [s["on_scene"] for s in scene.json()["seats"] if s["role"] == "player"] == [True, True, False]
    comma_scene = client.post(
        base + "/scene", json={"title": "Belfry, North Wing", "time": "Midnight, Snow", "client_key": "comma-scene"}
    )
    assert comma_scene.is_success
    scene_events = [e for e in client.get(base + "/events").json()["events"] if e["kind"] == "scene"]
    assert scene_events[-1]["text"] == "Belfry, North Wing, Midnight, Snow"
    assert scene_events[-1]["detail"]["scene_title"] == "Belfry, North Wing"
    assert scene_events[-1]["detail"]["scene_time"] == "Midnight, Snow"
    # A client written for party groups may still send one; the field is ignored and the shared scene is addressed.
    assert client.post(base + "/narration", json={"text": "Bells.", "group": "tower"}).is_success
    roll = client.post(base + "/gm-rolls", json={"actor": "Gull", "formula": "1d4", "group": "tower"}).json()
    narration = next(e for e in client.get(base + "/events").json()["events"] if e["text"] == "Bells.")
    audience = {"kind": "scene", "seat_ids": [gm, *players[:2]]}
    assert narration["visibility"] == roll["visibility"] == audience


def test_auto_advance_is_retired_and_restart_reuses_persisted_sessions(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    settings = load_settings([], home=tmp_path, overrides={"model": "test"})
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        detail = open_game(client, install(client))
        gid = detail["id"]
        base = f"{API}/games/{gid}"
        detail = settle(client, gid)
        assert "auto_advance" not in detail
        assert client.put(base + "/auto-advance", json={"enabled": True}).status_code == 404
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        detail = client.get(base).json()
        assert not detail["busy"] and "auto_advance" not in detail
        assert client.post(base + "/continue").is_success
        assert settle(client, gid)["error"] is None


def test_view_stays_busy_for_visible_work_finishing_during_the_read(client, monkeypatch):
    from fireside.play.service.games import GameService

    gid = open_game(client, install(client))["id"]
    detail = settle(client, gid)
    base = f"{API}/games/{gid}"
    first, other, hidden = [s["id"] for s in detail["seats"] if s["role"] == "player"][:3]
    gm = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
    # While still the observing owner, move one character off scene so it becomes a hidden actor.
    assert client.put(f"{base}/seats/{gm}/occupant", json={"occupant": "me"}).is_success
    assert client.post(base + "/scene", json={"title": "Belfry", "members": [first, other]}).is_success
    assert client.put(f"{base}/seats/{gm}/occupant", json={"occupant": "ai"}).is_success
    assert client.put(f"{base}/seats/{first}/occupant", json={"occupant": "me"}).status_code == 200
    worker = client.container.games
    running = {"actor": first}
    original = GameService.view

    async def finish_during_view(service, *args, **kwargs):
        snapshot = await original(service, *args, **kwargs)
        running["actor"] = None
        return snapshot

    monkeypatch.setattr(GameService, "view", finish_during_view)
    monkeypatch.setattr(worker, "busy", lambda game: running["actor"] is not None)
    monkeypatch.setattr(worker, "working_seat", lambda game: running["actor"])
    # Work that finishes during the read is still reported from the before-snapshot.
    response = client.get(base).json()
    assert response["busy"] is True and response["working_seat_id"] == first
    assert client.get(base).json()["busy"] is False
    # A seated player sees the GM, themselves and any on-scene character working.
    for actor in (gm, first, other):
        running["actor"] = actor
        response = client.get(base).json()
        assert response["busy"] is True and response["working_seat_id"] == actor
    # An off-scene character stays hidden from the seated player.
    running["actor"] = hidden
    response = client.get(base).json()
    assert response["busy"] is False and response["working_seat_id"] is None
    # The privileged owner still sees the hidden actor.
    assert client.put(f"{base}/seats/{first}/occupant", json={"occupant": "ai"}).is_success
    running["actor"] = hidden
    response = client.get(base).json()
    assert response["busy"] is True and response["working_seat_id"] == hidden


def test_player_error_is_sanitized_and_hidden_failures_stay_silent(client, monkeypatch):
    from fireside.server.game_worker import PUBLIC_TURN_ERROR

    gid = open_game(client, install(client))["id"]
    detail = settle(client, gid)
    base = f"{API}/games/{gid}"
    first, other, hidden = [s["id"] for s in detail["seats"] if s["role"] == "player"][:3]
    gm = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
    assert client.put(f"{base}/seats/{gm}/occupant", json={"occupant": "me"}).is_success
    assert client.post(base + "/scene", json={"title": "Belfry", "members": [first, other]}).is_success
    assert client.put(f"{base}/seats/{gm}/occupant", json={"occupant": "ai"}).is_success
    assert client.put(f"{base}/seats/{first}/occupant", json={"occupant": "me"}).is_success
    worker = client.container.games
    detailed = "provider traceback: secret prompt and tool arguments"
    state = {"failed": other}
    monkeypatch.setattr(worker, "error", lambda game: detailed)
    monkeypatch.setattr(worker, "failed_seat", lambda game: state["failed"])
    # A failure of a turn the player could see reaches them only as sanitized copy.
    for actor in (gm, first, other):
        state["failed"] = actor
        assert client.get(base).json()["error"] == PUBLIC_TURN_ERROR
    # A hidden actor's failure tells the player nothing.
    state["failed"] = hidden
    assert client.get(base).json()["error"] is None
    # The privileged owner keeps the detailed diagnostics in every case.
    assert client.put(f"{base}/seats/{first}/occupant", json={"occupant": "ai"}).is_success
    for actor in (gm, other, hidden):
        state["failed"] = actor
        assert client.get(base).json()["error"] == detailed
