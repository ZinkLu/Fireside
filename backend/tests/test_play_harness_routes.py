"""Server contracts of the play harness: per-kick step guards, pause cancellation, drafts, phases and GM controls."""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fireside_ioc import BaseService
from fireside_agents.config import AgentRoleConfig
from fireside_bootstrap.bindings import SERVICE_PACKAGES, register_services
from fireside_bootstrap.config import load_settings
from fireside_llm._pai import MeteredModel
from fireside_llm.testing import TestProviderControl
from fireside_models.ids import GameId, SeatId
from fireside_models.llm import Purpose
from fireside_models.play import Occupant, OccupantKind, Seat, SeatRole, StepKind
from fireside_play import offline
from fireside_play.service.director import DirectorService, DirectorTrigger
from fireside_play.service.replays import ReplayService
from fireside_samples.play import load_play_sample
from fireside_server.app import create_app
from fireside_server.game_room import MaxAiSteps, MaxNarratorBeats, StepGuards, step_guards
from fireside_server.table_status import public_audience
from fireside_store.orm.session import close_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_authoring.markdown.module import parse_module_files
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.test import TestModel

from tests.conftest import open_realtime, settle
from tests.support import public_output
from tests.support.jev import DECISION_LANE, jev, llm_floor

API = "/api/v1"
SAMPLE = "sunken-belfry"
#: The bundled adventure whose cast has seated NPCs, which start off scene.
NPC_SAMPLE = "spring-pavilion"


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
    settings = {
        "model": "test",
        "llm": DECISION_LANE,
        "server": {"realtime": {"heartbeat_s": 0.2, "draft_interval_s": 0}},
        **overrides,
    }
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
            # The handoff's tool result: the beat closes with its narration, in the tag the table reads.
            return public_output.narration(narration)
        beats.append(beat)
        return json.dumps({"tool_name": "handoff", "arguments": handoff(beat)})

    return reply


def _acting_gm(
    plan: Callable[[dict[str, Any], int], list[dict[str, Any]]],
    beats: list[dict[str, Any]],
    results: list[str] | None = None,
    narration: str = "Snow.",
) -> Callable[[Any, int], str]:
    """An offline GM that answers beat number N with the tool calls `plan(beat, N)` lists and then narrates.

    `beats` records what it read at the start of each beat and `results` what each tool call answered.
    """
    calls: list[dict[str, Any]] = []

    def reply(messages, seed) -> str:
        try:
            beat = json.loads(messages[-1].content)
        except ValueError:
            beat = None
        if isinstance(beat, dict):
            beats.append(beat)
            calls[:] = plan(beat, len(beats) - 1)
        elif results is not None:
            # Anything else is the result of this beat's previous tool call.
            results.append(messages[-1].content)
        return json.dumps(calls.pop(0)) if calls else public_output.narration(narration)

    return reply


def _tool(tool: str, /, **arguments: Any) -> dict[str, Any]:
    return {"tool_name": tool, "arguments": arguments}


def _open_with_npcs(client: TestClient, *, played: bool) -> dict[str, Any]:
    """Open the adventure with seated NPCs under an AI GM: the owner plays the first player character, or nobody."""
    version = client.post(f"{API}/play/samples/{NPC_SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()["seats"]
    first = next(s["entity_id"] for s in lobby if s["role"] == "player")
    seats = [
        {"entity_id": s["entity_id"], "occupant": "me" if played and s["entity_id"] == first else "ai"} for s in lobby
    ]
    opened = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats})
    assert opened.status_code == 201, opened.text
    return opened.json()


def _turns(game_id: str, since: int = 0) -> list[str]:
    """The AI turns served for this game after the first `since` model calls, in order. A GM beat or a seat turn is
    one run of model calls by one seat, however many tool calls it took; within one kick the tests alternate the two,
    so no two beats run together."""
    turns: list[tuple[str, str]] = []
    for call in TestProviderControl.history()[since:]:
        actor = (call["purpose"], call["seat_id"])
        if call["game_id"] == game_id and actor[0] in (Purpose.gm_turn, Purpose.seat_turn) and turns[-1:] != [actor]:
            turns.append(actor)
    return [purpose for purpose, _ in turns]


def _npc_round_trip(beat: dict[str, Any], number: int) -> list[dict[str, Any]]:
    """Open on the player; once they have spoken, bring a seated NPC in to answer and then return to the player."""
    scene = beat["scene"]
    player = next(s["name"] for s in scene["on_scene"] if s["controller"] == "human")
    if number % 2 == 0:
        return [_tool("handoff", kind="speak", speakers=[player])]
    npc = next(s["name"] for s in scene["on_scene"] + scene["off_scene"] if s["role"] == "npc")
    return [_tool("update_scene", add_members=[npc]), _tool("handoff", kind="speak", speakers=[npc])]


def _seat(name: str, role: SeatRole, controller: OccupantKind, *, on_scene: bool = True) -> Seat:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return Seat(
        id=SeatId(f"seat_{name}"),
        game_id=GameId("game_guards"),
        role=role,
        name=name,
        occupant=Occupant(kind=controller),
        on_scene=on_scene,
        created_at=now,
        updated_at=now,
    )


def _allowed(guards: StepGuards, kinds: str) -> str:
    """Feed the steps to the guards the way the worker does and return the ones that ran before a refusal."""
    names: dict[str, StepKind] = {"g": "gm", "s": "seat", "r": "roll", "j": "judge", "v": "voice"}
    ran = ""
    for kind in kinds:
        if not guards.allows(names[kind]):
            break
        guards.record(names[kind])
        ran += kind
    return ran


def test_step_guards_cap_ai_turns_at_every_table_and_gm_beats_only_where_nobody_plays():
    gm, ai_gm = _seat("gm", "gm", "human"), _seat("gm", "gm", "ai")
    mara, quinn = _seat("mara", "player", "human"), _seat("quinn", "player", "ai")
    oren, played_npc = _seat("oren", "npc", "ai", on_scene=False), _seat("oren", "npc", "human", on_scene=False)
    # A human-controlled character seat, a player or an NPC, claimed or still open, makes it a played table.
    for table in ([ai_gm, mara, quinn, oren], [ai_gm, quinn, played_npc], [gm, mara, quinn]):
        (cap,) = step_guards(4, table).guards
        assert isinstance(cap, MaxAiSteps) and cap.limit == 4
    # Nobody plays a character: whoever runs the GM seat, the table also stops after one GM beat.
    for table in ([ai_gm, quinn, oren], [gm, quinn, oren], [ai_gm]):
        cap, beats = step_guards(4, table).guards
        assert isinstance(cap, MaxAiSteps) and cap.limit == 4
        assert isinstance(beats, MaxNarratorBeats) and beats.limit == 1

    played_table = [ai_gm, mara, oren]
    played = step_guards(4, played_table)
    # GM beats and seat turns alternate freely until the cap; rolls and judgments are neither counted nor held back.
    assert _allowed(played, "gsjgrgsg") == "gsjgrg"
    assert _allowed(played, "rjrj") == "rjrj" and not played.allows("gm") and not played.allows("seat")
    played = step_guards(4, played_table)
    assert _allowed(played, "ggggg") == "gggg"
    # Queued voices can finish even when the cap has been reached.
    played = step_guards(4, played_table)
    assert _allowed(played, "gvjsvgsvg") == "gvjsvgsv" and played.allows("voice")

    spectated_table = [ai_gm, quinn, oren]
    spectated = step_guards(6, spectated_table)
    # One GM beat, then seats only; a roll resolved for an AI seat earns the beat that adjudicates it, once.
    assert _allowed(spectated, "gsjsg") == "gsjs"
    assert _allowed(spectated, "rgg") == "rg"
    spectated = step_guards(6, spectated_table)
    assert _allowed(spectated, "sgrgsg") == "sgrgs"
    # The step cap still bounds the chain a roll extends.
    spectated = step_guards(6, spectated_table)
    assert _allowed(spectated, "grgrgrgrgrgrg") == "grgrgrgrgrgr"
    assert not spectated.allows("seat")
    spectated = step_guards(6, spectated_table)
    assert _allowed(spectated, "gs") == "gs"
    # Voiced lines belong to the beat that named them: they spend neither budget.
    spectated = step_guards(6, spectated_table)
    assert _allowed(spectated, "gvsvg") == "gvsv"
    spectated = step_guards(6, spectated_table)
    assert _allowed(spectated, "gvvvvvv") == "gvvvvvv"


