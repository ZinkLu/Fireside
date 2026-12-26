import inspect
import json
from dataclasses import replace

import pytest
from fireside_kernel.errors import ValidationError
from fireside_models.play import CalcEdit, EventVisibility, GmAction, RollAction, Scene, SpeakAction, Step
from fireside_play.service.agent_tools import TurnTools
from fireside_play.service.games import is_story_event
from fireside_play.service.replays import ReplayService
from tests.support.background_jobs import BackgroundJobs
from fireside_agents.config import AgentRoleConfig, AgentsConfig
from fireside_agents.templates import ConfigTemplateSource
from fireside_play.calculator import run_calculation
from fireside_play.prompts import NARRATOR_BASE
from fireside_play.dice import parse_formula, roll_check
from tests.support.env import SECRET
from tests.support.public_output import narration
from pydantic_ai.messages import ModelMessagesTypeAdapter

from collections import deque


class LoadedDice:
    def __init__(self, *faces):
        self.faces = deque(faces)

    def roll(self, sides):
        return self.faces.popleft()


def test_dice_notation_validated_before_consuming_randomness():
    dice = LoadedDice(2, 18, 4)
    with pytest.raises(ValidationError):
        roll_check(dice, formula="1d20+2d6kh3")
    result = roll_check(dice, formula="2d20kh1+1d6-2", target=20)
    assert (result.dice, result.value, result.success) == ((2, 18, 4), 20, True)
    assert roll_check(LoadedDice(2, 12), formula="2d20kl1", target=5, comparator="<=").success
    for bad in ("", "2d0", "d20d20", "2d20kh0", "4", "1d20 >= 1"):
        with pytest.raises(ValidationError):
            parse_formula(bad)


def test_calculator_reads_live_inputs_and_has_no_dice():
    assert run_calculation("rolls[-1] + int(docs['Mara']['hp'])", rolls=[7], docs={"Mara": {"hp": 10}}).result == 17
    for name in ("roll", "dice"):
        assert run_calculation(f"{name}(6)").error == f"NameError: name '{name}' is not defined"


def test_the_documented_calculation_examples_run_as_written():
    tool = inspect.getdoc(TurnTools.calculate)
    # The contract is Python that reads docs and keeps changes through set_doc; in-place edits and the apply protocol
    # are retired, and so is the shared state.
    assert "apply" not in tool and "apply list" not in NARRATOR_BASE
    tool_flat = " ".join((tool or "").split())
    for phrase in (
        "for reading",
        "Changing docs or rolls directly keeps nothing",
        "call set_doc(doc, key, value) for every change to keep",
        "set_doc updates docs immediately",
        "undeclared runtime attributes",
        "None clears the runtime value back to the frozen attribute",
        "either all of them are committed or none is",
        "totals of past rolls, oldest first",
        "roll_details",
        "JSON-serializable",
        "Never use random to roll dice or decide actions and checks on a player's behalf",
        "handoff(kind='roll')",
        "roll_dice",
        "final expression or the variable result",
        "doc, key, previous and value",
    ):
        assert phrase in tool_flat, phrase
    for retired in ("state", "in place", "del ", "secret"):
        assert retired not in tool_flat, retired
    assert "Never use random in calculate" in NARRATOR_BASE and "player's behalf" in NARRATOR_BASE
    assert "with set_doc in calculate" in NARRATOR_BASE and "shared state" not in NARRATOR_BASE
    # How to write the code is the tool's own manual; the GM's kernel only says to make lasting changes with it.
    for manual in ("docs[", "state[", "committed_edits", "plain Python"):
        assert manual not in NARRATOR_BASE, manual
    example = "set_doc('Mara', 'hp', docs['Mara']['hp'] - 5)"
    assert example in tool_flat
    assert run_calculation(example, docs={"Mara": {"hp": 10}}).edits == (CalcEdit(doc="Mara", key="hp", value=5),)


async def test_calculation_reads_matching_roll_pools_without_exposing_them_to_other_seats(bench):
    game = await bench.open(bench.human_gm())
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    bench.dice.faces = [6, 6, 6, 1, -1, 0, 1, 4, 2]
    async with bench.env.write():
        await bench.table.set_scene(game.id, members=[mara.id])
        first = await bench.table.gm_roll(game.id, "Watch", formula="2d6kh1")
        await bench.table.gm_roll(game.id, "Tower", formula="2d6kh1", secret=True)
        await bench.table.set_scene(game.id, members=[quinn.id])
        last = await bench.table.gm_roll(game.id, "Bell", formula="3dF+2d6kl1-1")
    calc, seq = await bench.table.prepare_calculation(
        game.id, "rolls, roll_details, [r['faces'].count(6) >= 2 for r in roll_details]", "Check criticals"
    )
    assert calc.result == [
        [6, 6, 1],
        [
            dict(formula="2d6kh1", total=6, faces=[6, 6], kept=[6], actor="Watch", secret=False),
            dict(formula="2d6kh1", total=6, faces=[6, 1], kept=[6], actor="Tower", secret=True),
            dict(
                formula="3dF+2d6kl1-1", total=1, faces=[-1, 0, 1, 4, 2], kept=[-1, 0, 1, 2], actor="Bell", secret=False
            ),
        ],
        [True, False, False],
    ]
    async with bench.env.write():
        recorded = await bench.table.record_calculation(game.id, calc, expected_seq=seq)
    assert recorded.detail.mechanics["result"] == calc.result
    for seat, visible in [(mara, first), (quinn, last)]:
        events = await bench.visible(game.id, seat.id)
        assert [e for e in events if e.detail.roll] == [visible]
        assert recorded not in events


