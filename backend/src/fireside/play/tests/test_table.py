import inspect
import json
from dataclasses import replace

import pytest
from fireside_kernel.errors import ValidationError
from fireside.models.play import CalcResult, EventVisibility, Scene, Step
from fireside.play.service.agent_tools import TurnTools
from fireside.play.service.replays import ReplayService
from fireside.play.calculator import APPLY_PATTERN, run_calculation
from fireside.play.dice import parse_formula, roll_check
from tests.support.env import SECRET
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


def test_calculator_has_only_deterministic_inputs():
    assert run_calculation("rolls[-1] + int(docs['Mara']['hp'])", rolls=[7], docs={"Mara": {"hp": 10}}).result == 17
    for code in ("roll(6)", "dice('2d6')", "import random\nrandom.random()"):
        assert run_calculation(code).error


def test_the_documented_calculation_pattern_is_top_level_python_that_runs():
    tool = inspect.getdoc(TurnTools.calculate)
    hint = run_calculation("rolls.append(1)", rolls=[3]).error
    assert APPLY_PATTERN in tool and APPLY_PATTERN in hint
    # Neither text asks for a return statement: the value is the final expression, or the variable result.
    assert "return" not in tool and "return" not in hint
    assert "final expression" in tool and "final expression" in hint
    assert "without imports" in tool and "None clears the runtime value" in tool and "None clears" in hint
    assert "totals of past rolls" in tool
    docs, applied = {"Mara": {"hp": 10}}, {"result": 7, "apply": [{"doc": "Mara", "key": "hp", "value": 7}]}
    for code in (
        f"ref, key = 'Mara', 'hp'\nvalue = docs[ref][key] - rolls[-1]\n{APPLY_PATTERN}",
        f"ref, key = 'Mara', 'hp'\nvalue = docs[ref][key] - rolls[-1]\nresult = {APPLY_PATTERN}",
    ):
        compile(code, "<calculation>", "exec")  # Valid module-level Python, unlike a top-level return.
        assert run_calculation(code, docs=docs, rolls=[3]) == CalcResult(code=code, result=applied)
    with pytest.raises(SyntaxError, match="'return' outside function"):
        compile(f"value = 1\nreturn {APPLY_PATTERN}", "<calculation>", "exec")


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