def test_a_working_actor_is_announced_only_to_the_seats_that_know_it():
    gm, mara = _seat("gm", "gm", "ai"), _seat("mara", "player", "human")
    quinn, oren = _seat("quinn", "player", "ai", on_scene=False), _seat("oren", "npc", "ai", on_scene=False)
    seats = [gm, mara, quinn, oren]
    everyone = {s.id for s in seats}
    assert public_audience(seats, gm) == everyone
    assert public_audience(seats, mara) == {gm.id, mara.id}
    # A seated NPC that has not entered, like an away player, is working in secret: nobody else is told.
    assert public_audience(seats, oren) == set()
    assert public_audience(seats, quinn) == set()
    entered = oren.model_copy(update={"on_scene": True})
    assert public_audience([gm, mara, quinn, entered], entered) == {gm.id, mara.id, entered.id}
    assert public_audience(seats, None) == set()


def test_a_played_table_runs_gm_then_seated_npc_then_gm_in_one_kick_until_the_player_holds_the_floor(client):
    beats: list[dict[str, Any]] = []
    TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(_npc_round_trip, beats))
    gid = _open_with_npcs(client, played=True)["id"]
    base = f"{API}/games/{gid}"
    opened = settle(client, gid)
    mine = opened["my_seat_id"]
    # The opening beat stops at the player, with every seated NPC still off scene and unknown to them.
    assert (_turns(gid), opened["pending_speakers"]) == ([Purpose.gm_turn], [mine])
    assert not [s for s in opened["seats"] if s["role"] == "npc"]
    served = len(TestProviderControl.history())
    assert client.post(base + "/posts", json={"speech": "Is anyone keeping this inn?"}).is_success
    detail = settle(client, gid)
    # One trigger, the player's own line, carried the whole exchange: the GM brought a seated NPC in and gave it
    # the floor, the NPC's own controller answered, and the GM took the next beat and returned to the player.
    assert _turns(gid, served) == [Purpose.gm_turn, Purpose.seat_turn, Purpose.gm_turn]
    assert len(beats) == 3
    assert (detail["error"], detail["busy"], detail["pending_speakers"]) == (None, False, [mine])
    (npc,) = [s for s in detail["seats"] if s["role"] == "npc"]
    assert npc["occupant_kind"] == "ai" and npc["name"] == beats[1]["scene"]["off_scene"][0]["name"]
    story = [(e["kind"], e["author_seat_id"]) for e in _story(client, gid)]
    gm = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
    assert story == [
        ("narration", gm),
        ("speech", mine),
        ("narration", gm),
        ("speech", npc["id"]),
        ("narration", gm),
    ]
    # The NPC spoke as itself: no line was published under a speaker label by the GM.
    assert not [e for e in _events(client, gid, "speech") if e["detail"].get("voice")]
    # The beat after the NPC read its answer, an action and a line, and saw it on scene.
    assert [e["kind"] for e in beats[2]["events"]] == ["action", "speech"]
    assert npc["name"] in [s["name"] for s in beats[2]["scene"]["on_scene"]]


def test_the_ai_step_cap_ends_a_played_tables_kick_cleanly_and_continue_resumes_it(tmp_path, monkeypatch):
    beats: list[dict[str, Any]] = []
    with _server(tmp_path, monkeypatch, play={"max_ai_steps": 2}) as client:
        TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(_npc_round_trip, beats))
        gid = _open_with_npcs(client, played=True)["id"]
        base = f"{API}/games/{gid}"
        mine = settle(client, gid)["my_seat_id"]
        served = len(TestProviderControl.history())
        assert client.post(base + "/posts", json={"speech": "Is anyone keeping this inn?"}).is_success
        capped = settle(client, gid)
        # The GM beat and the NPC's turn spend the two AI turns; the kick ends between turns, with the floor back at
        # the GM, nothing half done and no error. The player cannot speak yet: with no speaker queued ahead of an
        # AI GM, their table offers to continue.
        assert (_turns(gid, served), len(beats)) == ([Purpose.gm_turn, Purpose.seat_turn], 2)
        assert (capped["error"], capped["busy"], capped["pending_speakers"]) == (None, False, [])
        assert len(_events(client, gid, "speech")) == 2 and len(_events(client, gid, "narration")) == 2
        refused = client.post(base + "/posts", json={"speech": "Hello?"})
        assert refused.status_code == 400 and "Wait until the GM gives this seat the floor" in refused.text
        assert client.post(base + "/continue").is_success
        resumed = settle(client, gid)
        assert (_turns(gid, served), len(beats)) == ([Purpose.gm_turn, Purpose.seat_turn, Purpose.gm_turn], 3)
        assert (resumed["error"], resumed["pending_speakers"]) == (None, [mine])