async def test_scene_visibility_preserves_seen_history_and_hides_private_dice(bench):
    game = await bench.open(bench.human_gm())
    seats = await bench.seats(game.id)
    a, b = seats["Mara"], seats["Quinn"]
    async with bench.env.write():
        await bench.table.narrate(game.id, "Common opening.")
        await bench.table.set_scene(game.id, title="Tower", members=[b.id])
        await bench.table.narrate(game.id, "Tower secret.")
        secret = await bench.table.gm_roll(
            game.id, "Sentry", "Hidden test", formula="1d6", secret=True, client_key="test"
        )
        replayed = await bench.table.gm_roll(
            game.id, "Sentry", "Hidden test", formula="1d6", secret=True, client_key="test"
        )
        assert secret.id == replayed.id
        await bench.table.whisper(game.id, a.id, "Cipher.", sender=seats["GM"].id)
        await bench.table.reveal(game.id, seats=[a.id], title="Key", text="Found a key.", client_key="key")
        await bench.table.set_scene(game.id, members=[a.id, b.id])
        await bench.table.set_pace(game.id, "paused")
        await bench.table.table_talk(game.id, "Break?", sender=a.id)
    mara = await bench.visible(game.id, a.id)
    quinn = await bench.visible(game.id, b.id)
    assert "Tower secret." not in [e.text for e in mara]
    assert set(e.text for e in quinn) >= {
        "Tower secret.",
        "Common opening.",
        "Break?",
        "The GM rolled behind the screen.",
    }
    assert {e.text for e in quinn}.isdisjoint({"Cipher.", "Found a key."})
    assert not [e for e in quinn if e.detail.roll]
    assert all(e.visibility.visible_to(a.id) for e in mara)
    replay_service = await bench.env.load(ReplayService)
    replay = await replay_service.export(game.id, view="seat", seat_id=a.id)
    gm_view = await replay_service.export(game.id, view="seat", seat_id=seats["GM"].id)
    public = await replay_service.export(game.id, view="public")
    assert {e["seq"] for e in gm_view["events"]} == {e.seq for e in await bench.visible(game.id, seats["GM"].id)}
    assert {"Tower secret.", "Cipher.", "Found a key."} <= {e["text"] for e in gm_view["events"]}
    # Bringing Mara on scene changes presence only, so no second "Tower" heading reaches the public log.
    assert {e["text"] for e in public["events"]} == {"Common opening.", "Break?"}
    encoded = json.dumps(replay)
    assert "Tower secret." not in encoded and "Hidden test" not in encoded and SECRET not in encoded
    assert len((await bench.games.events(game.id, a, channel="ooc")).events) == 1
    assert all(e.kind != "ooc" for e in (await bench.games.events(game.id, a)).events)


async def test_present_seats_share_one_scene_and_presence_follows_scene_members(bench):
    game = await bench.open(bench.human_gm())
    seats = await bench.seats(game.id)
    gm, mara, quinn, oren = seats["GM"], seats["Mara"], seats["Quinn"], seats["Oren"]
    assert [s.on_scene for s in (gm, mara, quinn, oren)] == [True, True, True, False]
    async with bench.env.write():
        opening = await bench.table.narrate(game.id, "The harbor bell rings.")
        await bench.table.call_on(game.id, [mara.id])
        (line,) = await bench.table.post(game.id, mara.id, speech="Quinn, with me.")
        gull = await bench.table.gm_roll(game.id, "Gull", formula="1d4")
    shared = EventVisibility(kind="scene", seat_ids=(gm.id, mara.id, quinn.id))
    assert [e.visibility for e in (opening, line, gull)] == [shared] * 3
    for refused in (
        lambda: bench.table.post(game.id, oren.id, speech="I listen at the door."),
        lambda: bench.table.call_on(game.id, [oren.id]),
        lambda: bench.table.request_roll(game.id, oren.id, "Sneak", formula="1d20"),
    ):
        with pytest.raises(ValidationError):
            async with bench.env.write():
                await refused()
    async with bench.env.write():
        joined = await bench.table.set_scene(game.id, members=[mara.id, quinn.id, oren.id])
        moved = await bench.table.set_scene(game.id, title="Belfry", time="Dusk", members=[quinn.id, oren.id])
        retimed = await bench.table.set_scene(game.id, time="Midnight")
        later = await bench.table.narrate(game.id, "Oren steps out of the fog.")
    assert [joined.scene, moved.scene, retimed.scene] == [
        Scene(),
        Scene(title="Belfry", time="Dusk"),
        Scene(title="Belfry", time="Midnight"),
    ]
    seats = await bench.seats(game.id)
    assert [seats[name].on_scene for name in ("Mara", "Quinn", "Oren")] == [False, True, True]
    assert later.visibility == EventVisibility(kind="scene", seat_ids=(gm.id, quinn.id, oren.id))
    # An untitled scene has no heading to announce, and recorded audiences never widen.
    assert [e.text for e in await bench.visible(game.id, None) if e.kind == "scene"] == [
        "Belfry, Dusk",
        "Belfry, Midnight",
    ]
    assert "The harbor bell rings." not in {e.text for e in await bench.visible(game.id, oren.id)}
    assert "Oren steps out of the fog." not in {e.text for e in await bench.visible(game.id, mara.id)}
    async with bench.env.read():
        away, present, owner = [await bench.games.view(game.id, seat) for seat in (seats["Mara"], seats["Quinn"], None)]
    assert (away.scene_title, [s.name for s in away.seats]) == ("", ["GM", "Mara"])
    assert (present.scene_title, present.scene_time, [s.name for s in present.seats]) == (
        "Belfry",
        "Midnight",
        ["GM", "Quinn", "Oren"],
    )
    assert [(s.name, s.on_scene) for s in owner.seats] == [
        ("GM", True),
        ("Mara", False),
        ("Quinn", True),
        ("Oren", True),
    ]


async def test_scene_events_persist_structured_heading_and_legacy_text(bench):
    game = await bench.open(bench.human_gm())
    async with bench.env.write():
        await bench.table.set_scene(game.id, time="Midnight, Heavy Snow")
        await bench.table.set_scene(game.id, title="Spring Pavilion, Second Floor", time="")
        await bench.table.set_scene(game.id, title="Belfry, North Wing", time="Dusk, Day 2")
        await bench.table.set_scene(game.id, time="Dawn")
    scene_events = [e for e in await bench.visible(game.id, None) if e.kind == "scene"]
    assert [(e.text, e.detail.scene_title, e.detail.scene_time) for e in scene_events] == [
        ("Midnight, Heavy Snow", None, "Midnight, Heavy Snow"),
        ("Spring Pavilion, Second Floor", "Spring Pavilion, Second Floor", None),
        ("Belfry, North Wing, Dusk, Day 2", "Belfry, North Wing", "Dusk, Day 2"),
        ("Belfry, North Wing, Dawn", "Belfry, North Wing", "Dawn"),
    ]


