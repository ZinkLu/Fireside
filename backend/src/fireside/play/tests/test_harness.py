"""The play harness: beats, the channel judge, the backstage Director, compaction and the converged tools."""

from __future__ import annotations

import asyncio
import json

import pytest
from fireside_kernel.errors import ValidationError
from pydantic_ai.messages import CompactionPart, ModelMessagesTypeAdapter, ModelRequest, ModelResponse, TextPart
from pydantic_ai.messages import UserPromptPart

from fireside.agents.config import AgentsConfig
from fireside.agents.defaults import default_template
from fireside.agents.instance import AgentInstance
from fireside.agents.tools import TurnDeps
from fireside.llm.purposes import slot_for
from fireside.llm.testing import TestProviderControl
from fireside.models.agents import HarnessSettings
from fireside.models.ids import EntityId, RuleSnapshotId
from fireside.models.llm import CHEAP_PURPOSES, CallContext, ModelSlot, Purpose
from fireside.models.play import EventVisibility, StateItem, Step
from fireside.models.rule import DocumentTypeSchema, PropertySchema, RuleSnapshot
from fireside.play.beats import draft_beats, split_beats
from fireside.play.config import PlayConfig
from fireside.play.prompts import GM_BASE
from fireside.play.service.agent_tools import TurnTools, document_index
from fireside.play.service.director import DirectorService
from fireside.store.orm.session import close_current_session, get_current_session
from sqlalchemy import text

STAGE_TOOLS = [
    "search_docs",
    "read_doc",
    "roll_dice",
    "request_player_roll",
    "calculate",
    "update_scene",
    "npc_speak",
    "give_clue",
    "call_on",
    "write_note",
    "notify_director",
    "end_game",
]


def _deps(game_id, seat_id) -> TurnDeps:
    return TurnDeps(role="gm", ctx=CallContext(game_id=game_id, seat_id=seat_id), config=AgentsConfig())


async def _tools(bench, game_id, seat_name: str = "GM", *, role=None) -> TurnTools:
    seat = (await bench.seats(game_id))[seat_name]
    async with bench.env.read() as repos:
        game = await bench.games.game(game_id)
        content = (await bench.games.version(game)).content
        vis = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game_id)
    turns = bench.turns
    return TurnTools(
        game, seat, content, bench.table, turns.rule_tool_service, turns.transaction, last, vis, last, role=role
    )


def _reply(*steps):
    queue = list(steps)

    def respond(messages, seed):
        step = queue.pop(0) if queue else "The scene settles."
        return step if isinstance(step, str) else json.dumps(step)

    return respond


async def _inflate(bench, seat_id, beats: int = 12) -> str:
    async with bench.env.write():
        session = await bench.env.repos.seat_agent_sessions.get(seat_id)
        history = ModelMessagesTypeAdapter.validate_json(session.messages_json)
        for beat in range(beats):
            history.extend(
                [
                    ModelRequest(parts=[UserPromptPart(f"Beat {beat}: " + "The tower has a bell. " * 60)]),
                    ModelResponse(parts=[TextPart(f"Decision {beat}.")]),
                ]
            )
        inflated = ModelMessagesTypeAdapter.dump_json(history).decode()
        await bench.env.repos.seat_agent_sessions.put(session.model_copy(update={"messages_json": inflated}))
    return inflated


# ---------------------------------------------------------------- beats


def test_standalone_delimiter_lines_split_beats_and_leave_clean_markdown():
    text = "The bell tolls.\n///\nSnow falls.\n\nA letter reads:\n---\nCome alone.\n  ///  \n\nWhat do you do?\n///"
    clean, beats = split_beats(text)
    assert beats == ("The bell tolls.", "Snow falls.\n\nA letter reads:\n---\nCome alone.", "What do you do?")
    assert clean == "The bell tolls.\n\nSnow falls.\n\nA letter reads:\n---\nCome alone.\n\nWhat do you do?"
    # Inline slashes, paths and Markdown rules are prose, not boundaries.
    assert split_beats("a /// b\n---\n//c") == ("a /// b\n---\n//c", ("a /// b\n---\n//c",))
    assert split_beats("///\n\n///") == ("", ())


def test_drafts_hold_back_a_trailing_line_that_may_become_a_delimiter():
    for partial in ("/", "//", "///", "  //"):
        assert draft_beats(f"One.\n{partial}") == ("One.", ("One.",))
    assert draft_beats("One.\n///\nTw") == ("One.\n\nTw", ("One.", "Tw"))
    assert draft_beats("One.\n/ndex") == ("One.\n/ndex", ("One.\n/ndex",))
    assert draft_beats("//") == ("", ())