def test_an_unseated_guard_refused_as_a_scene_member_is_voiced_as_an_extra_with_its_portrait(client):
    # The recorded live call: the GM put the unseated house guard of the bundled adventure into add_members.
    content = parse_module_files(load_play_sample(NPC_SAMPLE).files).content
    guard = next(doc.name for doc in content.entities if doc.avatar_ref == "assets/C10-zhao-si.png")
    beats: list[dict[str, Any]] = []
    results: list[str] = []

    def plan(beat: dict[str, Any], number: int) -> list[dict[str, Any]]:
        player = next(s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human")
        return [
            _tool("update_scene", add_members=[guard]),
            _tool("handoff", kind="speak", speakers=[guard, player]),
        ]

    TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(plan, beats, results))
    gid = _open_with_npcs(client, played=True)["id"]
    detail = settle(client, gid)
    refusal, handed = results
    # The refusal names the actual category and the way that fits it, and the very next call recovers.
    assert f"{guard} is an unseated extra, not a seated character: it has no seat" in refusal
    assert "name it in a speak handoff" in refusal and "act_as" not in refusal
    assert f"{guard}, " in handed and "will take the floor" in handed and "You voice" in handed
    # The GM's beat named the guard ahead of the player; the worker voiced it and the player now holds the floor.
    assert (detail["error"], detail["pending_speakers"]) == (None, [detail["my_seat_id"]])
    assert _purposes(gid).count(Purpose.gm_voice) == 1
    # Nobody entered the scene; the guard spoke through the GM after its narration, under its own name and portrait.
    assert guard not in [s["name"] for s in detail["seats"]]
    gm = next(s["id"] for s in detail["seats"] if s["role"] == "gm")
    events = client.get(f"{API}/games/{gid}/events").json()["events"]
    story = [e for e in events if e["kind"] in ("narration", "speech", "action")]
    assert [e["kind"] for e in story] == ["narration", "action", "speech"]
    for line in story[1:]:
        assert (line["author_seat_id"], line["detail"]["voice"]) == (gm, guard)
        assert line["detail"]["doc"] in detail["images"]


def test_a_voiced_figure_streams_drafts_that_name_it_and_its_portrait(tmp_path, monkeypatch):
    content = parse_module_files(load_play_sample(NPC_SAMPLE).files).content
    guard = next(doc.name for doc in content.entities if doc.avatar_ref == "assets/C10-zhao-si.png")

    def plan(beat: dict[str, Any], number: int) -> list[dict[str, Any]]:
        player = next(s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human")
        return [_tool("handoff", kind="speak", speakers=[guard, player] if number else [player])]

    with _server(tmp_path, monkeypatch) as client:
        TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(plan, []))
        TestProviderControl.register_responder(
            Purpose.gm_voice, lambda messages, seed: "<speech>Halt.\n\nWho goes there?</speech>"
        )
        gid = _open_with_npcs(client, played=True)["id"]
        gm = next(s["id"] for s in settle(client, gid)["seats"] if s["role"] == "gm")
        with open_realtime(client) as rt:
            rt.subscribe("game", gid)
            assert client.post(f"{API}/games/{gid}/posts", json={"speech": "Open the gate."}).is_success
            spoken = rt.until(
                lambda m: (
                    m["type"] == "event"
                    and m["event"] == "game.event"
                    and m["data"]["payload"]["detail"].get("voice") == guard
                )
            )["data"]["payload"]
            rt.until(
                lambda m: m["type"] == "event" and m["event"] == "game.working" and not m["data"]["payload"]["busy"]
            )
    assert (spoken["author_seat_id"], spoken["kind"], spoken["text"]) == (gm, "speech", "Halt.\n\nWho goes there?")
    drafts = [m["data"]["payload"] for m in rt.events("game.draft")]
    # The GM's own narration draft keeps the plain frame; the voiced line's draft names the figure and its portrait.
    assert {tuple(sorted(draft)) for draft in drafts if draft["field"] == "narration"} == {("field", "seat_id", "text")}
    voiced = [draft for draft in drafts if "voice" in draft]
    assert voiced and all("Halt.".startswith(draft["text"]) for draft in voiced) and voiced[-1]["text"] == "Halt."
    assert {(d["seat_id"], d["field"], d["voice"], d["doc"]) for d in voiced} == {
        (gm, "speech", guard, spoken["detail"]["doc"])
    }
    assert spoken["detail"]["doc"]


def _one_seat_per_beat(beat: dict[str, Any], number: int) -> list[dict[str, Any]]:
    return [_tool("handoff", kind="speak", speakers=[beat["scene"]["on_scene"][0]["name"]])]


def test_an_all_ai_table_stops_after_one_gm_beat_per_kick(client):
    beats: list[dict[str, Any]] = []
    TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(_one_seat_per_beat, beats))
    gid = _open_with_npcs(client, played=False)["id"]
    detail = settle(client, gid)
    # With six AI turns allowed, it is the GM beat limit that ends the kick: one beat, the seat it called on, and
    # the floor waits at the GM until someone asks the table to continue.
    assert client.container.config.play.max_ai_steps == 6
    assert _turns(gid) == [Purpose.gm_turn, Purpose.seat_turn]
    assert (detail["error"], detail["pending_speakers"], detail["has_pending_work"]) == (None, [], True)
    assert client.post(f"{API}/games/{gid}/continue").is_success
    settle(client, gid)
    assert _turns(gid) == [Purpose.gm_turn, Purpose.seat_turn] * 2
    assert (len(_events(client, gid, "narration")), len(_events(client, gid, "speech"))) == (2, 2)


def test_an_all_ai_table_voices_the_figures_its_one_beat_named_before_the_floor_returns(client):
    def plan(beat: dict[str, Any], number: int) -> list[dict[str, Any]]:
        first = beat["scene"]["on_scene"][0]["name"]
        return [_tool("handoff", kind="speak", speakers=["the porter", first, "the porter's dog"])]

    TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(plan, []))
    gid = _open_with_npcs(client, played=False)["id"]
    detail = settle(client, gid)
    turns = (Purpose.gm_turn, Purpose.gm_voice, Purpose.seat_turn, Purpose.channel_judge)
    served = [call["purpose"] for call in TestProviderControl.history() if call["game_id"] == gid]
    played = [p for i, p in enumerate(served) if p in turns and (i == 0 or served[i - 1] != p)]
    # The voices belong to the beat that named them: the kick plays the whole handoff, judging the seat's line
    # because a figure still waited behind it, and only then stops at the GM as every all-AI kick does.
    assert played == [Purpose.gm_turn, Purpose.gm_voice, Purpose.seat_turn, Purpose.channel_judge, Purpose.gm_voice]
    assert (detail["error"], detail["pending_speakers"], detail["has_pending_work"]) == (None, [], True)
    voiced = [e["detail"]["voice"] for e in _events(client, gid, "speech") if e["detail"].get("voice")]
    assert voiced == ["the porter", "the porter's dog"]


@pytest.mark.parametrize("rekick", [False, True])
def test_a_trigger_that_arrives_during_a_kick_resets_every_step_guard(tmp_path, monkeypatch, rekick):
    beats: list[dict[str, Any]] = []
    seat_turn = TestProviderControl.responder(Purpose.seat_turn)
    assert seat_turn is not None
    # Two AI turns per kick at an all-AI table: after one GM beat and one seat turn both guards refuse the next beat.
    with _server(tmp_path, monkeypatch, play={"max_ai_steps": 2}) as client:
        rooms = client.app.state.container.rooms
        triggered: list[str] = []

        def speak_and_trigger(messages, seed) -> str:
            if rekick and not triggered:
                # A new trigger, such as a request to continue, lands while this seat's turn is still in flight.
                triggered.append(gid)
                rooms.kick(gid)
            return seat_turn(messages, seed)

        TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(_one_seat_per_beat, beats))
        TestProviderControl.register_responder(Purpose.seat_turn, speak_and_trigger)
        gid = _open_with_npcs(client, played=False)["id"]
        detail = settle(client, gid)
        assert detail["error"] is None
        # The coalesced trigger starts a fresh round inside the running kick: the step cap and the GM beat limit
        # both start over, so exactly one more GM beat and one more seat turn follow, and then it stops again.
        rounds = 2 if rekick else 1
        assert _turns(gid) == [Purpose.gm_turn, Purpose.seat_turn] * rounds
        assert (len(_events(client, gid, "narration")), len(_events(client, gid, "speech"))) == (rounds, rounds)
        assert (detail["pending_speakers"], detail["has_pending_work"]) == ([], True)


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


