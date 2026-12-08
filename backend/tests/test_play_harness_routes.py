"""Server contracts of the play harness: the per-kick budget, pause cancellation, beats, phases and GM controls."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fireside.bootstrap.config import load_settings
from fireside.llm.testing import TestProviderControl
from fireside.models.llm import Purpose
from fireside.play import offline
from fireside.server.app import create_app

from tests.conftest import open_realtime, settle

API = "/api/v1"
SAMPLE = "sunken-belfry"


@pytest.fixture(autouse=True)
def _offline_model() -> Iterator[None]:
    TestProviderControl.reset()
    offline.install()
    yield
    TestProviderControl.reset()
    offline.install()


@contextmanager
def _server(tmp_path, monkeypatch, **overrides: Any) -> Iterator[TestClient]:
    """A test server that publishes every draft chunk, with optional settings overrides."""
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2, "draft_interval_s": 0}}, **overrides}
    app = create_app(load_settings([], home=tmp_path, overrides=settings))
    with TestClient(app, base_url="http://localhost") as client:
        yield client


def _wait(probe: Callable[[], Any], what: str, timeout: float = 15.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := probe():
            return result
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {what}")


def _open(client: TestClient, *, gm: bool = False, guest: int | None = None) -> dict[str, Any]:
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()["seats"]
    seats = [{"entity_id": s["entity_id"], "occupant": "open" if i == guest else "ai"} for i, s in enumerate(lobby)]
    if gm:
        seats.append({"entity_id": None, "role": "gm", "occupant": "me"})
    opened = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats})
    assert opened.status_code == 201, opened.text
    return opened.json()


def _guest(client: TestClient, game: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    seat = next(s for s in game["seats"] if s["waiting_for_player"])
    url = client.post(f"{API}/games/{game['id']}/seats/{seat['id']}/invites", json={}).json()["url"]
    claimed = client.post(f"{API}/invites/{url.rsplit('/', 1)[-1]}/claim", json={"display_name": "Visitor"})
    return seat, {"Authorization": f"Bearer {claimed.json()['token']}"}


def _events(client: TestClient, game_id: str, kind: str, headers: dict[str, str] | None = None) -> list[dict]:
    events = client.get(f"{API}/games/{game_id}/events", headers=headers or {}).json()["events"]
    return [e for e in events if e["kind"] == kind]


def _echo_instruction(messages, seed) -> str:
    """A Director brief that records the instruction it was asked to plan for."""
    prompt = json.loads(messages[-1].content)
    return "## Now\n" + str(prompt.get("instruction") or "Opening.")


def _purposes(game_id: str) -> list[str]:
    """The model calls the offline provider served for this game, in order."""
    return [call["purpose"] for call in TestProviderControl.history() if call["game_id"] == game_id]


def _scripted_gm(
    handoff: Callable[[dict[str, Any]], dict[str, Any]], beats: list[dict[str, Any]], narration: str = "The bell tolls."
) -> Callable[[Any, int], str]:
    """An offline GM that answers every beat with one handoff and then narrates; `beats` records what it read."""

    def reply(messages, seed) -> str:
        try:
            beat = json.loads(messages[-1].content)
        except ValueError:
            # The handoff's tool result: the beat closes with its narration.
            return narration
        beats.append(beat)
        return json.dumps({"tool_name": "handoff", "arguments": handoff(beat)})

    return reply


def test_a_kick_stops_at_the_ai_step_cap_and_continue_grants_a_new_budget(tmp_path, monkeypatch):
    with _server(tmp_path, monkeypatch, play={"max_ai_steps": 2}) as client:
        game = _open(client)
        gid = game["id"]
        detail = settle(client, gid)
        called = [s["id"] for s in detail["seats"] if s["role"] != "gm" and s["on_scene"]]
        assert len(called) >= 3
        # The GM beat and one seat spend the budget. The judgment that seat's turn owes is not a turn and still
        # runs, so the next seat in line is never left waiting on it.
        assert len(_events(client, gid, "narration")) == 1
        assert [e["author_seat_id"] for e in _events(client, gid, "speech")] == called[:1]
        assert detail["pending_speakers"] == called[1:]
        assert _purposes(gid).count(Purpose.channel_judge) == 1
        assert client.post(f"{API}/games/{gid}/continue").is_success
        detail = settle(client, gid)
        assert [e["author_seat_id"] for e in _events(client, gid, "speech")] == called[:3]
        assert detail["pending_speakers"] == called[3:]
        assert len(_events(client, gid, "narration")) == 1


def test_pausing_cancels_the_in_flight_turn_and_nothing_resumes_until_play_does(client):
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    seat = next(s["id"] for s in game["seats"] if s["role"] == "player")
    TestProviderControl.latency(5000)
    started = time.monotonic()
    assert client.post(base + "/call", json={"seat_ids": [seat]}).is_success
    running = _wait(
        lambda: (view := client.get(base).json())["busy"] and view["working_phase"] == "thinking" and view,
        "the seat turn to start",
    )
    assert running["working_seat_id"] == seat
    paused = client.post(base + "/pace", json={"pace": "paused"})
    assert paused.is_success and paused.json()["pace"] == "paused"
    idle = _wait(lambda: not (view := client.get(base).json())["busy"] and view, "the turn to stop")
    assert time.monotonic() - started < 4
    assert (idle["error"], idle["working_phase"], idle["pending_speakers"]) == (None, None, [seat])
    TestProviderControl.latency(0)
    # A paused table does not advance, even when asked to continue.
    client.post(base + "/continue")
    assert settle(client, gid)["error"] is None
    assert not _events(client, gid, "speech")
    assert client.post(base + "/pace", json={"pace": "active"}).is_success
    settle(client, gid)
    assert [e["author_seat_id"] for e in _events(client, gid, "speech")] == [seat]


def test_pausing_cancels_the_background_director(client):
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    TestProviderControl.latency(1500)
    game = _open(client, gm=True)
    base = f"{API}/games/{game['id']}"
    _wait(lambda: client.get(base).json()["working_phase"] == "preparing", "the advisory Director to start")
    assert client.post(base + "/pace", json={"pace": "paused"}).is_success
    _wait(lambda: client.get(base).json()["working_phase"] is None, "the Director to stop")
    time.sleep(1.7)
    assert client.get(base).json()["gm"]["director_brief"] == ""
    TestProviderControl.latency(0)
    assert client.post(base + "/pace", json={"pace": "active"}).is_success
    assert _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the brief") == "## Now\nOpening."


def test_drafts_and_working_frames_stream_clean_beats_and_phases(tmp_path, monkeypatch):
    with _server(tmp_path, monkeypatch) as client:
        game = _open(client)
        gid = game["id"]
        detail = settle(client, gid)
        gm = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
        with open_realtime(client) as rt:
            rt.subscribe("game", gid)
            assert client.post(f"{API}/games/{gid}/continue").is_success
            narration = rt.until(
                lambda m: (
                    m["type"] == "event" and m["event"] == "game.event" and m["data"]["payload"]["kind"] == "narration"
                )
            )["data"]["payload"]
            rt.until(
                lambda m: m["type"] == "event" and m["event"] == "game.working" and not m["data"]["payload"]["busy"]
            )
    committed = narration["detail"]["beats"]
    assert len(committed) == 2 and "///" not in narration["text"]
    assert narration["text"] == "\n\n".join(committed)
    drafts = [m["data"]["payload"] for m in rt.events("game.draft") if m["data"]["payload"]["seat_id"] == gm]
    assert len(drafts) > 2
    for draft in drafts:
        # A draft never shows a delimiter, and its beats only grow into the committed ones.
        assert "///" not in draft["text"] and draft["text"] == "\n\n".join(draft["beats"])
        *settled, current = draft["beats"] or [""]
        assert settled == committed[: len(settled)] and committed[len(settled)].startswith(current)
    assert drafts[-1]["beats"] == committed
    working = [m["data"]["payload"] for m in rt.events("game.working")]
    # The GM beat thinks, then narrates; judging the queue afterwards shows the GM thinking again.
    phases = [w["phase"] for w in working if w["busy"] and w["seat_id"] == gm]
    assert phases[:2] == ["thinking", "narrating"] and set(phases[2:]) <= {"thinking"}
    assert working[-1]["phase"] is None


def test_the_gm_desk_steers_the_director_and_persona_but_never_writes_the_brief(client):
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _, guest = _guest(client, game)

    def brief() -> str:
        view = client.get(base).json()
        return view["gm"]["director_brief"] if view["working_phase"] is None else ""

    assert _wait(brief, "the advisory opening brief") == "## Now\nOpening."
    persona = client.put(base + "/gm-persona", json={"persona": "Dry, brisk and fair."})
    assert persona.is_success and persona.json()["gm_persona"] == "Dry, brisk and fair."
    notes = client.put(base + "/gm-notes", json={"notes": "Mine.", "director_brief": "Hijacked."})
    assert notes.is_success
    assert (notes.json()["gm"]["notes"], notes.json()["gm"]["director_brief"]) == ("Mine.", "## Now\nOpening.")
    asked = client.post(base + "/director-requests", json={"instruction": "Plan the chase.", "client_key": "chase"})
    assert asked.is_success, asked.text
    _wait(lambda: brief() == "## Now\nPlan the chase.", "the requested refresh")
    # The seated player neither sees the backstage material nor drives it.
    seen = client.get(base, headers=guest).json()
    assert seen["gm"] is None and seen["gm_persona"] is None and seen["working_phase"] is None
    assert "Plan the chase." not in json.dumps(client.get(base + "/events?channel=private", headers=guest).json())
    assert client.post(base + "/director-requests", json={"instruction": "Spoil it."}, headers=guest).status_code == 403
    assert client.put(base + "/gm-persona", json={"persona": "Mine now."}, headers=guest).status_code == 403


def _open_as_player(client: TestClient, *, guest: bool = False, **body: Any) -> dict[str, Any]:
    """Open a game with the owner in the first player seat, an AI GM and optionally a seat left for a friend."""
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()["seats"]
    players = [s["entity_id"] for s in lobby if s["role"] == "player"]
    seats = [{"entity_id": players[0], "occupant": "me"}]
    if guest:
        seats.append({"entity_id": players[1], "occupant": "open"})
    opened = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats, **body})
    assert opened.status_code == 201, opened.text
    return opened.json()


def _record_system_prompts(*purposes: Purpose) -> dict[str, list[str]]:
    """Keep the offline replies for these purposes, recording the system prompt of every call."""
    prompts: dict[str, list[str]] = {purpose: [] for purpose in purposes}
    for purpose in purposes:
        reply = TestProviderControl.responder(purpose)
        assert reply is not None

        def record(messages, seed, purpose=purpose, reply=reply) -> str:
            prompts[purpose].append("\n".join(m.content for m in messages if m.role == "system"))
            return reply(messages, seed)

        TestProviderControl.register_responder(purpose, record)
    return prompts


def test_a_lobby_persona_is_stored_before_the_opening_director_and_gm_beat(client):
    prompts = _record_system_prompts(Purpose.gm_prep, Purpose.gm_turn)
    game = _open_as_player(client, gm_persona="  Dry, brisk and fair.  ")
    # The owner plays a character, so the view carries the persona but no GM desk.
    assert (game["gm_persona"], game["gm"]) == ("Dry, brisk and fair.", None)
    _wait(lambda: prompts[Purpose.gm_prep] and prompts[Purpose.gm_turn], "the opening Director run and GM beat")
    # The very first backstage and front-stage calls already speak with the chosen persona.
    for purpose in (Purpose.gm_prep, Purpose.gm_turn):
        assert "GM persona\nDry, brisk and fair.\n" in prompts[purpose][0]
    assert settle(client, game["id"])["gm_persona"] == "Dry, brisk and fair."


def test_a_seated_owner_tunes_the_gm_persona_without_seeing_the_gm_desk(client):
    game = _open_as_player(client, guest=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _, guest = _guest(client, game)
    mine = settle(client, gid)
    # The default voice reads as an empty persona.
    assert (mine["gm"], mine["gm_persona"]) == (None, "")
    saved = client.put(base + "/gm-persona", json={"persona": "Warm, wry and patient."})
    assert saved.is_success, saved.text
    assert (saved.json()["gm"], saved.json()["gm_persona"]) == (None, "Warm, wry and patient.")
    # The invited player sees neither the persona nor the desk and cannot change the persona.
    theirs = client.get(base, headers=guest).json()
    assert (theirs["gm"], theirs["gm_persona"]) == (None, None)
    assert client.put(base + "/gm-persona", json={"persona": "Mine now."}, headers=guest).status_code == 403
    assert client.get(base).json()["gm_persona"] == "Warm, wry and patient."
    cleared = client.put(base + "/gm-persona", json={"persona": "   "})
    assert cleared.is_success and cleared.json()["gm_persona"] == ""


def test_an_ai_gm_ending_reaches_the_players_story_feed_and_transcript(client):
    epilogue = "The fourth bell never rings.\n///\nDawn finds the chapel quiet, and the harbor sleeps."
    requests: list[str] = []

    def gm(messages, seed) -> str:
        """Give the floor to the human seat, then end the game once that player has spoken."""
        last = messages[-1].content
        requests.append(last)
        try:
            beat = json.loads(last)
        except ValueError:
            # A handoff's tool result: the beat closes with its narration.
            return "The rope burns through and the bell drops." if "game ends" in last else "The bell tolls once."
        if any(event["kind"] == "speech" for event in beat["events"]):
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "end", "outcome": epilogue}})
        human = [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"]
        return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "seats": human}})

    TestProviderControl.register_responder(Purpose.gm_turn, gm)
    game = _open(client, guest=0)
    gid = game["id"]
    assert settle(client, gid)["status"] == "active"
    _, guest = _guest(client, game)
    before = len(requests)
    spoke = client.post(f"{API}/games/{gid}/posts", json={"speech": "We ring it ourselves."}, headers=guest)
    assert spoke.is_success, spoke.text
    detail = settle(client, gid)
    # The closing turn is one end handoff and its narration: no completion-check retry asks for another handoff.
    assert (detail["status"], detail["error"], len(requests) - before) == ("ended", None, 2)
    assert (detail["pending_roll"], detail["pending_speakers"]) == (None, [])
    story = client.get(f"{API}/games/{gid}/events", headers=guest).json()["events"]
    # The closing scene is published first and the outcome after it. Both are narration events, which the story
    # feed renders, rather than a hidden system notice.
    scene, closing = story[-2:]
    assert (scene["kind"], scene["text"]) == ("narration", "The rope burns through and the bell drops.")
    assert closing["kind"] == "narration" and closing["detail"]["beats"] == [
        "The fourth bell never rings.",
        "Dawn finds the chapel quiet, and the harbor sleeps.",
    ]
    assert not [e for e in story if e["kind"] == "system" and "bell" in e["text"]]
    transcript = client.get(f"{API}/games/{gid}/transcript", headers=guest)
    assert transcript.status_code == 200 and transcript.text.rstrip().endswith(closing["text"])


def test_reveals_state_and_scene_presence_from_the_gm_desk(client):
    game = _open(client, gm=True, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    mine, guest = _guest(client, game)
    detail = client.get(base).json()
    gm = detail["my_seat_id"]
    other = next(s["id"] for s in detail["seats"] if s["role"] == "player" and s["id"] != mine["id"])
    present = {s["id"] for s in detail["seats"] if s["on_scene"]}
    public = client.post(base + "/reveals", json={"seats": [], "title": "Harbor chart", "text": "The coves."})
    assert public.status_code == 201, public.text
    assert public.json()["visibility"]["kind"] == "scene" and set(public.json()["visibility"]["seat_ids"]) == present
    private = client.post(base + "/reveals", json={"seats": [other], "title": "Ledger", "text": "Debts in red ink."})
    assert private.status_code == 201, private.text
    assert private.json()["visibility"]["kind"] == "seats"
    assert set(private.json()["visibility"]["seat_ids"]) == {gm, other}
    # A client still sending the retired single-seat field is rejected instead of revealing publicly.
    assert client.post(base + "/reveals", json={"seat_id": other, "text": "Debts."}).status_code == 400
    assert [e["detail"]["knowledge_title"] for e in _events(client, gid, "reveal", guest)] == ["Harbor chart"]
    lit = client.post(base + "/state", json={"seat_id": other, "key": "lantern", "value": "lit"})
    assert lit.is_success, lit.text
    sheet = next(s for s in lit.json()["gm"]["seats"] if s["seat_id"] == other)
    assert {i["key"]: i["value"] for i in sheet["state"]}["lantern"] == "lit"
    shared = client.post(base + "/state", json={"key": "alarm", "value": "ringing"})
    assert {i["key"]: i["value"] for i in shared.json()["gm"]["game_state"]} == {"alarm": "ringing"}
    cleared = client.post(base + "/state", json={"seat_id": other, "key": "lantern", "value": None})
    sheet = next(s for s in cleared.json()["gm"]["seats"] if s["seat_id"] == other)
    assert "lantern" not in {i["key"] for i in sheet["state"]}
    assert client.post(base + "/state", json={"seat_id": gm, "key": "lantern", "value": "lit"}).status_code == 400
    # The guest learns the shared alarm but nothing about another character's sheet.
    assert [e["detail"]["state"]["key"] for e in _events(client, gid, "state", guest)] == ["alarm"]
    left = client.post(base + "/scene", json={"remove_members": [other]})
    assert left.is_success, left.text
    assert {s["id"]: s["on_scene"] for s in left.json()["seats"]}[other] is False
    back = client.post(base + "/scene", json={"title": "Bell tower", "add_members": [other]})
    assert {s["id"]: s["on_scene"] for s in back.json()["seats"]}[other] is True
    # Presence changes alone add no scene heading.
    assert [e["text"] for e in _events(client, gid, "scene")] == ["Bell tower"]


def _story(client: TestClient, game_id: str, headers: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """The main-stage events that tell the queue's story, in order."""
    events = client.get(f"{API}/games/{game_id}/events", headers=headers or {}).json()["events"]
    return [e for e in events if e["kind"] in ("narration", "system", "roll", "speech")]