async def test_frozen_state_calculation_and_queued_rolls(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    a, b = seats["Mara"], seats["Quinn"]
    before = await bench.games.version(game)
    async with bench.env.write():
        asked = await bench.table.request_roll(game.id, b.id, "Inspect", formula="2d20kh1+3", target=10)
        await bench.table.request_roll(game.id, a.id, "Listen", formula="1d6", target=4)
    # A request only queues the check, whoever controls the seat: the worker rolls for the AI seat at the head.
    assert asked.kind == "system" and asked.detail.mechanics["requested_roll"]["formula"] == "2d20kh1+3"
    assert [e.kind for e in await bench.visible(game.id, None) if e.kind == "roll"] == []
    assert await bench.games.next_step(game.id) == Step(kind="roll", seat_id=b.id)
    assert await bench.step(game.id) == "roll"
    (inspected,) = [e for e in await bench.visible(game.id, None) if e.kind == "roll"]
    assert (inspected.author_seat_id, inspected.detail.roll.value) == (b.id, 13)
    # The human's check is next and waits for their own click.
    assert (await bench.games.next_step(game.id)).kind == "none"
    async with bench.env.write():
        await bench.table.roll(game.id, a.id)
    assert (await bench.games.next_step(game.id)).kind == "gm"
    calc, seq = await bench.table.prepare_calculation(game.id, "set_doc('Mara', 'hp', docs['Mara']['hp'] - 3)", "Wound")
    async with bench.env.write():
        event = await bench.table.record_calculation(game.id, calc, expected_seq=seq, client_key="hit")
        again = await bench.table.record_calculation(game.id, calc, expected_seq=seq, client_key="hit")
    assert event == again
    assert (await bench.env.repos.game_state.get(game.id, a.entity_id, "hp")).value == 7
    assert (await bench.games.version(game)).content == before.content
    assert not [e for e in await bench.visible(game.id, b.id) if e.detail.state and e.detail.state.seat_id == a.id]
    # Non-state events (OOC chat, whispers, Director notes, narration) never reject an in-flight calculation.
    calc, seq = await bench.table.prepare_calculation(game.id, "docs['Mara']['hp'] - 2", "Preview damage")
    async with bench.env.write():
        await bench.table.table_talk(game.id, "Grabbing tea.", sender=a.id)
        await bench.table.whisper(game.id, a.id, "A private note.", sender=seats["GM"].id)
        await bench.table.request_director(game.id, "Prepare the docks.")
        await bench.table.narrate(game.id, "Time passes.")
    async with bench.env.write():
        ok = await bench.table.record_calculation(game.id, calc, expected_seq=seq)
    assert ok.detail.mechanics["result"] == 5
    # Genuine state or roll mutations landing between prepare and record still conflict.
    calc, seq = await bench.table.prepare_calculation(game.id, "set_doc('Mara', 'hp', docs['Mara']['hp'] - 1)", "Tick")
    async with bench.env.write():
        await bench.table.set_state(game.id, "Mara", "hp", 6)
    with pytest.raises(ValidationError, match="State changed"):
        async with bench.env.write():
            await bench.table.record_calculation(game.id, calc, expected_seq=seq)
    calc, seq = await bench.table.prepare_calculation(game.id, "rolls[-1] + 1", "Use latest roll")
    async with bench.env.write():
        await bench.table.gm_roll(game.id, "Watch", "Spot", formula="1d20")
    with pytest.raises(ValidationError, match="State changed"):
        async with bench.env.write():
            await bench.table.record_calculation(game.id, calc, expected_seq=seq)


async def test_independent_history_and_incremental_round(bench):
    from fireside_llm.testing import TestProviderControl
    from fireside_models.llm import Purpose

    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, a, b = seats["GM"], seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    first = await bench.env.repos.conversation_windows.get(gm.id)
    first_cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
    assert first and ModelMessagesTypeAdapter.validate_json(first.messages_json)
    async with bench.env.write():
        await bench.table.reveal(game.id, seats=[a.id], text="Private clue: raven")
    # Each seat that speaks while others still wait is judged before the queue continues.
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "gm"
    latest = await bench.env.repos.conversation_windows.get(gm.id)
    assert json.loads(latest.messages_json)[: len(json.loads(first.messages_json))] == json.loads(first.messages_json)
    assert (await bench.env.repos.seat_turn_cursors.get(gm.id)).last_synced_seq > first_cursor.last_synced_seq
    assert "Private clue: raven" in (await bench.env.repos.conversation_windows.get(a.id)).messages_json
    assert "Private clue: raven" not in (await bench.env.repos.conversation_windows.get(b.id)).messages_json
    assert SECRET not in (await bench.env.repos.conversation_windows.get(a.id)).messages_json
    async with bench.env.write():
        await bench.table.assign(game.id, a.id, bench.me().occupant)
        await bench.table.write_note(game.id, a.id, "Remember the raven.")
        await bench.table.call_on(game.id, [a.id, b.id])
        await bench.table.post(game.id, a.id, speech="I will return.")
        await bench.table.assign(game.id, a.id, a.occupant.model_copy(update={}))
        await bench.table.call_on(game.id, [a.id])
    prompts: list[str] = []

    def reply(messages, seed) -> str:
        prompts.append(messages[-1].content)
        return "<speech>The raven again.</speech>"

    TestProviderControl.register_responder(Purpose.seat_turn, reply)
    # The GM re-dealt the floor after that turn, so no judgment stands between it and the next speaker.
    assert await bench.step(game.id) == "seat"
    session = await bench.env.repos.conversation_windows.get(a.id)
    # What she said while a human held the seat is part of her story; the notebook written meanwhile is not: it
    # follows the turn's prompt as my_note and stays out of the stored conversation.
    assert "I will return." in session.messages_json
    assert "Remember the raven." not in session.messages_json
    prompt, note = prompts[-1].split("\n\n")
    assert "Remember the raven." not in prompt and json.loads(note) == {"my_note": "Remember the raven."}


async def test_a_pass_keeps_the_character_silent_in_the_scene_and_moves_the_floor_on(bench):
    from fireside_llm.testing import TestProviderControl
    from fireside_models.llm import Purpose

    game = await bench.open(bench.me("Mara"))
    seats = await bench.seats(game.id)
    gm, mara, quinn, oren = seats["GM"], seats["Mara"], seats["Quinn"], seats["Oren"]
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id, quinn.id])
    before = await bench.visible(game.id, None)
    async with bench.env.write():
        with pytest.raises(ValidationError, match="not this seat's turn"):
            await bench.table.pass_turn(game.id, quinn.id)
        passed = await bench.table.pass_turn(game.id, mara.id)
        scene = await bench.table.scene_visibility(passed)
    assert passed.floor_queue == (SpeakAction(seat_id=quinn.id), GmAction())
    # The silence is Mara's own beat on the main stage: the GM and the seats on scene receive it, Oren off scene not.
    (silence,) = (await bench.visible(game.id, None))[len(before) :]
    assert (silence.kind, silence.author_seat_id, silence.text, silence.detail.mechanics) == (
        "system",
        mara.id,
        "Mara stays silent.",
        {"silence": True},
    )
    assert silence.visibility == scene and {gm.id, mara.id, quinn.id} <= set(scene.seat_ids)
    assert silence not in await bench.visible(game.id, oren.id)
    # It belongs to the story the readers page through, so a reading cursor can rest on it.
    assert is_story_event(silence)
    # A silence is never judged, so the next AI seat takes its turn at once and reads it as stage input.
    assert passed.channel.unjudged_seq == 0
    assert await bench.games.next_step(game.id) == Step(kind="seat", seat_id=quinn.id)
    prompts: list[dict] = []

    def reply(messages, seed) -> str:
        prompts.append(json.loads(messages[-1].content))
        return "<speech>Then I will go first.</speech>"

    TestProviderControl.register_responder(Purpose.seat_turn, reply)
    assert await bench.step(game.id) == "seat"
    (held,) = [e for e in prompts[0]["events"] if e["seq"] == silence.seq]
    assert (held["kind"], held["author"], held["text"]) == ("system", "Mara", "Mara stays silent.")
    assert (await bench.games.next_step(game.id)).kind == "gm"
    with pytest.raises(ValidationError, match="not this seat's turn"):
        async with bench.env.write():
            await bench.table.pass_turn(game.id, mara.id)