def test_a_director_request_made_during_a_director_run_is_served_right_after_it(client, monkeypatch):
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    rooms = client.container.rooms
    asked: list[str] = []
    run = DirectorService.run

    async def ask_meanwhile(self: DirectorService, game_id: GameId, trigger: DirectorTrigger) -> None:
        if not asked:
            # The GM desk asks for guidance while the opening run is in flight; the committed request wakes the
            # Director lane, which serves it once this run ends.
            asked.append(trigger.reason)
            async with transaction_scope():
                await self.table_service.request_director(game_id, "Plan the chase.")
            assert rooms.working_phase(game_id) == "preparing"
        await run(self, game_id, trigger)

    monkeypatch.setattr(DirectorService, "run", ask_meanwhile)
    gid = _open(client, gm=True)["id"]
    base = f"{API}/games/{gid}"

    def prepared() -> bool:
        view = client.get(base).json()
        return bool(view["gm"]["director_brief"]) and view["working_phase"] is None

    _wait(prepared, "the Director to finish")
    # A view reads the brief before it samples the worker, so the brief is read again once the table is idle.
    # The request is served as soon as the opening run ends, with nothing happening on the main stage.
    assert client.get(base).json()["gm"]["director_brief"] == "## Now\nPlan the chase."
    assert asked == ["open"]
    assert _purposes(gid) == [Purpose.gm_prep, Purpose.gm_prep]
    assert not _events(client, gid, "narration") and not _events(client, gid, "speech")


def test_finished_background_work_leaves_its_lane_and_compaction_is_billed_as_compact(client):
    rooms = client.container.rooms
    # One long GM beat crosses a low compaction trigger, and a short verbatim tail leaves something to summarize.
    client.container.config.agents.roles["gm"] = AgentRoleConfig(compact_trigger_tokens=1000, compact_keep_messages=2)
    long_beat = "The bell tolls over the drowned nave. " * 150
    TestProviderControl.register_responder(Purpose.gm_turn, _acting_gm(_one_seat_per_beat, [], narration=long_beat))
    gid = _open(client)["id"]
    settle(client, gid)
    _wait(lambda: Purpose.compact in _purposes(gid), "the GM session to compact")
    _wait(lambda: (room := rooms.get(gid)) is not None and room.idle, "every finished task to leave its lane")
    traces = client.get(f"{API}/games/{gid}/agent-traces").json()
    compactions = [t for t in traces if t["purpose"] == "compact"]
    assert [(t["role"], t["outcome"]) for t in compactions] == [("gm", "ok")]
    usage = client.get(f"{API}/usage", params={"game": gid}).json()
    calls = {p["purpose"]: p["calls"] for p in usage["by_purpose"]}
    # The compaction has its own line; the GM's line counts its beats alone.
    assert calls["compact"] == 1 and calls["gm_turn"] == len(_events(client, gid, "narration")) == 1


def test_drafts_stream_only_the_first_beat_of_each_ai_turn_and_working_frames_follow_phases(tmp_path, monkeypatch):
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
    # The event stores clean Markdown and no beats; readers split it at blank lines.
    assert "beats" not in narration["detail"]
    first, _ = narration["text"].split("\n\n")
    drafts = [m["data"]["payload"] for m in rt.events("game.draft")]
    assert all(set(draft) == {"seat_id", "field", "text"} for draft in drafts)
    narrated = [draft for draft in drafts if draft["seat_id"] == gm]
    # The GM's draft grows through its first beat and stops there; the second beat arrives only as the event.
    assert len(narrated) >= 2 and {draft["field"] for draft in narrated} == {"narration"}
    assert all(first.startswith(draft["text"]) for draft in narrated) and narrated[-1]["text"] == first
    # An AI seat's draft is the first beat of its first block, without a tag.
    acted = [draft for draft in drafts if draft["seat_id"] != gm]
    assert acted and {draft["field"] for draft in acted} == {"action"}
    assert all("Raises the lantern toward the passage.".startswith(draft["text"]) for draft in acted)
    assert acted[-1]["text"] == "Raises the lantern toward the passage."
    working = [m["data"]["payload"] for m in rt.events("game.working")]
    # The GM beat thinks, then narrates; judging the queue afterwards shows the GM thinking again.
    phases = [w["phase"] for w in working if w["busy"] and w["seat_id"] == gm]
    assert phases[:2] == ["thinking", "narrating"] and set(phases[2:]) <= {"thinking"}
    assert working[-1]["phase"] is None


def test_repeated_public_parts_neither_restart_the_draft_nor_duplicate_events(tmp_path, monkeypatch):
    line = "<action>Steps aside.</action><speech>After you.</speech>"
    # TestModel streams each TextPart separately, one word at a time.
    response = ModelResponse(parts=[TextPart(line + " Private note."), TextPart("Thinking. " + line)])
    model = TestModel()
    monkeypatch.setattr(model, "_request", lambda *_: response)
    with _server(tmp_path, monkeypatch) as client:
        game = _open(client, gm=True)
        gid = game["id"]
        base = f"{API}/games/{gid}"
        seat = next(s["id"] for s in game["seats"] if s["role"] == "player")
        container = client.app.state.container
        _wait(lambda: (room := container.rooms.get(gid)) is not None and room.idle, "the opening brief")
        monkeypatch.setattr(container.gateway.models, "model", lambda spec: MeteredModel(model))
        with open_realtime(client) as rt:
            rt.subscribe("game", gid)
            assert client.post(base + "/call", json={"seat_ids": [seat]}).is_success
            rt.until(
                lambda m: m["type"] == "event" and m["event"] == "game.working" and not m["data"]["payload"]["busy"]
            )
        events = client.get(base + "/events").json()["events"]
    drafts = [m["data"]["payload"] for m in rt.events("game.draft")]
    assert [(d["field"], d["text"]) for d in drafts] == [("action", "Steps"), ("action", "Steps aside.")]
    assert [(e["kind"], e["text"]) for e in events if e["author_seat_id"] == seat] == [
        ("action", "Steps aside."),
        ("speech", "After you."),
    ]


def test_the_gm_desk_steers_the_director_but_never_writes_the_brief(client):
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _, guest = _guest(client, game)

    def brief() -> str:
        view = client.get(base).json()
        return view["gm"]["director_brief"] if view["working_phase"] is None else ""

    assert _wait(brief, "the advisory opening brief") == "## Now\nOpening."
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
        assert "<gm_persona>\nDry, brisk and fair.\n</gm_persona>" in prompts[purpose][0]
    assert settle(client, game["id"])["gm_persona"] == "Dry, brisk and fair."