async def test_frozen_state_calculation_and_synchronous_roll(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    a, b = seats["Mara"], seats["Quinn"]
    before = await bench.games.version(game)
    async with bench.env.write():
        first = await bench.table.request_roll(game.id, b.id, "Inspect", formula="2d20kh1+3", target=10)
        assert first.detail.roll.value == 13
        await bench.table.request_roll(game.id, a.id, "Listen", formula="1d6", target=4)
    assert (await bench.games.next_step(game.id, force=True)).kind == "none"
    async with bench.env.write():
        await bench.table.roll(game.id, a.id)
    calc, seq = await bench.table.prepare_calculation(
        game.id, "{'apply':[{'doc':'Mara','key':'hp','value':docs['Mara']['hp']-3}]}", "Wound"
    )
    async with bench.env.write():
        event = await bench.table.record_calculation(game.id, calc, expected_seq=seq, client_key="hit")
        again = await bench.table.record_calculation(game.id, calc, expected_seq=seq, client_key="hit")
    assert event == again
    assert (await bench.env.repos.game_state.get(game.id, a.entity_id, "hp")).value == 7
    assert (await bench.games.version(game)).content == before.content
    assert not [e for e in await bench.visible(game.id, b.id) if e.detail.state and e.detail.state.seat_id == a.id]
    calc, seq = await bench.table.prepare_calculation(game.id, "1+1", "Test")
    async with bench.env.write():
        await bench.table.narrate(game.id, "Time passes.")
    with pytest.raises(ValidationError, match="State changed"):
        async with bench.env.write():
            await bench.table.record_calculation(game.id, calc, expected_seq=seq)


async def test_independent_history_and_incremental_round(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, a, b = seats["GM"], seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    first = await bench.env.repos.seat_agent_sessions.get(gm.id)
    assert first and ModelMessagesTypeAdapter.validate_json(first.messages_json)
    async with bench.env.write():
        await bench.table.reveal(game.id, seats=[a.id], text="Private clue: raven")
    # Each seat that speaks while others still wait is judged before the queue continues.
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "gm"
    latest = await bench.env.repos.seat_agent_sessions.get(gm.id)
    assert json.loads(latest.messages_json)[: len(json.loads(first.messages_json))] == json.loads(first.messages_json)
    assert latest.last_synced_seq > first.last_synced_seq
    assert "Private clue: raven" in (await bench.env.repos.seat_agent_sessions.get(a.id)).messages_json
    assert "Private clue: raven" not in (await bench.env.repos.seat_agent_sessions.get(b.id)).messages_json
    assert SECRET not in (await bench.env.repos.seat_agent_sessions.get(a.id)).messages_json
    async with bench.env.write():
        await bench.table.assign(game.id, a.id, bench.me().occupant)
        await bench.table.write_note(game.id, a.id, "Remember the raven.")
        await bench.table.call_on(game.id, [a.id, b.id])
        await bench.table.post(game.id, a.id, speech="I will return.")
        await bench.table.assign(game.id, a.id, a.occupant.model_copy(update={}))
        await bench.table.call_on(game.id, [a.id])
    assert await bench.step(game.id) == "judge"
    assert await bench.step(game.id) == "seat"
    session = await bench.env.repos.seat_agent_sessions.get(a.id)
    assert "Remember the raven." in session.messages_json and "I will return." in session.messages_json


async def test_pass_turn_removes_only_the_current_speaker_without_an_event(bench):
    game = await bench.open(bench.me("Mara"))
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id, quinn.id])
    before = await bench.visible(game.id, None)
    async with bench.env.write():
        with pytest.raises(ValidationError, match="not this seat's turn"):
            await bench.table.pass_turn(game.id, quinn.id)
        passed = await bench.table.pass_turn(game.id, mara.id)
    assert passed.pending_speakers == (quinn.id,)
    assert await bench.visible(game.id, None) == before
    # A pass publishes nothing, so the next AI seat speaks without a channel judgment.
    assert await bench.games.next_step(game.id) == Step(kind="seat", seat_id=quinn.id)
    assert await bench.step(game.id) == "seat"
    assert (await bench.games.next_step(game.id)).kind == "gm"
    with pytest.raises(ValidationError, match="not this seat's turn"):
        async with bench.env.write():
            await bench.table.pass_turn(game.id, mara.id)


async def test_human_roll_interrupts_the_queue_and_side_channels_stay_off_stage(bench):
    from pydantic_ai.messages import UserPromptPart

    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, human, next_seat = seats["GM"], seats["Mara"], seats["Quinn"]
    await bench.turns.run(game.id, gm.id)
    async with bench.env.write():
        await bench.table.call_on(game.id, [next_seat.id])
        await bench.table.request_roll(game.id, human.id, "Listen", formula="1d6")
    assert (await bench.games.next_step(game.id, force=True)).kind == "none"
    async with bench.env.write():
        await bench.table.roll(game.id, human.id)
        await bench.table.table_talk(game.id, "Take a short break.", sender=human.id)
        await bench.table.whisper(game.id, human.id, "Psst, the bell.", sender=human.id)
    assert (await bench.games.next_step(game.id)).kind == "gm"
    await bench.turns.run(game.id, gm.id)
    session = await bench.env.repos.seat_agent_sessions.get(gm.id)
    messages = ModelMessagesTypeAdapter.validate_json(session.messages_json)
    payload = json.loads([p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart)][-1])
    assert [e["kind"] for e in payload["events"]] == ["system", "roll"]
    assert "Take a short break." not in session.messages_json and "Psst, the bell." not in session.messages_json
    assert (await bench.games.next_step(game.id)).seat_id == next_seat.id