async def test_a_requested_roll_goes_ahead_of_queued_speakers_and_side_channels_stay_off_stage(bench):
    from pydantic_ai.messages import UserPromptPart

    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, human, next_seat = seats["GM"], seats["Mara"], seats["Quinn"]
    await bench.turns.run(game.id, gm.id)
    async with bench.env.write():
        await bench.table.call_on(game.id, [next_seat.id])
        await bench.table.request_roll(game.id, human.id, "Listen", formula="1d6")
    queued = (await bench.games.game(game.id)).floor_queue
    assert queued == (
        RollAction(seat_id=human.id, formula="1d6", reason="Listen"),
        SpeakAction(seat_id=next_seat.id),
        GmAction(),
    )
    # The queue is consumed strictly in order: nothing runs while the human at its head owes the roll.
    assert (await bench.games.next_step(game.id)).kind == "none"
    with pytest.raises(ValidationError, match="Wait until the GM gives this seat the floor"):
        async with bench.env.write():
            await bench.table.post(game.id, next_seat.id, speech="Out of turn.")
    async with bench.env.write():
        await bench.table.roll(game.id, human.id)
        await bench.table.table_talk(game.id, "Take a short break.", sender=human.id)
        await bench.table.whisper(game.id, human.id, "Psst, the bell.", sender=human.id)
    assert await bench.games.next_step(game.id) == Step(kind="seat", seat_id=next_seat.id)
    assert await bench.step(game.id) == "seat"
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=gm.id)
    await bench.turns.run(game.id, gm.id)
    session = await bench.env.repos.conversation_windows.get(gm.id)
    messages = ModelMessagesTypeAdapter.validate_json(session.messages_json)
    payload = json.loads([p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart)][-1])
    assert [e["kind"] for e in payload["events"]][:2] == ["system", "roll"]
    assert {e["kind"] for e in payload["events"][2:]} <= {"speech", "action"} and len(payload["events"]) > 2
    assert "Take a short break." not in session.messages_json and "Psst, the bell." not in session.messages_json


async def test_an_ai_seat_whose_floor_moves_on_while_it_writes_is_superseded_and_speaks_again_in_turn(
    bench, monkeypatch
):
    from fireside_agents.instance import AgentInstance
    from fireside_llm.testing import TestProviderControl
    from fireside_models.llm import Purpose
    from fireside_kernel.errors import DomainError, ErrorCode

    game = await bench.open(bench.human_gm())
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    prompts: list[str] = []

    def reply(messages, seed) -> str:
        prompts.append(messages[-1].content)
        return "<speech>Hold the lamp.</speech>"

    TestProviderControl.register_responder(Purpose.seat_turn, reply)
    write = AgentInstance.run

    async def meanwhile(self, **kwargs):
        result = await write(self, **kwargs)
        if len(prompts) == 1:
            # While Mara writes, the human GM asks Quinn for a roll, which goes ahead of her turn.
            async with bench.env.write():
                await bench.table.request_roll(game.id, quinn.id, "Spot the boat", formula="1d20")
        return result

    monkeypatch.setattr(AgentInstance, "run", meanwhile)
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id])
    with pytest.raises(DomainError) as superseded:
        async with bench.env.read():
            await bench.turns.run(game.id, mara.id)
    # The turn is superseded, as a voice fork's is, rather than failed: the worker runs the floor as it now stands and
    # shows no error. Nothing of it is published or stored, and Mara keeps her place behind the roll.
    assert superseded.value.code == ErrorCode.E_INTERRUPTED
    assert all(event.author_seat_id != mara.id for event in await bench.visible(game.id, None))
    async with bench.env.read() as repos:
        assert await repos.conversation_windows.get(mara.id) is None
        assert (await repos.games.get(game.id)).floor_queue == (
            RollAction(seat_id=quinn.id, formula="1d20", reason="Spot the boat"),
            SpeakAction(seat_id=mara.id),
            GmAction(),
        )
    assert await bench.step(game.id) == "roll"
    assert await bench.step(game.id) == "seat"
    # Her turn then runs again with the roll in view and is published.
    assert "roll" in [event["kind"] for event in json.loads(prompts[-1])["events"]]
    spoken = [event.text for event in await bench.visible(game.id, None) if event.author_seat_id == mara.id]
    assert spoken == ["Hold the lamp."]


async def test_compaction_restores_private_records_to_their_own_seat(bench):
    from pydantic_ai.messages import CompactionPart, ModelRequest, ModelResponse, TextPart, UserPromptPart

    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id, quinn.id])
    assert [await bench.step(game.id) for _ in range(3)] == ["seat", "judge", "seat"]
    async with bench.env.write():
        await bench.table.reveal(game.id, seats=[mara.id], title="Cipher", text="The private bell number is 712.")
        await bench.table.write_note(game.id, mara.id, "Privately promised the ferryman a silver piece.")
        await bench.table.reveal(game.id, seats=[quinn.id], title="Compass", text="The compass points to the mill.")
        for seat in (mara, quinn):
            session = await bench.env.repos.conversation_windows.get(seat.id)
            history = ModelMessagesTypeAdapter.validate_json(session.messages_json)
            for beat in range(12):
                history.extend(
                    [
                        ModelRequest(parts=[UserPromptPart(f"Beat {beat}. " + "A quiet evening. " * 80)]),
                        ModelResponse(parts=[TextPart("Wait.")]),
                    ]
                )
            await bench.env.repos.conversation_windows.put(
                seat.id,
                session.model_copy(update={"messages_json": ModelMessagesTypeAdapter.dump_json(history).decode()}),
            )
    summaries = {}
    for seat in (mara, quinn):
        bench.turns.agent_host.templates = ConfigTemplateSource(
            AgentsConfig(roles={seat.role: AgentRoleConfig(compact_trigger_tokens=1000)})
        )
        jobs = BackgroundJobs()
        await bench.take_turn(seat, jobs)
        await jobs.finish()
        session = await bench.env.repos.conversation_windows.get(seat.id)
        restored = ModelMessagesTypeAdapter.validate_json(session.messages_json)
        summaries[seat.name] = next(p.content for m in restored for p in m.parts if isinstance(p, CompactionPart))
    assert "private bell number is 712" in summaries["Mara"] and "ferryman" not in summaries["Mara"]
    assert "compass points to the mill" in summaries["Quinn"]
    assert "712" not in summaries["Quinn"] and "ferryman" not in summaries["Quinn"]
    assert "compass points to the mill" not in summaries["Mara"]