def test_an_ai_seats_check_is_rolled_and_adjudicated_in_the_same_kick(tmp_path, monkeypatch):
    beats: list[dict[str, Any]] = []

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        roller = beat["scene"]["on_scene"][0]["name"]
        if any(event["kind"] == "roll" for event in beat["events"]):
            return {"kind": "speak", "seats": [roller]}
        check = {"seat": roller, "formula": "1d20+2", "reason": "Force the hatch", "target": 12, "basis": "STR +2"}
        return {"kind": "roll", "rolls": [check]}

    with _server(tmp_path, monkeypatch, play={"max_ai_steps": 2}) as client:
        TestProviderControl.register_responder(Purpose.gm_turn, _scripted_gm(handoff, beats))
        gid = _open(client)["id"]
        detail = settle(client, gid)
        roller = next(s["id"] for s in detail["seats"] if s["role"] != "gm" and s["on_scene"])
        # One trigger carries the whole exchange: the GM asks, the worker rolls for the AI seat at the head of
        # the queue, and the roll earns the GM beat that adjudicates it. Nobody had to ask the table to continue.
        story = _story(client, gid)
        assert [e["kind"] for e in story] == ["narration", "system", "roll", "narration"]
        asked, rolled = story[1:3]
        assert asked["detail"]["mechanics"]["requested_roll"]["seat_id"] == roller
        assert (rolled["author_seat_id"], rolled["detail"]["roll"]["basis"]) == (roller, "STR +2")
        # The adjudicating beat reads the result; its own request is not replayed to it.
        assert len(beats) == 2 and [e["kind"] for e in beats[1]["events"]] == ["roll"]
        # Both GM beats were turns, so the turn cap ends the kick before the seat the GM then called on.
        assert (detail["pending_roll"], detail["pending_speakers"], detail["error"]) == (None, [roller], None)
        assert client.post(f"{API}/games/{gid}/continue").is_success
        settle(client, gid)
        assert [e["author_seat_id"] for e in _events(client, gid, "speech")] == [roller]