async def test_compaction_restores_private_records_to_their_own_seat(bench):
    from pydantic_ai.messages import CompactionPart, ModelRequest, ModelResponse, TextPart, UserPromptPart

    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id, quinn.id])
    await bench.turns.run(game.id, mara.id)
    await bench.turns.run(game.id, quinn.id)
    async with bench.env.write():
        await bench.table.reveal(game.id, seats=[mara.id], title="Cipher", text="The private bell number is 712.")
        await bench.table.write_note(game.id, mara.id, "Privately promised the ferryman a silver piece.")
        await bench.table.reveal(game.id, seats=[quinn.id], title="Compass", text="The compass points to the mill.")
        for seat in (mara, quinn):
            session = await bench.env.repos.seat_agent_sessions.get(seat.id)
            history = ModelMessagesTypeAdapter.validate_json(session.messages_json)
            for beat in range(12):
                history.extend(
                    [
                        ModelRequest(parts=[UserPromptPart(f"Beat {beat}. " + "A quiet evening. " * 80)]),
                        ModelResponse(parts=[TextPart("Wait.")]),
                    ]
                )
            await bench.env.repos.seat_agent_sessions.put(
                session.model_copy(update={"messages_json": ModelMessagesTypeAdapter.dump_json(history).decode()})
            )
    summaries = {}
    for seat in (mara, quinn):
        assert await bench.turns.compact(game.id, seat.id)
        session = await bench.env.repos.seat_agent_sessions.get(seat.id)
        restored = ModelMessagesTypeAdapter.validate_json(session.messages_json)
        summaries[seat.name] = next(p.content for m in restored for p in m.parts if isinstance(p, CompactionPart))
    assert "private bell number is 712" in summaries["Mara"] and "ferryman" in summaries["Mara"]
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
    session = await bench.env.repos.seat_agent_sessions.get(seat.id)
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
        await bench.env.repos.seat_agent_sessions.put(
            session.model_copy(
                update={
                    "model_id": "previous:model",
                    "messages_json": ModelMessagesTypeAdapter.dump_json(history).decode(),
                }
            )
        )
        await bench.table.call_on(game.id, [seat.id])
    await bench.turns.run(game.id, seat.id)
    resumed = await bench.env.repos.seat_agent_sessions.get(seat.id)
    assert resumed.model_id == session.model_id
    assert resumed.messages_json.count("portable-pair") == 2
    assert "Remember the gate." in resumed.messages_json
    for value in ("previous-signature", "provider-private reasoning", "prior-provider-item", "prior-provider-response"):
        assert value not in resumed.messages_json


async def test_gm_retries_missing_handoff_and_only_selected_initiative_seat_acts(bench):
    from fireside.models.llm import Purpose
    from fireside.llm.testing import TestProviderControl

    game = await bench.open()
    seats = await bench.seats(game.id)
    requests = []

    def respond(messages, seed):
        last = messages[-1].content
        requests.append(last)
        if len(requests) == 1:
            return "Quinn acts first. What do you do?"
        if len(requests) == 2:
            assert "call_on" in last
            return json.dumps({"tool_name": "call_on", "arguments": {"seats": ["Quinn"]}})
        return "Quinn, what do you do?"

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    await bench.turns.run(game.id, seats["GM"].id)
    assert len(requests) == 3
    assert (await bench.games.game(game.id)).pending_speakers == (seats["Quinn"].id,)
    assert (await bench.games.next_step(game.id)).seat_id == seats["Quinn"].id
    events = await bench.visible(game.id, seats["Mara"].id)
    assert [e.text for e in events if e.kind == "narration"] == ["Quinn, what do you do?"]
    assert await bench.step(game.id) == "seat"
    assert (await bench.games.next_step(game.id)).kind == "gm"


@pytest.mark.parametrize(
    "code",
    [
        "state['seats']['Mara']['spell_slots'] = '2/4'; state['seats']['Mara']['spell_slots']",
        "state['game']['sentinel_hp'] = 7 - rolls[-1]; state['game']['sentinel_hp']",
        "doc = docs['Mara']; doc.update({'hp': 1}); doc['hp']",
        "turns = rolls; turns.append(42); turns[-1]",
    ],
)
def test_calculator_reports_attempted_input_writes_and_how_to_commit(code):
    documents, shared, past = {"Mara": {"hp": 7}}, {"seats": {"Mara": {"spell_slots": "3/4"}}, "game": {}}, [9]
    answer = run_calculation(code, docs=documents, state=shared, rolls=past)
    assert answer.result is None and "read-only inputs" in answer.error and "'apply'" in answer.error
    assert documents["Mara"]["hp"] == 7 and shared == {"seats": {"Mara": {"spell_slots": "3/4"}}, "game": {}}
    assert past == [9]
    assert run_calculation("docs['Mara'].setdefault('hp', 0)", docs=documents).result == 7