async def test_new_model_resumes_native_seat_history_without_prior_provider_reasoning(bench):
    from pydantic_ai.messages import ModelRequest, ModelResponse, ThinkingPart, ToolCallPart, ToolReturnPart

    game = await bench.open()
    seat = (await bench.seats(game.id))["Mara"]
    async with bench.env.write():
        await bench.table.call_on(game.id, [seat.id])
    await bench.turns.run(game.id, seat.id)
    session = await bench.env.repos.conversation_windows.get(seat.id)
    history = ModelMessagesTypeAdapter.validate_json(session.messages_json)
    history.extend(
        [
            ModelResponse(
                parts=[
                    ThinkingPart(
                        "provider-private reasoning", signature="previous-signature", provider_name="previous"
                    ),
                    ToolCallPart(
                        "write_note",
                        {"markdown": "Remember the gate."},
                        tool_call_id="portable-pair",
                        id="prior-provider-item",
                    ),
                ],
                provider_response_id="prior-provider-response",
            ),
            ModelRequest(parts=[ToolReturnPart("write_note", "Notebook saved.", tool_call_id="portable-pair")]),
        ]
    )
    async with bench.env.write():
        await bench.env.repos.conversation_windows.put(
            seat.id,
            session.model_copy(
                update={
                    "model_id": "previous:model",
                    "messages_json": ModelMessagesTypeAdapter.dump_json(history).decode(),
                }
            ),
        )
        await bench.table.call_on(game.id, [seat.id])
    await bench.turns.run(game.id, seat.id)
    resumed = await bench.env.repos.conversation_windows.get(seat.id)
    assert resumed.model_id == session.model_id
    assert resumed.messages_json.count("portable-pair") == 2
    assert "Remember the gate." in resumed.messages_json
    for value in ("previous-signature", "provider-private reasoning", "prior-provider-item", "prior-provider-response"):
        assert value not in resumed.messages_json


async def test_gm_retries_missing_handoff_and_only_selected_initiative_seat_acts(bench):
    from fireside_models.llm import Purpose
    from fireside_llm.testing import TestProviderControl

    game = await bench.open()
    seats = await bench.seats(game.id)
    requests = []

    def respond(messages, seed):
        last = messages[-1].content
        requests.append(last)
        if len(requests) == 1:
            return narration("Quinn acts first. What do you do?")
        if len(requests) == 2:
            assert "Call handoff once before you finish" in last and "never repeat one" in last
            return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Quinn"]}})
        return "Handed the floor to Quinn; the narration already asks."

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    await bench.turns.run(game.id, seats["GM"].id)
    assert len(requests) == 3
    assert (await bench.games.game(game.id)).floor_queue == (SpeakAction(seat_id=seats["Quinn"].id), GmAction())
    assert (await bench.games.next_step(game.id)).seat_id == seats["Quinn"].id
    # The narration written before the retry is the beat's, published once; the closing note stays private.
    events = await bench.visible(game.id, None)
    assert [e.text for e in events if e.kind == "narration"] == ["Quinn acts first. What do you do?"]
    assert not any("Handed the floor" in e.text for e in events)
    assert await bench.step(game.id) == "seat"
    assert (await bench.games.next_step(game.id)).kind == "gm"


@pytest.mark.parametrize(
    ("code", "result", "edits"),
    [
        (
            "set_doc('Mara', 'spell_slots', '2/4'); docs['Mara'].get('spell_slots')",
            "2/4",
            (CalcEdit(doc="Mara", key="spell_slots", value="2/4"),),
        ),
        (
            "sentinel_hp = 7 - rolls[-1]; set_doc('Mara', 'hp', sentinel_hp); sentinel_hp",
            -2,
            (CalcEdit(doc="Mara", key="hp", value=-2),),
        ),
        ("doc = docs['Mara']; doc.update({'hp': 1}); doc['hp']", 1, ()),
        ("turns = rolls; turns.append(42); turns[-1]", 42, ()),
    ],
)
def test_calculator_reports_the_set_doc_calls_and_keeps_nothing_else(code, result, edits):
    documents, past = {"Mara": {"hp": 7}}, [9]
    answer = run_calculation(code, docs=documents, rolls=past)
    assert (answer.result, answer.edits, answer.error) == (result, edits, "")
    # The caller's live values stay as they were: only the table commits edits.
    assert documents == {"Mara": {"hp": 7}} and past == [9]
    assert run_calculation("docs['Mara'].setdefault('hp', 0)", docs=documents).result == 7