def test_two_players_roll_in_turn_before_the_gm_adjudicates_both(client):
    beats: list[dict[str, Any]] = []

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        humans = [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"]
        if any(event["kind"] == "roll" for event in beat["events"]):
            return {"kind": "speak", "seats": humans[:1]}
        check = {"formula": "1d20", "reason": "Brace against the swell", "target": 10, "basis": "No modifier applies."}
        return {"kind": "roll", "rolls": [check | {"seat": name} for name in humans]}

    TestProviderControl.register_responder(Purpose.gm_turn, _scripted_gm(handoff, beats))
    game = _open_as_player(client, guest=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    mine = settle(client, gid)["my_seat_id"]
    theirs, guest = _guest(client, game)
    headers = {mine: {}, theirs["id"]: guest}
    first, second = [e["detail"]["mechanics"]["requested_roll"]["seat_id"] for e in _events(client, gid, "system")]
    assert {first, second} == set(headers)
    # One beat asked both players. Every seat sees the roll at the head of the queue, and only its owner rolls.
    for viewer in headers.values():
        assert client.get(base, headers=viewer).json()["pending_roll"]["seat_id"] == first
    early = client.post(base + "/rolls", json={}, headers=headers[second])
    assert early.status_code == 400 and "Another action comes before" in early.text
    assert client.post(base + "/pass", headers=headers[first]).status_code == 400
    rolled = client.post(base + "/rolls", json={"client_key": "one"}, headers=headers[first])
    # The floor moves straight to the second roller: the GM is not woken between the two rolls.
    assert rolled.is_success and rolled.json()["pending_roll"]["seat_id"] == second
    retried = client.post(base + "/rolls", json={"client_key": "one"}, headers=headers[first])
    assert retried.is_success and retried.json()["pending_roll"]["seat_id"] == second
    waiting = settle(client, gid)
    assert (len(beats), len(_events(client, gid, "narration")), waiting["has_pending_work"]) == (1, 1, False)
    done = client.post(base + "/rolls", json={}, headers=headers[second])
    assert done.is_success and done.json()["pending_roll"] is None
    detail = settle(client, gid)
    # The last roll hands the floor back to the GM, who reads both results in one beat.
    assert len(beats) == 2 and len(_events(client, gid, "narration")) == 2
    results = [e for e in beats[1]["events"] if e["kind"] == "roll"]
    assert len(results) == 2
    assert [e["author_seat_id"] for e in _events(client, gid, "roll")] == [first, second]
    assert (detail["error"], detail["pending_roll"]) == (None, None)
    assert len(detail["pending_speakers"]) == 1 and detail["pending_speakers"][0] in headers


def test_a_player_next_in_line_waits_for_the_judgment_the_previous_speaker_owes(client):
    beats: list[dict[str, Any]] = []
    seat_turn = TestProviderControl.responder(Purpose.seat_turn)
    assert seat_turn is not None
    slowed: list[bool] = []

    def slow_the_next_call(messages, seed) -> str:
        if not slowed:
            # The judgment is the model call that follows this seat's turn; keep it in flight long enough to see,
            # with room for the three requests below on a loaded machine.
            slowed.append(True)
            TestProviderControl.latency(3000)
        return seat_turn(messages, seed)

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        on_scene = beat["scene"]["on_scene"]
        human = next(s["name"] for s in on_scene if s["controller"] == "human")
        if len(beats) != 2:
            return {"kind": "speak", "seats": [human]}
        return {"kind": "speak", "seats": [next(s["name"] for s in on_scene if s["controller"] == "ai"), human]}

    TestProviderControl.register_responder(Purpose.gm_turn, _scripted_gm(handoff, beats))
    TestProviderControl.register_responder(Purpose.seat_turn, slow_the_next_call)
    game = _open(client, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    settle(client, gid)
    mine, guest = _guest(client, game)
    assert client.post(base + "/posts", json={"speech": "I take the stairs."}, headers=guest).is_success
    # The second beat calls on an AI seat and then on the player; the AI seat speaks while the player waits.
    _wait(lambda: len(_events(client, gid, "speech", guest)) == 2, "the AI seat ahead of the player")
    judging = client.get(base, headers=guest).json()
    # Until the judge rules, nobody holds the floor: the table shows no speaker and turns the player away.
    assert (judging["busy"], judging["pending_speakers"]) == (True, [])
    for attempt in (
        lambda: client.post(base + "/posts", json={"speech": "Me next."}, headers=guest),
        lambda: client.post(base + "/pass", headers=guest),
    ):
        refused = attempt()
        assert (refused.status_code, refused.json()["code"]) == (409, "E_NOT_YOUR_TURN")
    TestProviderControl.latency(0)
    ruled = settle(client, gid, guest)
    assert ruled["pending_speakers"] == [mine["id"]] and _purposes(gid).count(Purpose.channel_judge) == 1
    assert len(_events(client, gid, "speech", guest)) == 2
    assert client.post(base + "/posts", json={"speech": "Now I follow."}, headers=guest).is_success
    assert settle(client, gid, guest)["error"] is None
    assert len(beats) == 3


def test_a_players_turn_is_judged_before_the_next_player_holds_the_floor(client):
    beats: list[dict[str, Any]] = []
    rulings = iter(
        [
            {"decision": "gm_intervene", "reason": "The lever changes the room."},
            {"decision": "continue_queue", "reason": "They are only talking."},
        ]
    )

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        return {"kind": "speak", "seats": [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"]}

    TestProviderControl.register_responder(Purpose.gm_turn, _scripted_gm(handoff, beats))
    TestProviderControl.register_responder(Purpose.channel_judge, lambda messages, seed: json.dumps(next(rulings)))
    game = _open_as_player(client, guest=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    opened = settle(client, gid)
    theirs, guest = _guest(client, game)
    headers = {opened["my_seat_id"]: {}, theirs["id"]: guest}
    first, second = opened["pending_speakers"]
    assert {first, second} == set(headers)
    names = {s["id"]: s["name"] for s in opened["seats"]}
    # Both speakers are human, so no AI turn runs between them: the first player's post itself sets off the judgment.
    assert client.post(base + "/posts", json={"speech": "I pull the lever."}, headers=headers[first]).is_success
    held = settle(client, gid)
    # The judge stepped in: in the same kick the GM read who was suspended, answered and dealt the floor again.
    assert (len(beats), _purposes(gid).count(Purpose.channel_judge)) == (2, 1)
    assert (beats[1]["paused_queue"], beats[1]["judge_reason"]) == ([names[second]], "The lever changes the room.")
    assert held["pending_speakers"] == [first, second]
    assert client.post(base + "/posts", json={"speech": "I wait."}, headers=headers[first]).is_success
    passed_on = settle(client, gid, headers[second])
    # This time the judge let the queue continue: the second player holds the floor and the GM was not woken.
    assert (len(beats), _purposes(gid).count(Purpose.channel_judge)) == (2, 2)
    assert passed_on["pending_speakers"] == [second]
    assert client.post(base + "/posts", json={"speech": "Then I follow."}, headers=headers[second]).is_success
    done = settle(client, gid)
    # Nobody waited behind the last speaker, so the GM answers without another judgment.
    assert (len(beats), _purposes(gid).count(Purpose.channel_judge)) == (3, 2)
    assert (done["error"], done["pending_speakers"]) == (None, [first, second])


def test_a_human_gm_runs_calls_and_rolls_on_the_same_queue(client):
    game = _open(client, gm=True, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    mine, guest = _guest(client, game)
    ai = next(s["id"] for s in game["seats"] if s["role"] == "player" and s["id"] != mine["id"])
    assert client.post(base + "/call", json={"seat_ids": [mine["id"]]}).is_success
    check = {"formula": "1d20", "reason": "Hold the line"}
    assert client.post(base + "/roll-requests", json=check | {"seat_id": mine["id"]}).is_success
    queued = client.post(base + "/roll-requests", json=check | {"seat_id": ai, "client_key": "ai"})
    assert queued.is_success
    # Rolls are owed in request order ahead of the queued speaker, whoever controls the rolling seat.
    assert (queued.json()["pending_roll"]["seat_id"], queued.json()["pending_speakers"]) == (mine["id"], [mine["id"]])
    assert client.post(base + "/posts", json={"speech": "Too early."}, headers=guest).status_code == 400
    assert client.post(base + "/rolls", json={}, headers=guest).is_success
    # The worker rolls for the AI seat once it reaches the head; the human GM is never asked to continue for it.
    detail = settle(client, gid)
    assert (detail["pending_roll"], detail["pending_speakers"]) == (None, [mine["id"]])
    assert [e["author_seat_id"] for e in _events(client, gid, "roll")] == [mine["id"], ai]
    # Withdrawing a request removes the roll at the front and leaves the speakers queued.
    assert client.post(base + "/roll-requests", json=check | {"seat_id": mine["id"]}).is_success
    withdrawn = client.delete(base + "/roll-requests")
    assert withdrawn.is_success
    assert (withdrawn.json()["pending_roll"], withdrawn.json()["pending_speakers"]) == (None, [mine["id"]])
    assert client.post(base + "/posts", json={"speech": "We hold."}, headers=guest).is_success
    # No judge runs at a human GM's table, and the GM sentinel simply waits for the human GM.
    idle = settle(client, gid)
    assert (idle["pending_speakers"], idle["has_pending_work"], idle["error"]) == ([], False, None)
    assert Purpose.channel_judge not in _purposes(gid)
    ended = client.post(base + "/end")
    assert ended.is_success and ended.json()["status"] == "ended"
    assert (ended.json()["pending_roll"], ended.json()["pending_speakers"]) == (None, [])