async def test_calculator_accepts_local_mutations_and_reports_committed_edits(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    seq = await bench.env.repos.game_events.last_seq(game.id)
    with pytest.raises(ValidationError, match="read-only inputs"):
        await bench.table.prepare_calculation(game.id, "state['sentinel_hp'] = -2; -2", "Apply damage")
    assert await bench.env.repos.game_events.last_seq(game.id) == seq
    for code, expected in (
        ("temp = docs['Mara'].copy(); temp['hp'] = 8; temp['hp']", []),
        (
            """hp = 7 - 9
edits = [{'doc':'Mara','key':'spell_slots','value':'2/4'}]
edits.append({'key':'sentinel_hp','value':hp})
{'result':hp, 'apply':edits}""",
            [
                {"doc": "Mara", "key": "spell_slots", "previous": None, "value": "2/4"},
                {"key": "sentinel_hp", "previous": None, "value": -2},
            ],
        ),
    ):
        calc, seq = await bench.table.prepare_calculation(game.id, code, "Check accounting")
        async with bench.env.write():
            event = await bench.table.record_calculation(game.id, calc, expected_seq=seq)
        assert event.detail.mechanics["committed_edits"] == expected
    assert (await bench.env.repos.game_state.get(game.id, mara.entity_id, "spell_slots")).value == "2/4"
    assert (await bench.env.repos.game_state.get(game.id, "", "sentinel_hp")).value == -2


async def test_private_delivery_receipts_identify_both_audiences_without_echoing_content(bench):
    from fireside.models.llm import Purpose
    from fireside.llm.testing import TestProviderControl
    from pydantic_ai.messages import ToolReturnPart

    game = await bench.open()
    seats = await bench.seats(game.id)
    async with bench.env.write():
        await bench.table.set_scene(game.id, title="Gate", members=[seats["Quinn"].id])
    steps = iter(
        [
            {"tool_name": "give_clue", "arguments": {"seats": ["Mara"], "title": "Code word", "text": "A red key."}},
            {"tool_name": "give_clue", "arguments": {"title": "Gate sign", "text": "Closed at dusk."}},
            {"tool_name": "call_on", "arguments": {"seats": ["Quinn"]}},
            "The gate is quiet.",
        ]
    )

    def reply(messages, seed):
        step = next(steps)
        return step if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, reply)
    await bench.turns.run(game.id, seats["GM"].id)
    session = await bench.env.repos.seat_agent_sessions.get(seats["GM"].id)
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
    from fireside.models.llm import Purpose
    from fireside.llm.testing import TestProviderControl
    from pydantic_ai.messages import ToolReturnPart

    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, oren = seats["GM"], seats["Oren"]
    turn = bench.turns
    tools = TurnTools(
        game, gm, {}, bench.table, turn.rule_tool_service, turn.transaction, 0, EventVisibility(kind="scene"), 0
    )
    catalogue = {tool.name: tool.parameters["properties"] for tool in tools.catalogue()}
    assert set(catalogue["update_scene"]) == {"title", "time", "place", "image", "add_members", "remove_members"}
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
            {"tool_name": "call_on", "arguments": {"seats": ["Oren"]}},
            "Oren waits by the bell.",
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
    assert "Unknown argument group" in prompts[1]
    assert "entered: Oren" in prompts[2] and "left: Mara" in prompts[2]
    game = await bench.games.game(game.id)
    assert game.scene == Scene(title="Belfry") and game.pending_speakers == (oren.id,)
    assert [s.on_scene for s in (await bench.seats(game.id)).values()] == [True, False, True, True]
    session = await bench.env.repos.seat_agent_sessions.get(gm.id)
    returns = {
        p.tool_name: p.content
        for m in ModelMessagesTypeAdapter.validate_json(session.messages_json)
        for p in m.parts
        if isinstance(p, ToolReturnPart)
    }
    assert json.loads(returns["read_doc"])["seat"] == {"on_scene": False, "controller": "ai"}
    narration = [e for e in await bench.visible(game.id, None) if e.kind == "narration"][-1]
    assert narration.text == "Oren waits by the bell."
    assert narration.visibility == EventVisibility(kind="scene", seat_ids=(gm.id, seats["Quinn"].id, oren.id))
    assert [e for e in await bench.visible(game.id, None) if e.kind == "scene"][-1].text == "Belfry"