def test_a_seated_owner_reads_the_lobby_persona_that_nobody_changes_mid_game(client):
    game = _open_as_player(client, guest=True, gm_persona="Warm, wry and patient.")
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _, guest = _guest(client, game)
    mine = settle(client, gid)
    assert (mine["gm"], mine["gm_persona"]) == (None, "Warm, wry and patient.")
    # The invited player sees neither the persona nor the desk.
    theirs = client.get(base, headers=guest).json()
    assert (theirs["gm"], theirs["gm_persona"]) == (None, None)
    # The route that changed the persona mid-game is gone, for the owner and anyone else.
    for headers in ({}, guest):
        refused = client.put(base + "/gm-persona", json={"persona": "Mine now."}, headers=headers)
        assert (refused.status_code, refused.json()["code"]) == (404, "E_NOT_FOUND")
    assert client.get(base).json()["gm_persona"] == "Warm, wry and patient."
    # A game opened without a persona keeps the default voice, which reads as an empty persona.
    default = _open_as_player(client)
    assert (default["gm"], default["gm_persona"]) == (None, "")


def test_only_opening_a_game_takes_a_gm_persona(client):
    """The persona is part of how a game opens: no other operation or service method accepts one."""
    schema = client.app.openapi()
    named = schema["components"]["schemas"]

    def fields(node: Any, seen: set[str]) -> Iterator[str]:
        """Every property name a request body can carry, through references and nesting."""
        if isinstance(node, list):
            for item in node:
                yield from fields(item, seen)
        elif isinstance(node, dict):
            if (ref := node.get("$ref")) and ref not in seen:
                seen.add(ref)
                yield from fields(named[ref.rsplit("/", 1)[-1]], seen)
            yield from node.get("properties", {})
            for value in node.values():
                yield from fields(value, seen)

    def inputs(operation: dict[str, Any]) -> list[str]:
        parameters = [parameter["name"] for parameter in operation.get("parameters", [])]
        return [*parameters, *fields(operation.get("requestBody"), set())]

    accepts = {
        operation["operationId"]
        for item in schema["paths"].values()
        for operation in item.values()
        if any("persona" in name for name in inputs(operation))
    }
    assert accepts == {"play_open"}

    register_services()

    def subclasses(cls: type) -> Iterator[type]:
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    takes = {
        f"{service.__name__}.{name}"
        for service in subclasses(BaseService)
        if service.__module__.startswith(SERVICE_PACKAGES)
        for name, method in inspect.getmembers(service, inspect.isfunction)
        if any("persona" in parameter for parameter in inspect.signature(method).parameters)
    }
    assert takes == {"GameService.open"}