async def test_calculator_commits_the_set_doc_calls_and_reports_them(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    for code, expected in (
        ("temp = docs['Mara'].copy(); temp['hp'] = 8; temp['hp']", []),
        (
            "hp = 7 - 9\nset_doc('Mara', 'spell_slots', '2/4')\nset_doc('Mara', 'wounds', hp)\nhp",
            [
                {"doc": "Mara", "key": "spell_slots", "previous": None, "value": "2/4"},
                {"doc": "Mara", "key": "wounds", "previous": None, "value": -2},
            ],
        ),
    ):
        calc, seq = await bench.table.prepare_calculation(game.id, code, "Check accounting")
        async with bench.env.write():
            event = await bench.table.record_calculation(game.id, calc, expected_seq=seq)
        assert event.detail.mechanics["committed_edits"] == expected
        assert event.visibility.kind == "gm_only"
    assert (await bench.env.repos.game_state.get(game.id, mara.entity_id, "spell_slots")).value == "2/4"
    assert (await bench.env.repos.game_state.get(game.id, mara.entity_id, "wounds")).value == -2
    # The table records each calculation once, behind the screen: no scalar result reaches the scene.
    calculations = [e for e in await bench.visible(game.id, None) if e.kind == "calculation"]
    assert [e.visibility.kind for e in calculations] == ["gm_only", "gm_only"]


async def test_private_delivery_receipts_identify_both_audiences_without_echoing_content(bench):
    from fireside_models.llm import Purpose
    from fireside_llm.testing import TestProviderControl
    from pydantic_ai.messages import ToolReturnPart

    game = await bench.open()
    seats = await bench.seats(game.id)
    async with bench.env.write():
        await bench.table.set_scene(game.id, title="Gate", members=[seats["Quinn"].id])
    steps = iter(
        [
            {"tool_name": "give_clue", "arguments": {"seats": ["Mara"], "title": "Code word", "text": "A red key."}},
            {"tool_name": "give_clue", "arguments": {"title": "Gate sign", "text": "Closed at dusk."}},
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Quinn"]}},
            narration("The gate is quiet."),
        ]
    )

    def reply(messages, seed):
        step = next(steps)
        return step if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, reply)
    await bench.turns.run(game.id, seats["GM"].id)
    session = await bench.env.repos.conversation_windows.get(seats["GM"].id)
    history = ModelMessagesTypeAdapter.validate_json(session.messages_json)
    receipts = [
        json.loads(p.content)
        for m in history
        for p in m.parts
        if isinstance(p, ToolReturnPart) and p.tool_name == "give_clue"
    ]
    private, public = receipts
    assert private["delivered_via"] == "private clue" and private["recipients"] == ["Mara"]
    assert private["next_narration"] == {"channel": "scene", "audience": ["GM", "Quinn"]}
    assert public == {"delivered_via": "public clue", "audience": ["GM", "Quinn"]}
    assert all(secret not in json.dumps(receipts) for secret in ("Code word", "A red key", "Closed at dusk"))
    reveals = [e for e in await bench.visible(game.id, None) if e.kind == "reveal"]
    assert [(e.text, e.visibility.kind) for e in reveals] == [("A red key.", "seats"), ("Closed at dusk.", "scene")]
    assert reveals[1].visibility.seat_ids == (seats["GM"].id, seats["Quinn"].id)
    assert "A red key." not in {e.text for e in await bench.visible(game.id, seats["Quinn"].id)}


async def test_gm_tools_use_the_shared_scene_and_reject_a_party_group(bench):
    from fireside_models.llm import Purpose
    from fireside_llm.testing import TestProviderControl
    from pydantic_ai.messages import ToolReturnPart

    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, oren = seats["GM"], seats["Oren"]
    turn = bench.turns
    tools = TurnTools(
        game, gm, {}, bench.table, turn.rule_tool_service, turn.transaction, 0, EventVisibility(kind="scene"), 0
    )
    catalogue = {tool.name: tool.parameters["properties"] for tool in tools.catalogue()}
    assert set(catalogue["update_scene"]) == {
        "title",
        "time",
        "place",
        "image",
        "add_members",
        "remove_members",
        "entry_cue",
    }
    assert [name for name, properties in catalogue.items() if "group" in properties] == []
    prompts = []
    steps = iter(
        [
            {"tool_name": "update_scene", "arguments": {"group": "tower", "title": "Tower"}},
            {
                "tool_name": "update_scene",
                "arguments": {"title": "Belfry", "add_members": ["Oren"], "remove_members": ["Mara"]},
            },
            {"tool_name": "read_doc", "arguments": {"ref": "Mara"}},
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Oren"]}},
            narration("Oren waits by the bell."),
        ]
    )

    def reply(messages, seed):
        prompts.append(messages[-1].content)
        step = next(steps)
        return step if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, reply)
    await bench.turns.run(game.id, gm.id)
    beat = json.loads(prompts[0])
    assert "group" not in beat
    assert [s["name"] for s in beat["scene"]["on_scene"]] == ["Mara", "Quinn"]
    assert [s["name"] for s in beat["scene"]["off_scene"]] == ["Oren"]
    # The model reads pydantic's own error for the argument it invented, through the failed tool result.
    assert "- group: Extra inputs are not permitted [type=extra_forbidden" in prompts[1]
    assert "entered: Oren" in prompts[2] and "left: Mara" in prompts[2]
    game = await bench.games.game(game.id)
    assert game.scene == Scene(title="Belfry") and game.floor_queue == (SpeakAction(seat_id=oren.id), GmAction())
    assert [s.on_scene for s in (await bench.seats(game.id)).values()] == [True, False, True, True]
    session = await bench.env.repos.conversation_windows.get(gm.id)
    returns = {
        p.tool_name: p.content
        for m in ModelMessagesTypeAdapter.validate_json(session.messages_json)
        for p in m.parts
        if isinstance(p, ToolReturnPart)
    }
    assert json.loads(returns["read_doc"])["seat"] == {"on_scene": False, "controller": "ai"}
    told = [e for e in await bench.visible(game.id, None) if e.kind == "narration"][-1]
    assert told.text == "Oren waits by the bell."
    assert told.visibility == EventVisibility(kind="scene", seat_ids=(gm.id, seats["Quinn"].id, oren.id))
    assert [e for e in await bench.visible(game.id, None) if e.kind == "scene"][-1].text == "Belfry"


async def test_an_active_floor_queue_ends_with_the_gm_and_only_ending_empties_it(bench):
    from fireside_kernel.errors import DomainError, ErrorCode
    from fireside_models.play import Game

    game = await bench.open(bench.me())
    seat = (await bench.seats(game.id))["Mara"].id
    assert game.floor_queue == (GmAction(),) and game.floor_head == GmAction() and game.waiting == ()
    # Neither a validated model nor a copy can hold a queue without the trailing sentinel.
    for bad in ((), (SpeakAction(seat_id=seat),), (GmAction(), SpeakAction(seat_id=seat)), (GmAction(), GmAction())):
        with pytest.raises(ValueError, match="floor queue ends with its only GM action"):
            game.model_copy(update={"floor_queue": bad})
        with pytest.raises(ValueError, match="floor queue ends with its only GM action"):
            Game.model_validate(game.model_dump() | {"floor_queue": bad})
    with pytest.raises(ValueError, match="An ended game has no floor queue"):
        game.model_copy(update={"status": "ended"})
    # The store refuses the same faults from a writer that bypasses the model.
    speak = json.dumps([{"kind": "speak", "seat_id": seat}])
    for queue, status in (("[]", "active"), (speak, "active"), ('[{"kind":"gm"}]', "ended"), ("oops", "active")):
        async with bench.env.write():
            with pytest.raises(DomainError) as refused:
                await bench.env.sql(
                    "UPDATE games SET floor_queue_json = ?, status = ? WHERE id = ?", (queue, status, game.id)
                )
            assert refused.value.code == ErrorCode.E_VALIDATION
    async with bench.env.write():
        await bench.table.call_on(game.id, [seat])
        await bench.table.request_roll(game.id, seat, "Listen", formula="1d6")
        ended = await bench.table.end(game.id, outcome="The bell falls silent.")
    assert (ended.status, ended.floor_queue, ended.floor_head) == ("ended", (), None)
    assert (await bench.games.game(game.id)).floor_queue == ()
    assert (await bench.games.next_step(game.id)).kind == "none"
    view = await bench.games.view(game.id, None)
    assert view.pending_roll is None and view.pending_speakers == ()