async def test_committed_prose_carries_beats_and_clean_markdown(bench):
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    async with bench.env.write():
        narration = await bench.table.narrate(game.id, "The bell tolls.\n///\nSnow falls on the square.")
        await bench.table.call_on(game.id, [mara.id])
        (speech,) = await bench.table.post(game.id, mara.id, speech="Wait.\n///\nListen.")
        (extra,) = await bench.table.speak_as(game.id, "Ferryman", speech="Hurry.")
    assert (narration.text, narration.detail.beats) == (
        "The bell tolls.\n\nSnow falls on the square.",
        ("The bell tolls.", "Snow falls on the square."),
    )
    assert (speech.text, speech.detail.beats) == ("Wait.\n\nListen.", ("Wait.", "Listen."))
    assert extra.detail.beats == ("Hurry.",)
    with pytest.raises(ValidationError):
        async with bench.env.write():
            await bench.table.narrate(game.id, "\n///\n")


async def test_ai_gm_narration_commits_clean_text_with_beats(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    (narration,) = [e for e in await bench.visible(game.id, None) if e.kind == "narration"]
    assert narration.detail.beats == (
        "The passage opens ahead.",
        "Cold air drifts up from below. What do you examine first?",
    )
    assert "///" not in narration.text


# ---------------------------------------------------------------- the channel judge


def test_the_judge_runs_on_the_cheap_slot():
    assert Purpose.channel_judge in CHEAP_PURPOSES
    assert slot_for(Purpose.channel_judge) == ModelSlot.cheap


async def test_channel_judge_runs_only_after_a_seat_spoke_while_others_wait(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    assert (await bench.games.game(game.id)).pending_speakers == (mara.id, quinn.id)
    judged = []

    def judge(messages, seed):
        judged.append(json.loads(messages[-1].content))
        return json.dumps({"decision": "continue_queue", "reason": "They are talking."})

    TestProviderControl.register_responder(Purpose.channel_judge, judge)
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    assert await bench.step(game.id) == "seat"
    # The queue is empty now, so the GM answers without another judgment.
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=seats["GM"].id)
    (prompt,) = judged
    assert prompt["speaker"] == "Mara" and prompt["next"] == "Quinn"
    assert prompt["turn"] == ["speech: I examine the passage before moving forward."]
    assert set(prompt) == {"scene", "speaker", "turn", "next"}
    speech = next(e for e in await bench.visible(game.id, None) if e.author_seat_id == mara.id)
    assert (await bench.games.game(game.id)).channel.judged_seq == speech.seq


async def test_gm_intervention_suspends_the_queue_until_the_gm_answers(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    quinn = seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    TestProviderControl.register_responder(
        Purpose.channel_judge,
        lambda messages, seed: json.dumps({"decision": "gm_intervene", "reason": "Mara forces the door."}),
    )
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    held = await bench.games.game(game.id)
    assert held.pending_speakers == ()
    assert (held.channel.paused_queue, held.channel.judge_reason) == ((quinn.id,), "Mara forces the door.")
    prompts = []

    def gm(messages, seed):
        prompts.append(messages[-1].content)
        if len(prompts) == 1:
            return json.dumps({"tool_name": "call_on", "arguments": {"seats": ["Quinn"]}})
        return "The door gives way.\n///\nQuinn, what now?"

    TestProviderControl.register_responder(Purpose.gm_turn, gm)
    assert await bench.step(game.id) == "gm"
    delta = json.loads(prompts[0])
    assert (delta["paused_queue"], delta["judge_reason"]) == (["Quinn"], "Mara forces the door.")
    resumed = await bench.games.game(game.id)
    assert resumed.pending_speakers == (quinn.id,)
    assert (resumed.channel.paused_queue, resumed.channel.judge_reason) == ((), "")


async def test_failed_judgment_keeps_the_queue_moving(bench):
    game = await bench.open()
    quinn = (await bench.seats(game.id))["Quinn"]
    assert await bench.step(game.id) == "gm"
    TestProviderControl.register_responder(Purpose.channel_judge, lambda messages, seed: "I cannot decide.")
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert after.pending_speakers == (quinn.id,) and after.channel.paused_queue == ()
    assert after.channel.judged_seq == await bench.env.repos.game_events.last_seq(game.id)
    assert await bench.step(game.id) == "seat"


async def test_a_pass_publishes_nothing_and_is_never_judged(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    TestProviderControl.register_responder(
        Purpose.seat_turn, _reply({"tool_name": "pass_turn", "arguments": {"reason": "Nothing to add yet."}})
    )
    before = await bench.visible(game.id, None)
    assert await bench.step(game.id) == "seat"
    assert await bench.visible(game.id, None) == before
    assert await bench.games.next_step(game.id) == Step(kind="seat", seat_id=quinn.id)
    assert "Nothing to add yet." not in json.dumps([e.text for e in before])
    assert (await bench.games.game(game.id)).pending_speakers == (quinn.id,)
    assert not [e for e in await bench.visible(game.id, None) if e.author_seat_id == mara.id]


async def test_the_human_floor_stops_the_chain_and_the_judge_only_runs_for_an_ai_gm(bench):
    game = await bench.open(bench.me("Quinn"))
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    assert await bench.step(game.id) == "seat"
    # Quinn's human controller holds the floor: nothing runs, not even the judge.
    assert await bench.games.next_step(game.id, force=True) == Step()
    human_gm = await bench.open(bench.human_gm())
    hg_seats = await bench.seats(human_gm.id)
    async with bench.env.write():
        await bench.table.call_on(human_gm.id, [hg_seats["Mara"].id, hg_seats["Quinn"].id])
    assert await bench.step(human_gm.id) == "seat"
    assert await bench.games.next_step(human_gm.id) == Step(kind="seat", seat_id=hg_seats["Quinn"].id)
    assert mara.id != quinn.id


# ---------------------------------------------------------------- the backstage Director


async def test_director_opens_ai_games_and_writes_only_the_brief(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm = seats["GM"]
    director = await bench.env.load(DirectorService)
    trigger = await director.due(game.id)
    assert trigger is not None and trigger.reason == "open"
    prepared = []

    def prep(messages, seed):
        prepared.append(messages[-1].content)
        if len(prepared) == 1:
            return json.dumps({"tool_name": "read_doc", "arguments": {"ref": "Mara"}})
        return "## Now\nOpen at the harbor."

    TestProviderControl.register_responder(Purpose.gm_prep, prep)
    before = await bench.games.game(game.id)
    content = (await bench.games.version(before)).content
    frozen = await bench.turns.gm_instructions(before, content, list(seats.values()), GM_BASE)
    await director.run(game.id, trigger)
    after = await bench.games.game(game.id)
    assert after.director_brief == "## Now\nOpen at the harbor."
    assert (after.scene, after.pending_speakers, after.pace) == (before.scene, before.pending_speakers, before.pace)
    assert (await bench.seats(game.id))["GM"].note == gm.note
    assert json.loads(prepared[0])["trigger"] == "open"
    (note,) = [e for e in await bench.visible(game.id, None) if e.kind == "note"]
    assert (note.author_seat_id, note.visibility.kind) == (None, "gm_only")
    assert note.detail.mechanics == {"document": "director_brief"}
    for seat in (seats["Mara"], seats["Quinn"], seats["Oren"]):
        assert note.id not in {e.id for e in await bench.visible(game.id, seat.id)}
    assert await director.due(game.id) is None
    # The refreshed brief reaches the GM as a turn delta, never through its frozen instructions.
    assert await bench.turns.gm_instructions(after, content, list(seats.values()), GM_BASE) == frozen
    prompts = []

    def gm_turn(messages, seed):
        prompts.append(messages[-1].content)
        return "The harbor bell rings."

    TestProviderControl.register_responder(Purpose.gm_turn, gm_turn)
    async with bench.env.write():
        await bench.table.call_on(game.id, [seats["Mara"].id])
    await bench.turns.run(game.id, gm.id)
    first = json.loads(prompts[0])
    assert first["director_brief_update"] == "## Now\nOpen at the harbor."
    assert all(event["kind"] != "note" for event in first["events"])
    prompts.clear()
    await bench.turns.run(game.id, gm.id)
    assert "director_brief_update" not in json.loads(prompts[0])


async def test_director_tools_are_read_only(bench):
    game = await bench.open()
    tools = await _tools(bench, game.id, role="director")
    assert [(t.name, t.terminal) for t in tools.catalogue()] == [("search_docs", False), ("read_doc", False)]


async def test_notify_director_queues_a_background_request(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    director = await bench.env.load(DirectorService)
    await director.run(game.id, await director.due(game.id))
    TestProviderControl.register_responder(
        Purpose.gm_turn,
        _reply(
            {"tool_name": "notify_director", "arguments": {"instruction": "They skipped the harbor; plan the mill."}},
            {"tool_name": "call_on", "arguments": {"seats": ["Mara"]}},
            "The mill looms over the river.",
        ),
    )
    await bench.turns.run(game.id, seats["GM"].id)
    trigger = await director.due(game.id)
    assert trigger is not None and trigger.reason == "request"
    assert trigger.instructions == ("They skipped the harbor; plan the mill.",)
    request = next(e for e in await bench.visible(game.id, None) if "director_request" in e.detail.mechanics)
    assert request.visibility.kind == "gm_only" and request.author_seat_id == seats["GM"].id
    prepared = []
    TestProviderControl.register_responder(
        Purpose.gm_prep, lambda messages, seed: prepared.append(messages[-1].content) or "## Now\nThe mill."
    )
    await director.run(game.id, trigger)
    assert json.loads(prepared[0])["instruction"] == "They skipped the harbor; plan the mill."
    assert (await bench.games.game(game.id)).director_brief == "## Now\nThe mill."
    assert await director.due(game.id) is None
    session = await bench.env.repos.seat_agent_sessions.get(seats["GM"].id)
    assert "director_request" not in session.messages_json.split("notify_director", 1)[0]


async def test_human_gm_director_is_advisory(bench):
    game = await bench.open(bench.human_gm())
    seats = await bench.seats(game.id)
    director = await bench.env.load(DirectorService)
    trigger = await director.due(game.id)
    assert trigger is not None and trigger.reason == "open"
    before = await bench.games.game(game.id)
    await director.run(game.id, trigger)
    after = await bench.games.game(game.id)
    assert after.director_brief.startswith("## Now")
    assert (after.scene, after.pending_speakers, after.pace) == (before.scene, before.pending_speakers, before.pace)
    async with bench.env.write():
        await bench.table.write_note(game.id, seats["GM"].id, "My own plan.")
    async with bench.env.read():
        gm_view = await bench.games.view(game.id, seats["GM"])
        mara_view = await bench.games.view(game.id, seats["Mara"])
    assert gm_view.gm is not None
    assert (gm_view.gm.director_brief, gm_view.gm.notes) == (after.director_brief, "My own plan.")
    assert mara_view.gm is None
    assert not [e for e in await bench.visible(game.id, seats["Mara"].id) if e.kind == "note"]
    async with bench.env.write():
        await bench.table.request_director(game.id, "Prepare the chase.")
    trigger = await director.due(game.id)
    assert trigger is not None and (trigger.reason, trigger.instructions) == ("request", ("Prepare the chase.",))


async def test_director_refreshes_after_scene_changes_and_periodically(bench, monkeypatch):
    game = await bench.open(bench.human_gm())
    director = await bench.env.load(DirectorService)
    await director.run(game.id, await director.due(game.id))
    async with bench.env.write():
        await bench.table.set_scene(game.id, title="Docks")
    # The opening sets its own first scene.
    assert await director.due(game.id) is None
    async with bench.env.write():
        await bench.table.narrate(game.id, "The fog lifts.")
        await bench.table.set_scene(game.id, title="Mill")
    trigger = await director.due(game.id)
    assert trigger is not None and trigger.reason == "scene"
    await director.run(game.id, trigger)
    assert await director.due(game.id) is None
    monkeypatch.setattr(director, "config", PlayConfig(director_period_events=5))
    async with bench.env.write():
        for line in ("One.", "Two.", "Three.", "Four."):
            await bench.table.narrate(game.id, line)
    assert await director.due(game.id) is None
    async with bench.env.write():
        await bench.table.narrate(game.id, "Five.")
    async with bench.env.read():
        trigger = await director.due(game.id)
    assert trigger is not None and trigger.reason == "periodic"


# ---------------------------------------------------------------- the converged tools


async def test_catalogues_match_the_settled_tool_surface(bench):
    game = await bench.open()
    gm_tools = await _tools(bench, game.id)
    seat_tools = await _tools(bench, game.id, "Mara")
    assert [t.name for t in gm_tools.catalogue()] == STAGE_TOOLS
    assert [t.name for t in gm_tools.catalogue() if t.terminal] == ["end_game"]
    assert [(t.name, t.terminal) for t in seat_tools.catalogue()] == [
        ("act", True),
        ("pass_turn", True),
        ("write_note", False),
    ]
    give_clue = next(t for t in gm_tools.catalogue() if t.name == "give_clue")
    assert set(give_clue.parameters["properties"]) == {"title", "text", "doc", "image", "seats"}
    assert give_clue.parameters.get("required", []) == []


async def test_search_docs_gates_unbound_sources_and_the_reference_lists_only_bound_ones(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    content = (await bench.games.version(game)).content
    index = document_index(content)
    found = json.loads(await tools.search_docs(deps, "harbor"))
    assert found["searched"] == ["module"]
    names = {index[row["ref"]].name for row in found["results"]}
    assert {"Mara", "Quinn", "Tavern"} <= names
    with pytest.raises(ValidationError, match="No rule source"):
        await tools.search_docs(deps, "harbor", "rule")
    with pytest.raises(ValidationError, match="No world source"):
        await tools.search_docs(deps, "harbor", "world")
    instructions = await bench.turns.gm_instructions(game, content, list(seats.values()), GM_BASE)
    reference = json.loads(instructions.split("Frozen adventure reference\n", 1)[1])
    assert reference["available_sources"] == {"module": "The Midnight Letter"}
    tags = {index[row["path"]].name: row.get("seat") for row in reference["directory"]}
    assert tags == {"Mara": "player", "Quinn": "player", "Oren": "npc", "Tavern": None, "Title Page": None}


async def test_read_doc_returns_live_attributes_and_seat_presence(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    async with bench.env.write():
        await bench.table.set_state(game.id, "Mara", "hp", 4)
    mara = json.loads(await tools.read_doc(deps, "Mara"))
    assert mara["attributes"]["hp"] == 4
    assert mara["seat"] == {"on_scene": True, "controller": "human"}
    assert json.loads(await tools.read_doc(deps, "Oren"))["seat"] == {"on_scene": False, "controller": "ai"}
    assert "seat" not in json.loads(await tools.read_doc(deps, "Tavern"))
    with pytest.raises(ValidationError, match="Unknown frozen document"):
        await tools.read_doc(deps, "rule:Combat")


async def test_npc_speak_redirects_seated_characters_with_recovery_steps(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    with pytest.raises(ValidationError) as present:
        await tools.npc_speak(deps, "Mara", speech="Hello.")
    assert "Mara is on scene" in present.value.message and "call_on" in present.value.message
    with pytest.raises(ValidationError) as away:
        await tools.npc_speak(deps, "Oren", speech="Psst.")
    assert "Oren is off scene" in away.value.message and "add_members=['Oren']" in away.value.message
    assert await tools.npc_speak(deps, "Ferryman", speech="All aboard.") == "Published."


async def test_update_scene_changes_presence_incrementally(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    events = len(await bench.visible(game.id, None))
    assert "entered: Oren" in await tools.update_scene(deps, add_members=["Oren"])
    on_scene = {n: s.on_scene for n, s in (await bench.seats(game.id)).items()}
    assert on_scene == {"GM": True, "Mara": True, "Quinn": True, "Oren": True}
    # A pure entrance adds no heading.
    assert len(await bench.visible(game.id, None)) == events
    assert "left: Mara" in await tools.update_scene(deps, title="Belfry", remove_members=["Mara"])
    on_scene = {n: s.on_scene for n, s in (await bench.seats(game.id)).items()}
    assert on_scene == {"GM": True, "Mara": False, "Quinn": True, "Oren": True}
    assert [e.text for e in await bench.visible(game.id, None) if e.kind == "scene"] == ["Belfry"]
    with pytest.raises(ValidationError):
        await tools.update_scene(deps, add_members=["Quinn"], remove_members=["Quinn"])


async def test_rolls_record_their_basis(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    hidden = json.loads(await tools.roll_dice(deps, "1d20+2", "Sentry", "Spot", basis="WIS 14 (+2)", target=12))
    assert hidden["basis"] == "WIS 14 (+2)"
    quinn = json.loads(
        await tools.request_player_roll(deps, "Quinn", "1d20+1", "Climb", basis="STR 12 (+1)", target=10)
    )
    assert quinn["basis"] == "STR 12 (+1)"
    assert await tools.request_player_roll(deps, "Mara", "1d20", "Listen", basis="WIS 10 (+0)") == (
        "Waiting for the human to roll."
    )
    assert (await bench.games.game(game.id)).pending_roll.basis == "WIS 10 (+0)"
    async with bench.env.write():
        rolled = await bench.table.roll(game.id, seats["Mara"].id)
    assert rolled.detail.roll.basis == "WIS 10 (+0)"


async def test_runtime_attributes_follow_the_rule_schema(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara, quinn, gm = seats["Mara"], seats["Quinn"], seats["GM"]
    character = DocumentTypeSchema(
        key="character",
        label="Character",
        properties=(
            PropertySchema(key="hp", kind="number", aliases=("HP",)),
            PropertySchema(key="stance", kind="select", options=("calm", "alert")),
        ),
    )
    snapshot = RuleSnapshot(
        id=RuleSnapshotId("rsn_harness_rules"),
        system="harness",
        title="Harness Rules",
        fingerprint="harness",
        doc_types=(character,),
        file_tree=(),
        documents=(),
    )
    async with bench.env.write() as repos:
        await repos.rule_snapshots.archive(snapshot)
        # The rule snapshot is bound at open and immutable afterwards; bind it directly for this test.
        await get_current_session().execute(
            text("UPDATE games SET rule_snapshot_id = :sid WHERE id = :gid"), {"sid": snapshot.id, "gid": game.id}
        )
    with pytest.raises(ValidationError, match="expects a number"):
        async with bench.env.write():
            await bench.table.set_state(game.id, "Mara", "HP", "seven")
    async with bench.env.write():
        wound = await bench.table.set_state(game.id, "Mara", "HP", 4)
    assert (wound.detail.state.key, wound.detail.state.previous, wound.detail.state.value) == ("hp", 10, 4)
    assert wound.visibility == EventVisibility(kind="seats", seat_ids=(gm.id, mara.id))
    with pytest.raises(ValidationError, match="must be one of"):
        async with bench.env.write():
            await bench.table.set_state(game.id, "Mara", "stance", "angry")
    # A calculation validates every edit before it writes any of them.
    calc, seq = await bench.table.prepare_calculation(
        game.id,
        "{'apply': [{'doc': 'Quinn', 'key': 'hp', 'value': 5}, {'doc': 'Mara', 'key': 'hp', 'value': 'x'}]}",
        "Bad",
    )
    with pytest.raises(ValidationError, match="expects a number"):
        async with bench.env.write():
            await bench.table.record_calculation(game.id, calc, expected_seq=seq)
    assert await bench.env.repos.game_state.get(game.id, quinn.entity_id, "hp") is None
    async with bench.env.write():
        shared = await bench.table.set_state(game.id, None, "alarm", "ringing")
        tavern = await bench.table.set_state(game.id, "Tavern", "open", True)
        cleared = await bench.table.set_state(game.id, "Mara", "hp", None)
    assert shared.visibility.kind == "scene"
    assert tavern.visibility.kind == "gm_only"
    assert (cleared.detail.state.previous, cleared.detail.state.value) == (4, 10)
    assert await bench.env.repos.game_state.get(game.id, mara.entity_id, "hp") is None
    async with bench.env.read():
        view = await bench.games.view(game.id, None)
    assert [(d.name, [(i.key, i.value) for i in d.state]) for d in view.gm.documents] == [("Tavern", [("open", True)])]


async def test_calculate_reports_each_committed_edit_so_the_gm_can_verify_it(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    wound = json.loads(
        await tools.calculate(
            deps,
            "hp = docs['Mara']['hp'] - 3\n"
            "{'result': hp, 'apply': [{'doc': 'Mara', 'key': 'HP', 'value': hp}, {'key': 'alarm', 'value': 'ringing'}]}",
            "Wound",
        )
    )
    # The stored key, the live value before and the committed value, per document; shared state has no doc.
    assert wound["committed_edits"] == [
        {"doc": "Mara", "key": "hp", "previous": 10, "value": 7},
        {"key": "alarm", "previous": None, "value": "ringing"},
    ]
    assert json.loads(await tools.read_doc(deps, "Mara"))["attributes"]["hp"] == 7
    healed = json.loads(
        await tools.calculate(
            deps,
            "{'result': 'healed', 'apply': [{'doc': 'Mara', 'key': 'hp', 'value': None}, {'key': 'alarm', 'value': None}]}",
            "Rest",
        )
    )
    # None clears the runtime value: the frozen attribute is the committed value again.
    assert healed == {
        "result": {
            "result": "healed",
            "apply": [{"doc": "Mara", "key": "hp", "value": None}, {"key": "alarm", "value": None}],
        },
        "committed_edits": [
            {"doc": "Mara", "key": "hp", "previous": 7, "value": 10, "cleared": True},
            {"key": "alarm", "previous": "ringing", "value": None, "cleared": True},
        ],
    }
    assert await bench.env.repos.game_state.for_game(game.id) == ()
    assert json.loads(await tools.read_doc(deps, "Mara"))["attributes"]["hp"] == 10
    assert json.loads(await tools.calculate(deps, "1 + 1", "Sum"))["committed_edits"] == []
    calculations = [
        e for e in await bench.visible(game.id, None) if e.kind == "calculation" and "code" in e.detail.mechanics
    ]
    assert [e.detail.mechanics["committed_edits"] for e in calculations] == [
        wound["committed_edits"],
        healed["committed_edits"],
        [],
    ]


async def _world_bound_game(bench):
    """A game whose module binds a world, rewrites one of its documents and plays with a rule document."""
    from fireside.module.service.modules import ModuleService
    from fireside.models.rule import RuleDocument
    from fireside.world.service.entities import EntityService
    from fireside.world.service.references import WorldReferenceService
    from fireside.world.service.worlds import WorldService

    modules = await bench.env.load(ModuleService)
    entities = await bench.env.load(EntityService)
    module_id = bench.seeded.module_id
    async with bench.env.write() as repos:
        lore = await (await bench.env.load(WorldService)).create_world(name="Harbor Lore")
        serpent = await entities.create_entity(lore.id, name="Sea Serpent", attributes={"hp": 30})
        beacon = await entities.create_entity(lore.id, name="Beacon", attributes={"lit": False})
        workspace = await modules.get(module_id)
        bound = await modules.update(
            module_id, expected_revision=workspace.module.revision, library_world_ids=(lore.id,)
        )
        (source,) = bound.module.sources
        await (await bench.env.load(WorldReferenceService)).bind(workspace.world.id, source.snapshot_id, beacon.id)
        version = await modules.save_version(module_id)
        game = await bench.games.open(version.id, plans=(bench.me(),))
        combat = RuleDocument(
            id=EntityId("ent_rule_combat"),
            container_id=lore.id,
            name="Combat",
            attributes={"round": 1},
            path="Combat",
        )
        snapshot = RuleSnapshot(
            id=RuleSnapshotId("rsn_harness_combat"),
            system="harness",
            title="Harness Rules",
            fingerprint="harness-combat",
            doc_types=(),
            file_tree=(),
            documents=(combat,),
        )
        await repos.rule_snapshots.archive(snapshot)
        # The rule snapshot is bound at open and immutable afterwards; bind it directly for this test.
        await get_current_session().execute(
            text("UPDATE games SET rule_snapshot_id = :sid WHERE id = :gid"), {"sid": snapshot.id, "gid": game.id}
        )
    return game, source, serpent


async def test_runtime_state_belongs_to_module_documents_for_writes_reads_and_the_gm_desk(bench):
    game, source, serpent = await _world_bound_game(bench)
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    assert json.loads(await tools.read_doc(deps, "world:Sea Serpent"))["attributes"] == {"hp": 30}
    assert json.loads(await tools.read_doc(deps, "rule:Combat"))["attributes"] == {"round": 1}
    # Bound rule and world documents are read-only: set_state and calculate refuse them before writing anything.
    for ref in ("world:Sea Serpent", f"world:{source.name}/Sea Serpent", "Sea Serpent", "rule:Combat", serpent.id):
        with pytest.raises(ValidationError, match="bound rule or world material") as refused:
            async with bench.env.write():
                await bench.table.set_state(game.id, ref, "hp", 25)
        assert "omit doc" in refused.value.message
        with pytest.raises(ValidationError, match="bound rule or world material"):
            await tools.calculate(
                deps,
                f"{{'apply': [{{'doc': 'Mara', 'key': 'hp', 'value': 5}}, {{'doc': {ref!r}, 'key': 'hp', 'value': 25}}]}}",
                "Strike",
            )
    assert await bench.env.repos.game_state.for_game(game.id) == ()
    # A module rewrite of a world document is a module document, under its world reference or its own name.
    lit = json.loads(
        await tools.calculate(
            deps, f"{{'apply': [{{'doc': 'world:{source.name}/Beacon', 'key': 'lit', 'value': True}}]}}", "Light"
        )
    )
    assert lit["committed_edits"] == [{"doc": "Beacon", "key": "lit", "previous": False, "value": True}]
    async with bench.env.write():
        await bench.table.set_state(game.id, "Tavern", "open", True)
    readable = json.loads(
        await tools.calculate(deps, "[sorted(docs), docs['Beacon']['lit'], docs['Tavern']['open']]", "Read")
    )
    assert readable["result"] == [["Beacon", "Mara", "Oren", "Quinn", "Tavern", "Title Page"], True, True]
    assert json.loads(await tools.read_doc(deps, "world:Beacon"))["attributes"] == {"lit": True}
    # A value an earlier build stored under a world document stays out of every view, as no write can reach it.
    async with bench.env.write() as repos:
        await repos.game_state.put(
            StateItem(game_id=game.id, doc_key=serpent.id, key="hp", value=12, updated_at=bench.env.clock.now())
        )
    async with bench.env.read():
        desk = (await bench.games.view(game.id, None)).gm
    assert sorted((d.name, [(i.key, i.value) for i in d.state]) for d in desk.documents) == [
        ("Beacon", [("lit", True)]),
        ("Tavern", [("open", True)]),
    ]
    assert not any(d.name.startswith("ent_") for d in desk.documents)
    assert json.loads(await tools.read_doc(deps, "world:Sea Serpent"))["attributes"] == {"hp": 30}
    assert "Sea Serpent" not in json.loads(await tools.calculate(deps, "sorted(docs)", "List"))["result"]


async def test_end_game_publishes_the_epilogue_as_closing_narration_in_one_request(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    epilogue = "The fourth bell never rings.\n///\nAt dawn Mara folds the letter away, and the harbor sleeps."
    requests = []

    def respond(messages, seed):
        requests.append(messages[-1].content)
        return json.dumps({"tool_name": "end_game", "arguments": {"outcome": epilogue}})

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    await bench.turns.run(game.id, seats["GM"].id)
    # The game ends inside the terminal call, so the completion check never asks for call_on.
    assert len(requests) == 1
    ended = await bench.games.game(game.id)
    assert (ended.status, ended.pending_speakers, ended.pending_roll) == ("ended", (), None)
    story = (await bench.games.events(game.id, mara)).events
    closing = story[-1]
    assert (closing.kind, closing.author_seat_id) == ("narration", seats["GM"].id)
    assert closing.detail.beats == (
        "The fourth bell never rings.",
        "At dawn Mara folds the letter away, and the harbor sleeps.",
    )
    assert closing.text == "\n\n".join(closing.detail.beats) and closing.visibility.visible_to(mara.id)
    assert not [e for e in story if e.kind == "system"]
    _, transcript = await bench.games.transcript(game.id, mara)
    assert transcript.rstrip().endswith(closing.text)
    session = await bench.env.repos.seat_agent_sessions.get(seats["GM"].id)
    assert session.last_synced_seq == closing.seq
    # A human GM's plain end keeps the hidden system notice.
    human = await bench.open(bench.human_gm())
    async with bench.env.write():
        await bench.table.end(human.id)
    assert [(e.kind, e.text) for e in await bench.visible(human.id, None)] == [("system", "The game has ended.")]


async def test_an_unannounced_ending_is_steered_to_end_game_instead_of_call_on(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    requests = []
    replies = iter(
        [
            "The bell falls silent, and the tale of Gray Harbor ends here.",
            {"tool_name": "end_game", "arguments": {"outcome": "The bell falls silent, and the tale ends here."}},
        ]
    )

    def respond(messages, seed):
        requests.append(messages[-1].content)
        reply = next(replies)
        return reply if isinstance(reply, str) else json.dumps(reply)

    feedback = await tools.check_handoff()
    assert "call_on" in feedback and "end_game with your closing narration" in feedback
    with pytest.raises(ValidationError, match="closing narration"):
        await tools.end_game(_deps(game.id, seats["GM"].id), "  ")
    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    await bench.turns.run(game.id, seats["GM"].id)
    assert len(requests) == 2 and "end_game with your closing narration" in requests[1]
    assert (await bench.games.game(game.id)).status == "ended"
    narration = [e.text for e in await bench.visible(game.id, seats["Mara"].id) if e.kind == "narration"]
    assert narration == ["The bell falls silent, and the tale ends here."]


# ---------------------------------------------------------------- background compaction


class _Templates:
    def __init__(self, harness: HarnessSettings) -> None:
        self.harness = harness

    async def get(self, role):
        return default_template(role).model_copy(update={"harness": self.harness})


def test_compaction_threshold_takes_whichever_gate_fires_first():
    assert HarnessSettings().compact_threshold(100_000) == 70_000
    assert HarnessSettings(compact_trigger_tokens=50_000).compact_threshold(100_000) == 50_000
    assert HarnessSettings(compact_trigger_tokens=90_000).compact_threshold(100_000) == 70_000
    assert HarnessSettings(compact_target_fraction=0.5, compact_trigger_tokens=None).compact_threshold(10_000) == 5_000


async def test_compaction_becomes_due_at_the_absolute_trigger(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    await _inflate(bench, gm.id)
    assert not await bench.turns.compaction_due(game.id, gm.id)
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact_trigger_tokens=1_000))
    assert await bench.turns.compaction_due(game.id, gm.id)
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact=False, compact_trigger_tokens=1_000))
    assert not await bench.turns.compaction_due(game.id, gm.id)


async def test_background_compaction_keeps_turns_committed_meanwhile(bench, monkeypatch):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    snapshot = await _inflate(bench, gm.id)
    original = AgentInstance.compact
    summarized, release = asyncio.Event(), asyncio.Event()

    async def slow(self, **kwargs):
        compacted = await original(self, **kwargs)
        summarized.set()
        await release.wait()
        return compacted

    monkeypatch.setattr(AgentInstance, "compact", slow)

    async def compact_in_background() -> bool:
        try:
            return await bench.turns.compact(game.id, gm.id)
        finally:
            await close_current_session()

    task = asyncio.create_task(compact_in_background())
    await summarized.wait()
    # Play continues on the full history while the summary is pending.
    async with bench.env.write():
        await bench.table.narrate(game.id, "Meanwhile the tide turns.")
    await bench.turns.run(game.id, gm.id)
    during = await bench.env.repos.seat_agent_sessions.get(gm.id)
    release.set()
    assert await task
    after = await bench.env.repos.seat_agent_sessions.get(gm.id)
    kept = json.loads(during.messages_json)[len(json.loads(snapshot)) :]
    assert kept and json.loads(after.messages_json)[-len(kept) :] == kept
    assert len(json.loads(after.messages_json)) < len(json.loads(during.messages_json))
    assert after.last_synced_seq == during.last_synced_seq and after.model_id == during.model_id
    restored = ModelMessagesTypeAdapter.validate_json(after.messages_json)
    assert any(isinstance(part, CompactionPart) for message in restored for part in message.parts)


async def test_a_summary_of_a_rewritten_history_is_discarded(bench, monkeypatch):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    await _inflate(bench, gm.id)
    original = AgentInstance.compact

    async def switch_model_meanwhile(self, **kwargs):
        compacted = await original(self, **kwargs)
        async with bench.env.write():
            current = await bench.env.repos.seat_agent_sessions.get(gm.id)
            await bench.env.repos.seat_agent_sessions.put(
                current.model_copy(update={"model_id": "other:model", "messages_json": "[]"})
            )
        return compacted

    monkeypatch.setattr(AgentInstance, "compact", switch_model_meanwhile)
    assert not await bench.turns.compact(game.id, gm.id)
    async with bench.env.read() as repos:
        current = await repos.seat_agent_sessions.get(gm.id)
    assert (current.model_id, current.messages_json) == ("other:model", "[]")