def test_an_ai_gm_ending_reaches_the_players_story_feed_and_transcript(client):
    epilogue = "The fourth bell never rings.\n\nDawn finds the chapel quiet, and the harbor sleeps."
    requests: list[str] = []

    def gm(messages, seed) -> str:
        """Give the floor to the human seat, then end the game once that player has spoken."""
        last = messages[-1].content
        requests.append(last)
        try:
            beat = json.loads(last)
        except ValueError:
            # A handoff's tool result: the beat closes with its narration.
            closing = "The rope burns through and the bell drops." if "game ends" in last else "The bell tolls once."
            return public_output.narration(closing)
        if any(event["kind"] == "speech" for event in beat["events"]):
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "end", "outcome": epilogue}})
        human = [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"]
        return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": human}})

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
    assert (closing["kind"], closing["text"]) == ("narration", epilogue) and "beats" not in closing["detail"]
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
    # Every value belongs to a document: the desk keeps no shared state, and a value without a document is refused.
    assert "game_state" not in lit.json()["gm"]
    shared = client.post(base + "/state", json={"key": "alarm", "value": "ringing"})
    assert shared.status_code == 400 and "Name the module document" in shared.text
    cleared = client.post(base + "/state", json={"seat_id": other, "key": "lantern", "value": None})
    sheet = next(s for s in cleared.json()["gm"]["seats"] if s["seat_id"] == other)
    assert "lantern" not in {i["key"] for i in sheet["state"]}
    assert client.post(base + "/state", json={"seat_id": gm, "key": "lantern", "value": "lit"}).status_code == 400
    # The guest learns nothing about another character's sheet.
    assert _events(client, gid, "state", guest) == []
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
            return {"kind": "speak", "speakers": [roller]}
        check = {"seat": roller, "formula": "1d20+2", "reason": "Force the hatch", "basis": "STR +2"}
        return {"kind": "roll", "rolls": [check | {"target": 12, "comparator": ">="}]}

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


def test_private_roll_outcomes_are_absent_even_from_owner_diagnostics_and_replay(client):
    secret = "The tide exposes a second door."
    reason = "Search the steps"
    replies = None

    def respond(messages, seed):
        nonlocal replies
        if replies is None:
            name = json.loads(messages[-1].content)["scene"]["on_scene"][0]["name"]
            check = {"formula": "1d6", "private_outcome": secret, "basis": "No modifier applies."}
            replies = iter(
                [
                    # Invalid arguments and their validation errors are also stored in diagnostics.
                    _tool("handoff", kind="roll", rolls=check),
                    _tool("roll_dice", actor="Tide", formula="1d6", private_outcome=[secret]),
                    _tool("roll_dice", actor="Tide", **check),
                    _tool("handoff", kind="roll", rolls=[{**check, "seat": name, "reason": reason}]),
                    "Water laps at the steps.",
                    _tool("handoff", kind="speak", speakers=[name]),
                    "The tide turns.",
                ]
            )
        reply = next(replies)
        return public_output.narration(reply) if isinstance(reply, str) else json.dumps(reply)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    gid = _open(client)["id"]
    assert settle(client, gid)["error"] is None
    base = f"{API}/games/{gid}"
    listed = client.get(base + "/agent-traces").json()
    traces = [client.get(f"{API}/agent-traces/{t['id']}").json() for t in listed if t["purpose"] == "gm_turn"]
    assert len(traces) == 2

    async def export():
        try:
            replay = await client.container.load(ReplayService)
            return await replay.export(GameId(gid))
        finally:
            await close_current_session()

    for payload in (listed, traces, client.portal.call(export), client.get(base + "/events").json()):
        text = json.dumps(payload)
        assert reason in text
        assert "private_outcome" not in text and secret not in text


def test_two_players_roll_in_turn_before_the_gm_adjudicates_both(client):
    beats: list[dict[str, Any]] = []

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        humans = [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"]
        if any(event["kind"] == "roll" for event in beat["events"]):
            return {"kind": "speak", "speakers": humans[:1]}
        check = {
            "formula": "1d20",
            "private_outcome": "The lantern goes out.",
            "target": 10,
            "comparator": ">=",
            "basis": "No modifier applies.",
        }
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
        pending = client.get(base, headers=viewer).json()["pending_roll"]
        assert pending["seat_id"] == first and pending["reason"] == ""
        assert "private_outcome" not in pending
        assert "The lantern goes out." not in client.get(base + "/events", headers=viewer).text
    early = client.post(base + "/rolls", json={}, headers=headers[second])
    assert early.status_code == 400 and "Another action comes before" in early.text
    assert client.post(base + "/pass", headers=headers[first]).status_code == 400
    with open_realtime(client) as rt:
        assert rt.subscribe("game", gid)["type"] == "subscribed"
        rolled = client.post(base + "/rolls", json={"client_key": "one"}, headers=headers[first])
        frame = rt.until(lambda m: m.get("event") == "game.event" and m["data"]["payload"]["kind"] == "roll")
        assert "private_outcome" not in json.dumps(frame) and "The lantern goes out." not in json.dumps(frame)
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
            return {"kind": "speak", "speakers": [human]}
        return {"kind": "speak", "speakers": [next(s["name"] for s in on_scene if s["controller"] == "ai"), human]}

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


@pytest.mark.parametrize("lane", ["jev", "llm"])
@pytest.mark.parametrize("keep_messages", [True, False], ids=["retained", "omitted"])
def test_judged_turn_trace_detail_serves_the_request_and_ruling(tmp_path, monkeypatch, lane, keep_messages):
    states: list[dict] = []

    def decision_answer(request):
        states.append(request.state)
        return jev(0.1, confidence=0.8, model="jev-1.14.0")

    def language_answer(messages, seed):
        states.append(json.loads(messages[-1].content))
        return llm_floor("continue_queue", p_intervene=0.1, confidence=0.8)

    with _server(
        tmp_path, monkeypatch, llm=DECISION_LANE if lane == "jev" else {}, agents={"keep_messages": keep_messages}
    ) as client:
        TestProviderControl.register_decision_responder(Purpose.channel_judge.value, decision_answer)
        TestProviderControl.register_responder(Purpose.channel_judge, language_answer)
        TestProviderControl.register_responder(
            Purpose.gm_turn,
            _scripted_gm(
                lambda beat: {"kind": "speak", "speakers": [s["name"] for s in beat["scene"]["on_scene"]][:2]}, []
            ),
        )
        game = _open(client)
        assert settle(client, game["id"])["error"] is None
        assert len(states) == 1
        listed = client.get(f"{API}/games/{game['id']}/agent-traces")
        assert listed.status_code == 200
        summaries = listed.json()
        assert all("messages" not in t and "output" not in t for t in summaries)
        (judge,) = [t for t in summaries if t["purpose"] == Purpose.channel_judge]
        response = client.get(f"{API}/agent-traces/{judge['id']}")
        assert response.status_code == 200, response.text
        detail = response.json()
        assert {key: detail[key] for key in judge} == judge
        assert (detail["loop"], detail["outcome"], detail["requests"]) == ("decision_model", "ok", 1)
        if keep_messages:
            (message,) = detail["messages"]
            assert message["kind"] == "request"
            (part,) = message["parts"]
            assert part["part_kind"] == "user-prompt"
            request = json.loads(part["content"])
            assert request["state"] == states[0]
            assert list(request["questions"]) == ["floor"]
            assert list(request["questions"]["floor"]["options"]) == ["gm_intervene", "continue_queue"]
        else:
            assert detail["messages"] is None
        output = detail["output"]
        assert output["route"]["kind"] == ("decision_model" if lane == "jev" else "language_model")
        assert output["route"]["model"] == ("typesafe:jev-1.14.0" if lane == "jev" else "test:default")
        assert output["route"]["source"] == ("decision_model" if lane == "jev" else "llm.model")
        assert output["route"]["reason"]
        assert output["scores"] == ("decision_model" if lane == "jev" else "self_reported")
        assert output["floor"]["probabilities"] == {"gm_intervene": 0.1, "continue_queue": 0.9}
        assert output["floor"]["confidence"] == 0.8
        assert output["floor"]["choice"] == "continue_queue"
        assert output["intervene_probability"] == 0.1
        assert output["threshold"] == (0.5 if lane == "jev" else None)
        assert output["escalated"] is False
        assert output["final"]["decision"] == "continue_queue"
        assert output["final"]["by"] == "decision_model" and output["final"]["reason"]
        # Other loops retain their existing message histories and summary fields.
        for summary in (t for t in summaries if t["purpose"] != Purpose.channel_judge):
            response = client.get(f"{API}/agent-traces/{summary['id']}")
            assert response.status_code == 200, response.text
            other = response.json()
            assert {key: other[key] for key in summary} == summary
            if keep_messages:
                assert {m["kind"] for m in other["messages"]} == {"request", "response"}
            else:
                assert other["messages"] is None


def test_a_players_turn_is_judged_before_the_next_player_holds_the_floor(client):
    beats: list[dict[str, Any]] = []
    rulings = iter([jev(0.9), jev(0.1)])

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        return {
            "kind": "speak",
            "speakers": [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"],
        }

    TestProviderControl.register_responder(Purpose.gm_turn, _scripted_gm(handoff, beats))
    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, lambda request: next(rulings))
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
    assert beats[1]["paused_queue"] == [names[second]]
    assert "P(gm_intervene) = 0.900" in beats[1]["judge_reason"] and "advisory evidence" in beats[1]["judge_reason"]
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


def test_a_silence_is_never_judged_and_the_gm_reads_it_in_its_next_beat(client):
    beats: list[dict[str, Any]] = []

    def handoff(beat: dict[str, Any]) -> dict[str, Any]:
        return {
            "kind": "speak",
            "speakers": [s["name"] for s in beat["scene"]["on_scene"] if s["controller"] == "human"],
        }

    TestProviderControl.register_responder(Purpose.gm_turn, _scripted_gm(handoff, beats))
    game = _open_as_player(client, guest=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    opened = settle(client, gid)
    theirs, guest = _guest(client, game)
    headers = {opened["my_seat_id"]: {}, theirs["id"]: guest}
    first, second = opened["pending_speakers"]
    names = {s["id"]: s["name"] for s in opened["seats"]}
    # The first player stays silent while the second still waits: nothing is judged, and the second holds the floor.
    assert client.post(base + "/pass", headers=headers[first]).is_success
    held = settle(client, gid, headers[second])
    assert held["pending_speakers"] == [second]
    assert (len(beats), _purposes(gid).count(Purpose.channel_judge)) == (1, 0)
    (silence,) = [e for e in _events(client, gid, "system", headers[second]) if e["detail"]["mechanics"].get("silence")]
    assert (silence["author_seat_id"], silence["text"]) == (first, f"{names[first]} stays silent.")
    assert client.post(base + "/posts", json={"speech": "Then I go alone."}, headers=headers[second]).is_success
    settle(client, gid)
    # The GM's next beat ends its input with who held back and the line that followed, and nothing was judged.
    assert len(beats) == 2 and _purposes(gid).count(Purpose.channel_judge) == 0
    assert [(e["kind"], e["author"], e["text"]) for e in beats[1]["events"][-2:]] == [
        ("system", names[first], f"{names[first]} stays silent."),
        ("speech", names[second], "Then I go alone."),
    ]


def test_a_human_gm_runs_calls_and_rolls_on_the_same_queue(client):
    game = _open(client, gm=True, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    mine, guest = _guest(client, game)
    ai = next(s["id"] for s in game["seats"] if s["role"] == "player" and s["id"] != mine["id"])
    assert client.post(base + "/call", json={"seat_ids": [mine["id"]]}).is_success
    check = {"formula": "1d20", "reason": "Hold the line"}
    first = client.post(base + "/roll-requests", json={"seat_id": mine["id"], "formula": "1d20"})
    assert first.is_success and first.json()["pending_roll"]["reason"] == ""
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


def test_the_gm_calculator_commits_its_set_doc_calls_and_records_every_run(client):
    """The human GM's calculator runs outside the write and then commits its edits together, or none of them. Every
    run is recorded behind the screen, even one that changes nothing, so the desk shows its result."""
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    # The opening brief is written in the background; a calculation prepared before it lands would be refused.
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    settle(client, gid)

    def calculate(code: str, key: str):
        return client.post(base + "/calculate", json={"code": code, "reason": "Probe", "client_key": key})

    def audits() -> list[dict]:
        return [e for e in _events(client, gid, "calculation") if "code" in e["detail"]["mechanics"]]

    def states() -> list[tuple[str, Any]]:
        return [(e["detail"]["state"]["key"], e["detail"]["state"]["value"]) for e in _events(client, gid, "state")]

    wound = "ref = sorted(docs)[0]\nset_doc(ref, 'calc_probe', 7)\nset_doc(ref, 'bells', 3)"
    first = calculate(wound, "wound")
    assert first.is_success, first.text
    assert calculate(wound, "wound").is_success
    (audit,) = audits()
    edits = audit["detail"]["mechanics"]["committed_edits"]
    assert (audit["visibility"]["kind"], audit["detail"]["mechanics"]["result"]) == ("gm_only", None)
    doc = edits[0]["doc"]
    assert edits == [
        {"doc": doc, "key": "calc_probe", "previous": None, "value": 7},
        {"doc": doc, "key": "bells", "previous": None, "value": 3},
    ]
    assert doc and states() == [("calc_probe", 7), ("bells", 3)]
    rejected = calculate("set_doc(sorted(docs)[0], 'bells', 4)\nset_doc('No such document', 'x', 1)", "rejected")
    assert rejected.status_code == 400 and "docs has no document 'No such document'" in rejected.text
    assert len(audits()) == 1 and states() == [("calc_probe", 7), ("bells", 3)]
    # Changing docs directly keeps nothing, and the retired shared state is no input.
    kept = calculate("docs[sorted(docs)[0]]['bells'] = 9\ndocs[sorted(docs)[0]]['bells']", "kept")
    assert kept.is_success and audits()[-1]["detail"]["mechanics"]["committed_edits"] == []
    discarded = audits()[-1]
    assert discarded["detail"]["mechanics"]["result"] == 9
    assert "Direct changes to docs or rolls are discarded" in discarded["detail"]["mechanics"]["note"]
    assert "not the saved document attributes" in json.loads(discarded["text"])["note"]
    assert states() == [("calc_probe", 7), ("bells", 3)]
    assert "NameError: name 'state' is not defined" in calculate("state['bells'] = 4", "state").text
    healed = calculate("ref = sorted(docs)[0]\nset_doc(ref, 'calc_probe', None)\nset_doc(ref, 'bells', None)", "healed")
    assert healed.is_success
    assert audits()[-1]["detail"]["mechanics"]["committed_edits"] == [
        {"doc": doc, "key": "calc_probe", "previous": 7, "value": None, "cleared": True},
        {"doc": doc, "key": "bells", "previous": 3, "value": None, "cleared": True},
    ]
    assert states()[-2:] == [("calc_probe", None), ("bells", None)]
    # A run that changes nothing is still recorded at the desk with its result, and never reaches the scene.
    assert calculate("result = 6 + 3", "sum").is_success
    assert audits()[-1]["detail"]["mechanics"] == {
        "code": "result = 6 + 3",
        "reason": "Probe",
        "result": 9,
        "committed_edits": [],
        "note": discarded["detail"]["mechanics"]["note"],
    }
    assert [e["visibility"]["kind"] for e in _events(client, gid, "calculation")] == ["gm_only"] * 4


def test_user_switches_and_delete_during_in_flight_turn_never_show_interrupted_error(client):
    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    seat = next(s["id"] for s in game["seats"] if s["role"] == "player")
    TestProviderControl.latency(1500)
    assert client.post(base + "/call", json={"seat_ids": [seat]}).is_success
    _wait(
        lambda: (view := client.get(base).json())["busy"] and view["working_seat_id"] == seat,
        "the AI seat turn to start",
    )
    # Switching the running seat's model stops the stale turn and reruns cleanly on the new model with zero error.
    TestProviderControl.latency(0)
    switched = client.put(base + f"/seats/{seat}/model", json={"model_id": "test:default"})
    assert switched.is_success
    done = settle(client, gid)
    assert done["error"] is None
    assert [e["author_seat_id"] for e in _events(client, gid, "speech")] == [seat]

    # Switching the running seat's occupant to human cancels the AI turn cleanly without an E_INTERRUPTED error.
    TestProviderControl.latency(1500)
    assert client.post(base + "/call", json={"seat_ids": [seat]}).is_success
    _wait(
        lambda: (view := client.get(base).json())["busy"] and view["working_seat_id"] == seat,
        "the second AI seat turn to start",
    )
    taken = client.put(base + f"/seats/{seat}/occupant", json={"occupant": "me"})
    assert taken.is_success
    idle = settle(client, gid)
    assert idle["error"] is None and not idle["busy"]

    # Deleting a game while an AI turn is in flight cancels background work without surfacing an error.
    TestProviderControl.latency(1500)
    other = _open(client)
    other_id = other["id"]
    other_base = f"{API}/games/{other_id}"
    _wait(lambda: client.get(other_base).json()["busy"], "the opening beat to start")
    deleted = client.delete(other_base)
    assert deleted.status_code == 204
    _wait(lambda: not client.container.rooms.busy(other_id), "the deleted game's room to stop")
    assert client.container.rooms.error(other_id) is None and client.container.rooms.get(other_id) is None


def test_director_failure_stays_hidden_from_gm_and_retries_in_background(client):
    attempts = 0

    def fail_once(messages, seed):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("transient director outage")
        return "## Now\nRecovered in background."

    TestProviderControl.register_responder(Purpose.gm_prep, fail_once)
    game = _open(client)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    # Opening Director failure does not block the GM or show an error banner, and retries in the background.
    done = settle(client, gid)
    assert done["error"] is None
    assert _events(client, gid, "narration")
    brief = _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the background retry brief")
    assert brief == "## Now\nRecovered in background."
    assert client.get(base).json()["error"] is None
    assert attempts == 2


def test_calculate_route_ignores_ooc_whisper_and_director_note_between_prepare_and_record(client, monkeypatch):
    from fireside_play.service.table import TableService

    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    settle(client, gid)
    gm_id = game["my_seat_id"]
    player_id = next(s["id"] for s in game["seats"] if s["role"] == "player")
    original_prepare = TableService.prepare_calculation

    async def prepare_with_side_traffic(self: TableService, game_id, code, reason):
        result, seq = await original_prepare(self, game_id, code, reason)
        async with transaction_scope():
            await self.table_talk(game_id, "Hold on, checking snacks.", sender=player_id)
            await self.whisper(game_id, player_id, "Psst.", sender=gm_id)
            await self.request_director(game_id, "Watch the pier.")
        return result, seq

    monkeypatch.setattr(TableService, "prepare_calculation", prepare_with_side_traffic)
    code = "ref = sorted(docs)[0]\nset_doc(ref, 'bells', 4)\nref"
    resp = client.post(base + "/calculate", json={"code": code, "reason": "Count bells", "client_key": "side-ok"})
    assert resp.is_success, resp.text
    (audit,) = [e for e in _events(client, gid, "calculation") if e["detail"]["mechanics"]["reason"] == "Count bells"]
    (edit,) = audit["detail"]["mechanics"]["committed_edits"]
    assert (edit["key"], edit["value"]) == ("bells", 4)


def test_human_http_routes_share_unified_table_field_limits(client):
    from fireside_play.limits import (
        MAX_ACTOR_NAME_CHARS,
        MAX_CLUE_TITLE_CHARS,
        MAX_DIRECTOR_INSTRUCTION_CHARS,
        MAX_GM_PERSONA_CHARS,
        MAX_NOTE_CHARS,
        MAX_PROSE_CHARS,
        MAX_ROLL_BASIS_CHARS,
        MAX_ROLL_REASON_CHARS,
        MAX_SCENE_FIELD_CHARS,
        MAX_STATE_KEY_CHARS,
    )

    TestProviderControl.register_responder(Purpose.gm_prep, _echo_instruction)
    game = _open(client, gm=True, guest=0)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    mine, guest = _guest(client, game)

    # Human routes accept the full unified limits (previously capped tighter than AI tools).
    long_prose = "P" * 3_500
    long_actor = "A" * MAX_ACTOR_NAME_CHARS
    long_clue_title = "C" * MAX_CLUE_TITLE_CHARS
    long_state_key = "K" * MAX_STATE_KEY_CHARS
    assert client.post(base + "/narration", json={"text": long_prose}).is_success
    assert client.post(base + "/npc-lines", json={"name": long_actor, "speech": long_prose}).is_success
    assert client.post(
        base + "/reveals", json={"seats": [mine["id"]], "title": long_clue_title, "text": long_prose}
    ).is_success
    assert client.post(base + "/state", json={"seat_id": mine["id"], "key": long_state_key, "value": 1}).is_success
    assert client.post(base + "/posts", json={"kind": "ooc", "speech": long_prose}, headers=guest).is_success
    assert client.post(base + "/whispers", json={"seat_id": mine["id"], "text": long_prose}).is_success
    assert client.put(base + f"/seats/{mine['id']}/note", json={"markdown": "N" * 10_000}, headers=guest).is_success
    assert client.put(base + "/gm-notes", json={"notes": "N" * 10_000}).is_success
    assert client.post(base + "/call", json={"seat_ids": [mine["id"]]}).is_success
    assert client.post(base + "/posts", json={"speech": long_prose}, headers=guest).is_success
    assert client.post(
        base + "/roll-requests",
        json={
            "seat_id": mine["id"],
            "formula": "1d20",
            "reason": "R" * MAX_ROLL_REASON_CHARS,
            "basis": "B" * MAX_ROLL_BASIS_CHARS,
        },
    ).is_success
    assert client.delete(base + "/roll-requests").is_success
    assert client.post(
        base + "/gm-rolls",
        json={
            "actor": long_actor,
            "formula": "1d20",
            "reason": "R" * MAX_ROLL_REASON_CHARS,
            "basis": "B" * MAX_ROLL_BASIS_CHARS,
        },
    ).is_success

    # Exceeding any unified limit returns an explicit validation error, never silently truncating.
    rejected = [
        client.post(base + "/narration", json={"text": "X" * (MAX_PROSE_CHARS + 1)}),
        client.post(base + "/npc-lines", json={"name": "A" * (MAX_ACTOR_NAME_CHARS + 1), "speech": "Hi"}),
        client.post(
            base + "/reveals", json={"seats": [mine["id"]], "title": "C" * (MAX_CLUE_TITLE_CHARS + 1), "text": "x"}
        ),
        client.post(base + "/state", json={"seat_id": mine["id"], "key": "K" * (MAX_STATE_KEY_CHARS + 1), "value": 1}),
        client.post(base + "/scene", json={"title": "S" * (MAX_SCENE_FIELD_CHARS + 1)}),
        client.put(base + f"/seats/{mine['id']}/note", json={"markdown": "N" * (MAX_NOTE_CHARS + 1)}, headers=guest),
        client.put(base + "/gm-notes", json={"notes": "N" * (MAX_NOTE_CHARS + 1)}),
        client.post(
            f"{API}/module-versions/{game['module_version_id']}/games",
            json={"gm_persona": "G" * (MAX_GM_PERSONA_CHARS + 1)},
        ),
        client.post(base + "/director-requests", json={"instruction": "D" * (MAX_DIRECTOR_INSTRUCTION_CHARS + 1)}),
        client.post(
            base + "/roll-requests",
            json={
                "seat_id": mine["id"],
                "formula": "1d20",
                "reason": "ok",
                "basis": "B" * (MAX_ROLL_BASIS_CHARS + 1),
            },
        ),
        client.post(
            base + "/gm-rolls",
            json={"actor": long_actor, "formula": "1d20", "reason": "ok", "basis": "B" * (MAX_ROLL_BASIS_CHARS + 1)},
        ),
    ]
    assert [(r.status_code, r.json()["code"]) for r in rejected] == [(400, "E_VALIDATION")] * len(rejected)


def test_interrupted_turn_reruns_cleanly_without_surfacing_error(client, monkeypatch):
    from fireside_kernel.errors import DomainError, ErrorCode
    from fireside_play.service.turns import TurnService

    original_run = TurnService.run
    interrupted_once = False

    async def interrupt_first_turn(self: TurnService, game_id, seat_id, **kwargs):
        nonlocal interrupted_once
        if not interrupted_once:
            interrupted_once = True
            raise DomainError(ErrorCode.E_INTERRUPTED, "The table paused or changed before this beat finished.")
        return await original_run(self, game_id, seat_id, **kwargs)

    monkeypatch.setattr(TurnService, "run", interrupt_first_turn)
    game = _open(client)
    gid = game["id"]
    done = settle(client, gid)
    assert interrupted_once
    assert done["error"] is None
    assert _events(client, gid, "narration")