async def test_a_human_gm_deals_calls_and_rolls_onto_the_same_queue(bench):
    game = await bench.open(bench.human_gm(), bench.me("Mara"))
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]

    async def queue() -> list[tuple[str, str]]:
        names = {seat.id: seat.name for seat in seats.values()}
        return [
            (action.kind, "" if isinstance(action, GmAction) else names[action.seat_id])
            for action in (await bench.games.game(game.id)).floor_queue
        ]

    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id, quinn.id])
        first = await bench.table.request_roll(game.id, quinn.id, "Climb", formula="1d20", client_key="climb")
        await bench.table.request_roll(game.id, mara.id, "Listen", formula="1d6", target=4)
        # A retried request is the same request, not a second check.
        assert await bench.table.request_roll(game.id, quinn.id, "Climb", formula="1d20", client_key="climb") == first
    # Checks join the rolls already owed in request order, ahead of every queued speaker.
    assert await queue() == [("roll", "Quinn"), ("roll", "Mara"), ("speak", "Mara"), ("speak", "Quinn"), ("gm", "")]
    view = await bench.games.view(game.id, mara)
    # The table shows only the roll at the head; the next one appears when its turn comes.
    assert view.pending_roll is not None and view.pending_roll.seat_id == quinn.id
    assert view.pending_speakers == (mara.id, quinn.id)
    with pytest.raises(ValidationError, match="Another action comes before this seat's roll"):
        async with bench.env.write():
            await bench.table.roll(game.id, mara.id)
    with pytest.raises(ValidationError, match="waiting for a roll"):
        async with bench.env.write():
            await bench.table.pass_turn(game.id, mara.id)
    async with bench.env.write():
        # Calling on new speakers keeps the rolls still owed and replaces only the speakers.
        await bench.table.call_on(game.id, [quinn.id])
    assert await queue() == [("roll", "Quinn"), ("roll", "Mara"), ("speak", "Quinn"), ("gm", "")]
    # The AI seat's roll is the worker's to resolve even at a human GM's table; nothing else is.
    assert await bench.games.next_step(game.id) == Step(kind="roll", seat_id=quinn.id)
    assert await bench.step(game.id) == "roll"
    assert (await bench.games.view(game.id, mara)).pending_roll.seat_id == mara.id
    assert (await bench.games.next_step(game.id)).kind == "none"
    async with bench.env.write():
        cancelled = await bench.table.cancel_roll(game.id)
    assert cancelled.floor_queue == (SpeakAction(seat_id=quinn.id), GmAction())
    with pytest.raises(ValidationError, match="No roll is pending for this seat"):
        async with bench.env.write():
            await bench.table.roll(game.id, mara.id)
    async with bench.env.write():
        assert await bench.table.cancel_roll(game.id) == cancelled
    # A human GM is never judged, so the queue runs straight through and then simply waits for them.
    assert [await bench.step(game.id) for _ in range(2)] == ["seat", "none"]
    final = await bench.games.game(game.id)
    assert final.floor_queue == (GmAction(),) and final.channel.unjudged_seq == 0
    system = [e.text for e in await bench.visible(game.id, None) if e.kind == "system"]
    assert system == ["Quinn: Climb (1d20)", "Mara: Listen (1d6)", "The roll request was cancelled."]


async def test_a_seat_that_leaves_the_scene_loses_its_queued_and_suspended_actions(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn, oren = seats["Mara"], seats["Quinn"], seats["Oren"]
    async with bench.env.write():
        await bench.table.set_scene(game.id, add_members=[oren.id])
        await bench.table.call_on(game.id, [mara.id, quinn.id, oren.id])
        await bench.table.request_roll(game.id, quinn.id, "Hold the door", formula="1d20")
        await bench.table.request_roll(game.id, oren.id, "Slip away", formula="1d20")
        pruned = await bench.table.set_scene(game.id, remove_members=[quinn.id])
    assert pruned.floor_queue == (
        RollAction(seat_id=oren.id, formula="1d20", reason="Slip away"),
        SpeakAction(seat_id=mara.id),
        SpeakAction(seat_id=oren.id),
        GmAction(),
    )
    assert await bench.step(game.id) == "roll"
    # Mara speaks while Oren still waits, the judge steps in, and the rest of the queue is suspended as typed actions.
    from tests.support.jev import answer_floor

    answer_floor(0.9)
    assert [await bench.step(game.id) for _ in range(2)] == ["seat", "judge"]
    parked = await bench.games.game(game.id)
    assert parked.floor_queue == (GmAction(),)
    assert parked.channel.paused_queue == (SpeakAction(seat_id=oren.id),)
    assert "advisory evidence" in parked.channel.judge_reason
    async with bench.env.write():
        left = await bench.table.set_scene(game.id, remove_members=[oren.id])
    # The suspended seat left as well, so nothing is parked and no reason is carried into the GM's beat.
    assert left.channel.paused_queue == () and left.channel.judge_reason == ""
    assert left.floor_queue == (GmAction(),)


async def test_table_field_limits_reject_oversized_inputs_without_silent_truncation(bench):
    from fireside_play.limits import (
        MAX_ACTOR_NAME_CHARS,
        MAX_CALC_REASON_CHARS,
        MAX_CLUE_TITLE_CHARS,
        MAX_DIRECTOR_INSTRUCTION_CHARS,
        MAX_GAME_TITLE_CHARS,
        MAX_GM_PERSONA_CHARS,
        MAX_NOTE_CHARS,
        MAX_PROSE_CHARS,
        MAX_ROLL_BASIS_CHARS,
        MAX_ROLL_REASON_CHARS,
        MAX_SCENE_FIELD_CHARS,
        MAX_STATE_KEY_CHARS,
    )

    with pytest.raises(ValidationError):
        async with bench.env.write():
            await bench.games.open(bench.seeded.version_id, title="T" * (MAX_GAME_TITLE_CHARS + 1))
    with pytest.raises(ValidationError):
        async with bench.env.write():
            await bench.games.open(bench.seeded.version_id, gm_persona="P" * (MAX_GM_PERSONA_CHARS + 1))

    async with bench.env.write():
        game = await bench.games.open(
            bench.seeded.version_id,
            title="T" * MAX_GAME_TITLE_CHARS,
            gm_persona="P" * MAX_GM_PERSONA_CHARS,
            plans=[bench.human_gm()],
        )
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]

    # Boundary-length values are preserved intact without truncation.
    async with bench.env.write():
        clue = await bench.table.reveal(
            game.id, seats=[mara.id], title="C" * MAX_CLUE_TITLE_CHARS, text="X" * MAX_PROSE_CHARS
        )
        req = await bench.table.request_roll(
            game.id,
            mara.id,
            "R" * MAX_ROLL_REASON_CHARS,
            formula="1d20",
            basis="B" * MAX_ROLL_BASIS_CHARS,
        )
        await bench.table.cancel_roll(game.id)
        rolled = await bench.table.gm_roll(
            game.id,
            "A" * MAX_ACTOR_NAME_CHARS,
            "R" * MAX_ROLL_REASON_CHARS,
            formula="1d20",
            basis="B" * MAX_ROLL_BASIS_CHARS,
        )
        await bench.table.write_note(game.id, mara.id, "N" * MAX_NOTE_CHARS)
        await bench.table.set_scene(game.id, title="S" * MAX_SCENE_FIELD_CHARS, time="D" * MAX_SCENE_FIELD_CHARS)
        await bench.table.set_state(game.id, "Mara", "K" * MAX_STATE_KEY_CHARS, 1)
        await bench.table.request_director(game.id, "I" * MAX_DIRECTOR_INSTRUCTION_CHARS)
    assert game.gm_persona == "P" * MAX_GM_PERSONA_CHARS
    assert len(clue.detail.knowledge_title) == MAX_CLUE_TITLE_CHARS
    assert len(req.detail.mechanics["requested_roll"]["basis"]) == MAX_ROLL_BASIS_CHARS
    assert len(rolled.detail.roll.basis) == MAX_ROLL_BASIS_CHARS
    assert len(rolled.detail.roll.actor) == MAX_ACTOR_NAME_CHARS

    # Exceeding any field limit by even one character raises ValidationError instead of truncating.
    oversized = (
        lambda: bench.table.narrate(game.id, "X" * (MAX_PROSE_CHARS + 1)),
        lambda: bench.table.speak_as(game.id, "A" * (MAX_ACTOR_NAME_CHARS + 1), speech="Hi"),
        lambda: bench.table.reveal(game.id, seats=[mara.id], title="C" * (MAX_CLUE_TITLE_CHARS + 1), text="Clue"),
        lambda: bench.table.request_roll(game.id, mara.id, "R" * (MAX_ROLL_REASON_CHARS + 1), formula="1d20"),
        lambda: bench.table.request_roll(
            game.id, mara.id, "Check", formula="1d20", basis="B" * (MAX_ROLL_BASIS_CHARS + 1)
        ),
        lambda: bench.table.gm_roll(game.id, "Guard", "R" * (MAX_ROLL_REASON_CHARS + 1), formula="1d20"),
        lambda: bench.table.gm_roll(game.id, "Guard", "Check", formula="1d20", basis="B" * (MAX_ROLL_BASIS_CHARS + 1)),
        lambda: bench.table.write_note(game.id, mara.id, "N" * (MAX_NOTE_CHARS + 1)),
        lambda: bench.table.set_scene(game.id, title="S" * (MAX_SCENE_FIELD_CHARS + 1)),
        lambda: bench.table.set_scene(game.id, time="D" * (MAX_SCENE_FIELD_CHARS + 1)),
        lambda: bench.table.set_state(game.id, "Mara", "K" * (MAX_STATE_KEY_CHARS + 1), 1),
        lambda: bench.table.request_director(game.id, "I" * (MAX_DIRECTOR_INSTRUCTION_CHARS + 1)),
        lambda: bench.table.whisper(game.id, mara.id, "W" * (MAX_PROSE_CHARS + 1), sender=gm.id),
    )
    for call in oversized:
        with pytest.raises(ValidationError):
            async with bench.env.write():
                await call()
    with pytest.raises(ValidationError):
        await bench.table.prepare_calculation(game.id, "1 + 1", "R" * (MAX_CALC_REASON_CHARS + 1))


async def test_the_gm_persona_is_written_once_when_the_game_opens(bench):
    async with bench.env.write():
        game = await bench.games.open(
            bench.seeded.version_id, gm_persona="  Dry, brisk and fair.  ", plans=[bench.human_gm(), bench.me()]
        )
    assert game.gm_persona == "Dry, brisk and fair."
    mara = (await bench.seats(game.id))["Mara"]
    async with bench.env.write() as repos:
        await bench.table.set_scene(game.id, title="The pier", time="Midnight")
        await bench.table.set_pace(game.id, "paused")
        await bench.table.write_director_brief(game.id, "## Now\nThe pier.", through_seq=0)
        await bench.table.set_state(game.id, "Mara", "bells", 4)
        await bench.table.write_note(game.id, mara.id, "Watch the ledger.")
        # Whatever persona a writer's copy of the game carries, saving stores only what play changes.
        playing = await repos.games.get(game.id)
        assert playing is not None
        await repos.games.save(playing.model_copy(update={"gm_persona": "Warm, wry and patient."}))
        await bench.table.end(game.id, outcome="The harbor sleeps.")
    async with bench.env.read():
        ended = await bench.games.game(game.id)
    assert (ended.status, ended.pace, ended.scene.title) == ("ended", "paused", "The pier")
    assert ended.gm_persona == "Dry, brisk and fair."


async def test_a_stored_gm_persona_reads_back_for_the_gm_and_the_owner_in_play_and_review(bench):
    game = await bench.open(bench.human_gm(), bench.me())
    # A game opened by an earlier build may hold a persona its desk rewrote mid-game; the table shows what it stored.
    stored = "Warm, wry and patient."
    async with bench.env.write():
        await bench.env.sql("UPDATE games SET gm_persona = ? WHERE id = ?", (stored, game.id))
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]

    async def personas() -> tuple[str | None, ...]:
        """What the GM, an observing owner, a seated owner and an invited player read."""
        async with bench.env.read():
            views = (
                await bench.games.view(game.id, gm),
                await bench.games.view(game.id, None),
                await bench.games.view(game.id, mara, owner=True),
                await bench.games.view(game.id, mara),
            )
        return tuple(view.gm_persona for view in views)

    assert await personas() == (stored, stored, stored, None)
    async with bench.env.write():
        await bench.table.end(game.id, outcome="The harbor sleeps.")
    assert await personas() == (stored, stored, stored, None)
