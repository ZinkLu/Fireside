"""The play harness: reading beats, AI seat replies, the channel judge, the Director, compaction and the tools."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from contextlib import asynccontextmanager

import pytest
from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed, ValidationError
from pydantic_ai.messages import CompactionPart, ModelMessagesTypeAdapter, ModelRequest, ModelResponse, TextPart
from pydantic_ai.messages import UserPromptPart

from fireside_agents.config import AgentsConfig
from fireside_agents.defaults import default_template
from fireside_agents.host import AgentHost
from fireside_agents.loops.async_compaction import SUMMARY_PROMPT, AsyncCompaction
from fireside_agents.tools import ENOUGH, TurnDeps
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.testing import TestProviderControl
from fireside_models.agents import AgentTrace, HarnessSettings
from fireside_models.ids import EntityId, RuleSnapshotId
from fireside_models.llm import DECISION_PURPOSES, CallContext, Purpose, UsageQuery
from fireside_models.play import (
    EventDetail,
    EventVisibility,
    GmAction,
    RollAction,
    SpeakAction,
    StateItem,
    Step,
    VoiceAction,
)
from fireside_models.rule import DocumentTypeSchema, PropertySchema, RuleSnapshot
from fireside_models.world import CharacterMeta, TreeNode
from fireside_authoring.service.modules import ModuleService
from fireside_play.config import PlayConfig
from fireside_play.prompts import (
    DIRECTOR_BASE,
    NARRATOR_BASE,
    NARRATOR_COMPACTION_FOCUS,
    SEAT_COMPACTION_FOCUS,
    VOICE_TASK,
)
from fireside_play.reading import reading_beats
from fireside_play.roll_privacy import trace_messages
from fireside_play.service.agent_tools import RollSpec, TurnTools, documents_by_path, private_records
from fireside_play.service.director import DirectorService, DirectorTrigger
from tests.support.background_jobs import BackgroundJobs
from fireside_play.service.table import CALCULATION_RESULT_NOTE
from fireside_store.orm.session import get_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.worlds import WorldService
from sqlalchemy import text
from tests.support.jev import answer_floor, jev
from tests.support.prompts import frozen_reference
from tests.support.public_output import narration

STAGE_TOOLS = [
    "search_docs",
    "list_docs",
    "read_doc",
    "roll_dice",
    "calculate",
    "update_scene",
    "give_clue",
    "handoff",
    "write_note",
    "notify_director",
]
GM = GmAction()


def _speak(*seats) -> tuple[SpeakAction, ...]:
    return tuple(SpeakAction(seat_id=seat.id) for seat in seats)


def _handoff(kind: str, **arguments) -> dict:
    return {"tool_name": "handoff", "arguments": {"kind": kind, **arguments}}


def _check(seat: str, reason: str, *, formula: str = "1d20", **fields) -> dict:
    """One check of a roll handoff; every check states how its modifier was derived."""
    return {"seat": seat, "formula": formula, "reason": reason, "basis": "No modifier applies.", **fields}


def _spec(seat: str, reason: str, **fields) -> RollSpec:
    """The same check as the typed value a direct tool call receives."""
    return RollSpec.model_validate(_check(seat, reason, **fields))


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
    """A scripted GM: a text step is a narration it publishes in its tag, any other step a tool call."""
    queue = list(steps)

    def respond(messages, seed):
        step = queue.pop(0) if queue else "The scene settles."
        return narration(step) if isinstance(step, str) else json.dumps(step)

    return respond


async def _inflate(bench, seat_id, beats: int = 12) -> str:
    async with bench.env.write():
        session = await bench.env.repos.conversation_windows.get(seat_id)
        history = ModelMessagesTypeAdapter.validate_json(session.messages_json)
        for beat in range(beats):
            history.extend(
                [
                    ModelRequest(parts=[UserPromptPart(f"Beat {beat}: " + "The tower has a bell. " * 60)]),
                    ModelResponse(parts=[TextPart(f"Decision {beat}.")]),
                ]
            )
        inflated = ModelMessagesTypeAdapter.dump_json(history).decode()
        await bench.env.repos.conversation_windows.put(seat_id, session.model_copy(update={"messages_json": inflated}))
    return inflated


# ---------------------------------------------------------------- reading beats and AI seat replies


async def test_committed_prose_is_clean_markdown_without_stored_beats(bench):
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    async with bench.env.write():
        narration = await bench.table.narrate(game.id, "The bell tolls.\n\nSnow falls on the square.")
        await bench.table.call_on(game.id, [mara.id])
        (speech,) = await bench.table.post(game.id, mara.id, speech="Wait.\n\nListen.")
        (extra,) = await bench.table.speak_as(game.id, "Ferryman", speech="Hurry.")
        # The retired delimiter is ordinary text.
        plain = await bench.table.narrate(game.id, "One.\n///\nTwo.")
    assert (narration.text, speech.text, plain.text) == (
        "The bell tolls.\n\nSnow falls on the square.",
        "Wait.\n\nListen.",
        "One.\n///\nTwo.",
    )
    for event in (narration, speech, extra, plain):
        assert event.detail.beats == () and "beats" not in event.detail.model_dump()
    with pytest.raises(ValidationError):
        async with bench.env.write():
            await bench.table.narrate(game.id, " \n\n ")


def test_events_stored_with_beats_keep_them_for_replay():
    stored = EventDetail.model_validate({"beats": ["The bell tolls.", "Snow falls."]})
    assert stored.model_dump()["beats"] == ("The bell tolls.", "Snow falls.")


async def test_ai_gm_narration_commits_clean_markdown_and_drafts_only_its_first_beat(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    drafts = []
    await bench.turns.run(game.id, gm.id, on_draft=lambda *draft: drafts.append(draft))
    (narration,) = [e for e in await bench.visible(game.id, None) if e.kind == "narration"]
    assert narration.detail.beats == ()
    first, second = reading_beats(narration.text)
    assert (first, second) == ("The passage opens ahead.", "Cold air drifts up from below. What do you examine first?")
    assert drafts and {(seat, field, vis.kind) for seat, field, _, vis in drafts} == {(gm.id, "narration", "scene")}
    assert all(first.startswith(text) for _, _, text, _ in drafts) and drafts[-1][2] == first


async def _mara_replies(bench, reply: str):
    """Open an AI table where Mara holds the floor ahead of Quinn and run her turn with this reply."""
    game = await bench.open()
    seats = await bench.seats(game.id)
    assert await bench.step(game.id) == "gm"
    async with bench.env.read():
        assert (await bench.games.game(game.id)).floor_queue == (*_speak(seats["Mara"], seats["Quinn"]), GM)
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: reply)
    drafts = []
    await bench.turns.run(game.id, seats["Mara"].id, on_draft=lambda *draft: drafts.append(draft))
    events = [e for e in await bench.visible(game.id, None) if e.author_seat_id == seats["Mara"].id]
    return game, seats, events, drafts


async def test_an_ai_seat_reply_becomes_ordered_speech_and_action_events_without_tags(bench):
    reply = (
        "<action>Mara sets the lantern down.</action>\n"
        "<speech>Someone was here.\n\nThe dust is fresh.</speech>\n"
        "<action>She kneels by the tracks.</action>"
    )
    game, seats, events, drafts = await _mara_replies(bench, reply)
    mara, quinn = seats["Mara"], seats["Quinn"]
    assert [(e.kind, e.text) for e in events] == [
        ("action", "Mara sets the lantern down."),
        ("speech", "Someone was here.\n\nThe dust is fresh."),
        ("action", "She kneels by the tracks."),
    ]
    assert all(e.detail.beats == () and e.detail.doc == mara.entity_id for e in events)
    # The blocks commit with the turn's session, so no retry can find them: they carry no idempotency key.
    assert [e.client_key for e in events] == [None] * 3
    # The floor moves on once, and the judge reads the whole turn from its first block.
    async with bench.env.read() as repos:
        after = await bench.games.game(game.id)
        session = await repos.seat_turn_cursors.get(mara.id)
    assert (after.floor_queue, after.channel.unjudged_seq) == ((*_speak(quinn), GM), events[0].seq)
    assert session.last_synced_seq == events[-1].seq
    # The live draft showed only the first beat of the first block, to the scene, and never a tag.
    assert {(seat, field, vis.kind) for seat, field, _, vis in drafts} == {(mara.id, "action", "scene")}
    assert all("Mara sets the lantern down.".startswith(text) for _, _, text, _ in drafts)
    assert drafts[-1][2] == "Mara sets the lantern down."


async def test_an_untagged_ai_seat_reply_stays_private_and_the_character_silent(bench):
    _, _, events, drafts = await _mara_replies(bench, "I take the stairs.\n\nQuietly.")
    # Nothing in the reply is marked public, so none of it reaches the table, not even as a draft.
    assert [(e.kind, e.text) for e in events] == [("system", "Mara stays silent.")]
    assert drafts == []


async def test_an_ai_seat_reply_with_nothing_to_say_stays_silent_in_the_scene(bench):
    game, seats, events, _ = await _mara_replies(bench, "<speech> </speech>\n<action></action>")
    mara, quinn = seats["Mara"], seats["Quinn"]
    # Nothing was left to publish, so the scene sees her hold back, as it would a human's pass.
    (silence,) = events
    assert (silence.kind, silence.text, silence.detail.mechanics, silence.visibility.kind) == (
        "system",
        "Mara stays silent.",
        {"silence": True},
        "scene",
    )
    async with bench.env.read() as repos:
        after = await bench.games.game(game.id)
        session = await repos.seat_turn_cursors.get(mara.id)
    # A silence is never judged, and her horizon passes it, so it never comes back to her as input.
    assert (after.floor_queue, after.channel.unjudged_seq) == ((*_speak(quinn), GM), 0)
    assert session.last_synced_seq == silence.seq
    prompts: list[dict] = []

    def reply(messages, seed) -> str:
        prompts.append(json.loads(messages[-1].content))
        return "<speech>I am listening.</speech>"

    TestProviderControl.register_responder(Purpose.seat_turn, reply)
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id])
    assert await bench.step(game.id) == "seat"
    assert silence.seq not in [event["seq"] for event in prompts[0]["events"]]


async def test_an_off_scene_seat_drafts_only_to_the_gm_and_itself(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, oren = seats["GM"], seats["Oren"]
    assert not oren.on_scene
    drafts = []
    # Off scene the seat may not speak on the main stage, yet the draft it streamed reached nobody else.
    with pytest.raises(ValidationError, match="on-scene"):
        await bench.turns.run(game.id, oren.id, on_draft=lambda *draft: drafts.append(draft))
    assert drafts
    for seat, field, text, vis in drafts:
        assert (seat, field, vis.kind, set(vis.seat_ids)) == (oren.id, "action", "seats", {gm.id, oren.id})
        assert "<" not in text


# ---------------------------------------------------------------- the channel judge


async def test_the_judge_has_no_text_purpose_to_resolve(bench):
    assert Purpose.channel_judge in DECISION_PURPOSES
    gateway = bench.turns.agent_host.gateway
    # Not even the test model, which every text purpose resolves to under `model: test`, resolves for the judge: it is
    # answered only through the route the gateway chose at assembly, here the bench's offline Jev.
    with pytest.raises(ValidationError, match="answered only through the gateway's decision route"):
        gateway.resolve_model(Purpose.channel_judge, CallContext())
    route = gateway.decision_route(Purpose.channel_judge)
    assert route is not None and route.source == "decision_model"


async def test_channel_judge_runs_only_after_a_seat_spoke_while_others_wait(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(mara, quinn), GM)
    judged = []

    def judge(request):
        judged.append(request.state)
        return jev(0.1)

    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, judge)
    assert await bench.step(game.id) == "seat"
    # Mara spoke while Quinn still waits: her turn is the one judgment the floor owes before Quinn.
    speech = next(e for e in await bench.visible(game.id, None) if e.author_seat_id == mara.id)
    spoken = await bench.games.game(game.id)
    assert (spoken.floor_queue, spoken.channel.unjudged_seq) == ((*_speak(quinn), GM), speech.seq)
    assert await bench.step(game.id) == "judge"
    assert (await bench.games.game(game.id)).channel.unjudged_seq == 0
    assert await bench.step(game.id) == "seat"
    # Only the GM sentinel is left, so the GM answers without another judgment.
    after = await bench.games.game(game.id)
    assert (after.floor_queue, after.channel.unjudged_seq) == ((GM,), 0)
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=seats["GM"].id)
    (prompt,) = judged
    assert prompt["speaker"] == "Mara" and prompt["next"] == "Quinn"
    assert prompt["turn"] == [
        "action: Raises the lantern toward the passage.",
        "speech: I examine the passage before moving forward.",
    ]
    assert prompt["on_scene"] == [{"name": "Mara", "role": "player"}, {"name": "Quinn", "role": "player"}]
    assert prompt["queue"] == [{"kind": "speak", "seat": "Quinn"}]
    assert set(prompt) == {"game_profile", "gm_persona", "progress", "on_scene", "speaker", "turn", "next", "queue"}


async def test_the_judge_tells_the_seated_cast_on_scene_from_extras_and_reads_the_typed_queue(bench):
    game = await _table_with_extras(bench)
    seats = await bench.seats(game.id)
    mara, quinn, asha = seats["Mara"], seats["Quinn"], seats["Asha"]
    async with bench.env.write():
        await bench.table.set_scene(game.id, add_members=[asha.id])
        await bench.table.call_on(game.id, [mara.id, asha.id, quinn.id])
    TestProviderControl.register_responder(
        Purpose.seat_turn, lambda messages, seed: "<speech>Sister, who rented the room above the bell?</speech>"
    )
    assert await bench.step(game.id) == "seat"
    judged = []

    def interrupted_then_ruled(request):
        judged.append(request.state)
        if len(judged) == 1:
            raise DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-ruling.")
        return jev(0.1)

    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, interrupted_then_ruled)
    with pytest.raises(DomainError) as stopped:
        await bench.step(game.id)
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    # An interrupted ruling changes nothing: the turn is still owed its judgment and is ruled on again in full.
    held = await bench.games.game(game.id)
    assert held.floor_queue == (*_speak(asha, quinn), GM) and held.channel.unjudged_seq > 0
    assert await bench.step(game.id) == "judge"
    first, ruled = judged
    assert ruled == first
    # Only seated characters on scene are cast: the extra and the seats still off scene are not, and the shared
    # alias the turn uses belongs to the seated NPC listed with it.
    assert ruled["on_scene"] == [
        {"name": "Mara", "role": "player"},
        {"name": "Quinn", "role": "player"},
        {"name": "Asha", "role": "npc", "aliases": ["Sister"]},
    ]
    assert (ruled["speaker"], ruled["turn"]) == ("Mara", ["speech: Sister, who rented the room above the bell?"])
    assert ruled["next"] == "Asha"
    assert ruled["queue"] == [{"kind": "speak", "seat": "Asha"}, {"kind": "speak", "seat": "Quinn"}]
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(asha, quinn), GM)
    assert await bench.games.next_step(game.id) == Step(kind="seat", seat_id=asha.id)


async def test_gm_intervention_suspends_the_queue_until_the_gm_answers(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    quinn = seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    answer_floor(0.9)
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    held = await bench.games.game(game.id)
    # The remaining typed actions are parked and the GM sentinel alone holds the floor.
    assert held.floor_queue == (GM,)
    assert held.channel.paused_queue == _speak(quinn)
    assert "decision model" in held.channel.judge_reason and "P(gm_intervene) = 0.900" in held.channel.judge_reason
    prompts = []

    def gm(messages, seed):
        prompts.append(messages[-1].content)
        if len(prompts) == 1:
            return json.dumps(_handoff("speak", speakers=["Quinn"]))
        return narration("The door gives way.\n///\nQuinn, what now?")

    TestProviderControl.register_responder(Purpose.gm_turn, gm)
    assert await bench.step(game.id) == "gm"
    delta = json.loads(prompts[0])
    assert (delta["paused_queue"], delta["judge_reason"]) == (["Quinn"], held.channel.judge_reason)
    assert "pending_speakers" not in delta
    resumed = await bench.games.game(game.id)
    assert resumed.floor_queue == (*_speak(quinn), GM)
    assert (resumed.channel.paused_queue, resumed.channel.judge_reason) == ((), "")


async def test_failed_judgment_hands_the_floor_to_the_gm_and_surfaces_the_failure(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    quinn = seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, lambda request: "I cannot decide.")
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert after.floor_queue == (GM,)
    assert after.channel.paused_queue == _speak(quinn)
    assert after.channel.unjudged_seq == 0
    assert "decision model failed" in after.channel.judge_reason.lower()
    prompts: list[dict] = []

    def gm(messages, seed):
        if messages[-1].content.startswith('{"beat"'):
            prompts.append(json.loads(messages[-1].content))
        if len(prompts) == 1 and "paused_queue" in messages[-1].content:
            return json.dumps(_handoff("speak", speakers=["Quinn"]))
        return narration("The GM steps in after the judge failure.")

    TestProviderControl.register_responder(Purpose.gm_turn, gm)
    assert await bench.step(game.id) == "gm"
    assert prompts[0]["paused_queue"] == ["Quinn"]
    assert "decision model failed" in prompts[0]["judge_reason"].lower()


async def test_judge_reason_over_500_chars_is_accepted_without_schema_failure_or_truncation(bench):
    game = await bench.open()
    quinn = (await bench.seats(game.id))["Quinn"]
    assert await bench.step(game.id) == "gm"
    long_detail = "The decision endpoint answered with a long diagnostic about the request it received. " * 8
    assert len(long_detail) > 500

    def broken(request):
        raise RuntimeError(long_detail)

    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, broken)
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert after.floor_queue == (GM,)
    assert after.channel.paused_queue == _speak(quinn)
    assert long_detail.strip() in after.channel.judge_reason


async def test_the_judge_rules_before_a_human_head_and_only_for_an_ai_gm(bench):
    game = await bench.open(bench.me("Quinn"))
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    assert await bench.step(game.id) == "seat"
    # Quinn's human controller is next, and the judge still rules on Mara's turn first.
    assert await bench.games.next_step(game.id) == Step(kind="judge", seat_id=seats["GM"].id)
    for attempt in (
        lambda: bench.table.post(game.id, quinn.id, speech="Me first."),
        lambda: bench.table.pass_turn(game.id, quinn.id),
    ):
        with pytest.raises(PreconditionFailed) as early:
            async with bench.env.write():
                await attempt()
        assert early.value.code == ErrorCode.E_NOT_YOUR_TURN
    # Until the ruling the table shows nobody waiting to speak, so the player's dock does not offer the floor yet.
    assert (await bench.games.view(game.id, quinn)).pending_speakers == ()
    assert await bench.step(game.id) == "judge"
    # The judge let the queue continue, so the human now holds the floor and nothing else runs.
    assert await bench.games.next_step(game.id) == Step()
    assert (await bench.games.view(game.id, quinn)).pending_speakers == (quinn.id,)
    async with bench.env.write():
        await bench.table.post(game.id, quinn.id, speech="Then I follow.")
    after = await bench.games.game(game.id)
    assert (after.floor_queue, after.channel.unjudged_seq) == ((GM,), 0)
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=seats["GM"].id)
    # A human GM adjudicates at the table: nothing is judged and nothing waits for a judgment.
    human_gm = await bench.open(bench.human_gm())
    hg_seats = await bench.seats(human_gm.id)
    async with bench.env.write():
        await bench.table.call_on(human_gm.id, [hg_seats["Mara"].id, hg_seats["Quinn"].id])
    assert await bench.step(human_gm.id) == "seat"
    assert (await bench.games.game(human_gm.id)).channel.unjudged_seq == 0
    assert await bench.games.next_step(human_gm.id) == Step(kind="seat", seat_id=hg_seats["Quinn"].id)
    assert await bench.step(human_gm.id) == "seat"
    # The human GM holds the floor at the sentinel, so no AI step is due.
    assert (await bench.games.game(human_gm.id)).floor_queue == (GM,)
    assert await bench.games.next_step(human_gm.id) == Step()


async def test_a_judged_intervention_parks_a_human_head_until_the_gm_resumes_it(bench):
    game = await bench.open(bench.me("Quinn"))
    seats = await bench.seats(game.id)
    quinn = seats["Quinn"]
    assert await bench.step(game.id) == "gm"
    answer_floor(0.9)
    assert await bench.step(game.id) == "seat"
    assert await bench.step(game.id) == "judge"
    held = await bench.games.game(game.id)
    assert (held.floor_queue, held.channel.paused_queue) == ((GM,), _speak(quinn))
    # Quinn lost the head of the queue: the GM answers first.
    with pytest.raises(ValidationError, match="gives this seat the floor"):
        async with bench.env.write():
            await bench.table.post(game.id, quinn.id, speech="Wait!")
    async with bench.env.read():
        assert (await bench.games.view(game.id, quinn)).pending_speakers == ()
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=seats["GM"].id)
    # A roll handoff gathers input for the ruling and keeps the suspended queue parked.
    TestProviderControl.register_responder(
        Purpose.gm_turn,
        _reply(
            _handoff("roll", rolls=[_check("Mara", "Strike first", formula="1d20+2", target=12, comparator=">=")]),
            "Steel flashes.",
            _handoff("speak", speakers=["Quinn"]),
            "The blade bites. Quinn, what do you do?",
        ),
    )
    assert await bench.step(game.id) == "gm"
    rolling = await bench.games.game(game.id)
    assert [a.kind for a in rolling.floor_queue] == ["roll", "gm"]
    assert (rolling.channel.paused_queue, rolling.channel.judge_reason) == (_speak(quinn), held.channel.judge_reason)
    assert await bench.step(game.id) == "roll"
    assert await bench.step(game.id) == "gm"
    resumed = await bench.games.game(game.id)
    assert resumed.floor_queue == (*_speak(quinn), GM)
    assert (resumed.channel.paused_queue, resumed.channel.judge_reason) == ((), "")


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
    frozen = await bench.turns.narrator_instructions(before, content, list(seats.values()))
    await director.run(game.id, trigger)
    after = await bench.games.game(game.id)
    assert after.director_brief == "## Now\nOpen at the harbor."
    assert (after.scene, after.floor_queue, after.pace) == (before.scene, before.floor_queue, before.pace)
    assert (await bench.seats(game.id))["GM"].note == gm.note
    assert json.loads(prepared[0])["trigger"] == "open"
    (note,) = [e for e in await bench.visible(game.id, None) if e.kind == "note"]
    assert (note.author_seat_id, note.visibility.kind) == (None, "gm_only")
    assert note.detail.mechanics == {"document": "director_brief"}
    for seat in (seats["Mara"], seats["Quinn"], seats["Oren"]):
        assert note.id not in {e.id for e in await bench.visible(game.id, seat.id)}
    assert await director.due(game.id) is None
    # The refreshed brief reaches the GM as a turn delta, never through its frozen instructions.
    assert await bench.turns.narrator_instructions(after, content, list(seats.values())) == frozen
    prompts = []

    def gm_turn(messages, seed):
        prompts.append(messages[-1].content)
        return narration("The harbor bell rings.")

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
    assert [t.name for t in tools.catalogue()] == ["search_docs", "list_docs", "read_doc"]


async def test_notify_director_queues_a_background_request(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    director = await bench.env.load(DirectorService)
    await director.run(game.id, await director.due(game.id))
    TestProviderControl.register_responder(
        Purpose.gm_turn,
        _reply(
            {"tool_name": "notify_director", "arguments": {"instruction": "They skipped the harbor; plan the mill."}},
            _handoff("speak", speakers=["Mara"]),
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
    session = await bench.env.repos.conversation_windows.get(seats["GM"].id)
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
    assert after.director_brief.startswith("## Persistent Module Guardrails & Core Clocks\n")
    assert (after.scene, after.floor_queue, after.pace) == (before.scene, before.floor_queue, before.pace)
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
    assert PlayConfig().director_period_events == 40
    async with bench.env.write():
        await bench.table.set_scene(game.id, time="Dawn")
    assert await director.due(game.id) is None
    async with bench.env.write():
        await bench.table.set_scene(game.id, place="Tavern")
        await bench.table.set_scene(game.id, time="Noon")
    trigger = await director.due(game.id)
    assert trigger and trigger.reason == "scene"
    await director.run(game.id, trigger)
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


async def test_a_brief_landing_mid_beat_reaches_the_next_beat_without_holding_the_gm_back(bench, monkeypatch):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    director = await bench.env.load(DirectorService)
    briefs = iter(["## Now\nOpen at the harbor.", "## Now\nThe mill burns."])
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: next(briefs))
    beats: list[dict] = []
    script = _reply(
        _handoff("speak", speakers=["Mara"]),
        "The harbor bell rings.",
        {"tool_name": "roll_dice", "arguments": {"formula": "1d20", "actor": "Ferryman", "reason": "Spot the tail"}},
        _handoff("speak", speakers=["Mara"]),
        "The ferryman squints into the fog.",
        _handoff("speak", speakers=["Mara"]),
        "A gull cries over the quay.",
        _handoff("speak", speakers=["Mara"]),
        "The tide turns.",
    )

    def gm_turn(messages, seed):
        if messages[-1].content.startswith('{"beat"'):
            beats.append(json.loads(messages[-1].content))
        return script(messages, seed)

    TestProviderControl.register_responder(Purpose.gm_turn, gm_turn)
    assert await bench.step(game.id) == "gm"
    assert beats[0]["director_brief_update"] == "## Now\nOpen at the harbor."
    opening = next(e for e in await bench.visible(game.id, None) if e.kind == "note")
    async with bench.env.write():
        await bench.table.pass_turn(game.id, mara.id)
    # The next beat reads only that Mara stayed silent. After its prompt is built and before its first own event,
    # the backstage Director replaces the brief in its own lane and the player whispers and talks at the table.
    write = TurnTools.write
    meanwhile = [True]

    @asynccontextmanager
    async def out_of_band_first(self):
        if meanwhile:
            meanwhile.clear()
            through = await bench.env.repos.game_events.last_seq(game.id)
            await director.run(game.id, DirectorTrigger("request", through, ("They head for the mill.",)))
            async with bench.env.write():
                await bench.table.whisper(game.id, mara.id, "Is the ferryman lying?", sender=mara.id)
                await bench.table.table_talk(game.id, "Back in five.", sender=mara.id)
        async with write(self):
            yield

    monkeypatch.setattr(TurnTools, "write", out_of_band_first)
    before = (await bench.visible(game.id, None))[-1].seq
    assert await bench.step(game.id) == "gm"
    beat = [e for e in await bench.visible(game.id, None) if e.seq > before]
    assert [e.kind for e in beat] == ["note", "whisper", "ooc", "roll", "narration"]
    brief = beat[0]
    assert (brief.detail.mechanics, brief.visibility.kind) == ({"document": "director_brief"}, "gm_only")
    assert "director_brief_update" not in beats[1]
    assert [(e["kind"], e["text"]) for e in beats[1]["events"]] == [("system", "Mara stays silent.")]
    assert "human_turn" not in beats[1]["events"][0]
    # None of that is stage input, so the GM's horizon still covers its own roll and narration, while the brief
    # it has not read waits behind its own watermark. The floor goes to the player as the beat handed it over.
    session = await bench.env.repos.seat_turn_cursors.get(gm.id)
    assert (session.last_synced_seq, session.brief_seq) == (beat[-1].seq, opening.seq)
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(mara), GM)
    assert await bench.games.next_step(game.id) == Step()
    async with bench.env.write():
        (said,) = await bench.table.post(game.id, mara.id, speech="I follow the ferryman.")
    assert await bench.step(game.id) == "gm"
    # The next beat receives the brief once and reads only the player's new line, not its own roll and narration;
    # its narration is published as a beat of its own.
    assert beats[2]["director_brief_update"] == "## Now\nThe mill burns."
    assert [(e["seq"], e["kind"]) for e in beats[2]["events"]] == [(said.seq, "speech")]
    assert beats[2]["events"][0]["human_turn"] is True
    narrations = [e.text for e in await bench.visible(game.id, mara.id) if e.kind == "narration"]
    assert narrations == ["The harbor bell rings.", "The ferryman squints into the fog.", "A gull cries over the quay."]
    assert (await bench.env.repos.seat_turn_cursors.get(gm.id)).brief_seq == brief.seq
    async with bench.env.write():
        await bench.table.pass_turn(game.id, mara.id)
    assert await bench.step(game.id) == "gm"
    assert "director_brief_update" not in beats[3]
    assert [(e["kind"], e["text"]) for e in beats[3]["events"]] == [("system", "Mara stays silent.")]
    # The briefs stay behind the screen.
    assert not [e for e in await bench.visible(game.id, mara.id) if e.kind == "note"]


async def test_a_beat_stopped_midway_leaves_the_brief_to_its_retry(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: "## Now\nOpen at the harbor.")
    roll = {"tool_name": "roll_dice", "arguments": {"formula": "1d20", "actor": "Ferryman", "reason": "Spot the tail"}}
    stop = DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-beat.")
    # Rewording the GM's private interpretation on retry must not roll the same check twice.
    retry = {**roll, "arguments": {**roll["arguments"], "private_outcome": "On a miss the tail goes unnoticed."}}
    steps: list[object] = [_handoff("speak", speakers=["Mara"]), "The harbor bell rings.", roll, stop, retry]
    steps += [_handoff("speak", speakers=["Mara"]), "The ferryman squints into the fog."]
    beats: list[dict] = []

    def gm_turn(messages, seed):
        if messages[-1].content.startswith('{"beat"'):
            beats.append(json.loads(messages[-1].content))
        step = steps.pop(0) if steps else "The scene settles."
        if isinstance(step, DomainError):
            raise step
        return narration(step) if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, gm_turn)
    assert await bench.step(game.id) == "gm"
    async with bench.env.write():
        await bench.table.pass_turn(game.id, mara.id)
        through = await bench.env.repos.game_events.last_seq(game.id)
        brief = await bench.table.write_director_brief(game.id, "## Now\nThe mill burns.", through_seq=through)
    silence = (through, "system")
    assert brief is not None
    opened = await bench.env.repos.conversation_windows.get(gm.id)
    with pytest.raises(DomainError) as stopped:
        await bench.step(game.id)
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    # The stopped beat had read the brief and committed its roll, but its session was never saved. The retry receives
    # the brief again and reads the roll as input, since its conversation never recorded it; repeating the roll
    # resolves to the one already on the table.
    assert await bench.env.repos.conversation_windows.get(gm.id) == opened
    assert await bench.step(game.id) == "gm"
    events = [e for e in await bench.visible(game.id, None) if e.seq > brief.seq]
    assert [e.kind for e in events] == ["roll", "narration"]
    assert [beat.get("director_brief_update") for beat in beats[1:]] == ["## Now\nThe mill burns."] * 2
    assert [(e["seq"], e["kind"]) for e in beats[1]["events"]] == [silence]
    assert [(e["seq"], e["kind"]) for e in beats[2]["events"]] == [silence, (events[0].seq, "roll")]
    session = await bench.env.repos.seat_turn_cursors.get(gm.id)
    assert (session.last_synced_seq, session.brief_seq) == (events[-1].seq, brief.seq)


def _prepared(prompts: list[dict], brief: str = "## Now\nThe chase."):
    """A Director that records each prompt it reads and returns the brief."""

    def prepare(messages, seed) -> str:
        prompts.append(json.loads(messages[-1].content))
        return brief

    return prepare


async def test_the_director_reads_private_clues_with_their_recipients_and_the_live_state(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    director = await bench.env.load(DirectorService)
    await director.run(game.id, await director.due(game.id))
    async with bench.env.write():
        await bench.table.narrate(game.id, "The fog lifts over the wharf.")
        await bench.table.reveal(game.id, seats=[mara.id], title="The ledger", text="The harbor master lied.")
        await bench.table.reveal(game.id, title="The bell", text="The bell is cracked.")
        await bench.table.whisper(game.id, mara.id, "Can I slip away unseen?", sender=mara.id)
        await bench.table.table_talk(game.id, "Back in five minutes.", sender=mara.id)
        await bench.table.set_state(game.id, "Mara", "hp", 7)
        await bench.table.set_state(game.id, "Tavern", "open", True)
        await bench.table.request_director(game.id, "Plan the chase.")
        # Shared game state that an earlier build kept under no document names nothing the Director can read.
        await bench.env.repos.game_state.put(
            StateItem(game_id=game.id, doc_key="", key="alarm", value=3, updated_at=bench.env.clock.now())
        )
    prompts: list[dict] = []
    TestProviderControl.register_responder(Purpose.gm_prep, _prepared(prompts))
    await director.run(game.id, await director.due(game.id))
    (prompt,) = prompts
    events = prompt["recent_events"]
    clue = next(e for e in events if e["kind"] == "reveal" and e["visibility"] == "seats")
    # A clue given privately reaches the Director with the characters who received it.
    assert (clue["clue"], clue["text"], clue["recipients"]) == ("The ledger", "The harbor master lied.", ["Mara"])
    assert [e["clue"] for e in events if e["kind"] == "reveal" and e["visibility"] == "scene"] == ["The bell"]
    # Whispers, table talk and the notes to and from the Director stay out.
    assert not {e["kind"] for e in events} & {"whisper", "ooc", "note"}
    assert "slip away" not in json.dumps(prompt) and "five minutes" not in json.dumps(prompt)
    assert prompt["instruction"] == "Plan the chase."
    live = {"Mara": {"hp": 7}, "Tavern": {"open": True}}
    assert prompt["live_state"] == live
    # The Director receives every backstage event since its last director_seq watermark, without a 40-event cap.
    async with bench.env.write():
        for beat in range(45):
            await bench.table.narrate(game.id, f"Beat {beat}.")
    trigger = await director.due(game.id)
    assert trigger is not None and trigger.reason == "periodic"
    await director.run(game.id, trigger)
    late = prompts[-1]
    assert {e["kind"] for e in late["recent_events"]} == {"narration"}
    assert [e["text"] for e in late["recent_events"]] == [f"Beat {beat}." for beat in range(45)]
    assert late["live_state"] == live


async def test_guidance_given_before_the_opening_run_is_part_of_it(bench):
    game = await bench.open(bench.human_gm())
    async with bench.env.write():
        await bench.table.request_director(game.id, "Open at the mill.")
    director = await bench.env.load(DirectorService)
    trigger = await director.due(game.id)
    assert trigger is not None and (trigger.reason, trigger.instructions) == ("open", ("Open at the mill.",))
    prompts: list[dict] = []
    TestProviderControl.register_responder(Purpose.gm_prep, _prepared(prompts))
    await director.run(game.id, trigger)
    assert (prompts[0]["trigger"], prompts[0]["instruction"]) == ("open", "Open at the mill.")
    async with bench.env.read():
        assert await director.due(game.id) is None


async def test_the_director_runs_on_its_own_tool_budget(bench, monkeypatch):
    assert PlayConfig().director_max_tool_calls == 12 < PlayConfig().max_tool_calls
    game = await bench.open()
    director = await bench.env.load(DirectorService)
    monkeypatch.setattr(director, "config", PlayConfig(director_max_tool_calls=2))
    replies: list[str] = []

    def read_until_refused(messages, seed) -> str:
        replies.append(messages[-1].content)
        if ENOUGH in messages[-1].content:
            return "## Now\nRead enough."
        return json.dumps({"tool_name": "read_doc", "arguments": {"ref": "Mara"}})

    TestProviderControl.register_responder(Purpose.gm_prep, read_until_refused)
    await director.run(game.id, await director.due(game.id))
    # Two reads run; the third call is refused and the Director writes the brief from what it read.
    assert sum("Mara" in reply and ENOUGH not in reply for reply in replies[1:]) == 2
    assert ENOUGH in replies[-1]
    async with bench.env.read():
        assert (await bench.games.game(game.id)).director_brief == "## Now\nRead enough."


# ---------------------------------------------------------------- the converged tools


async def test_catalogues_match_the_settled_tool_surface(bench):
    game = await bench.open()
    gm_tools = await _tools(bench, game.id)
    seat_tools = await _tools(bench, game.id, "Mara")
    assert [t.name for t in gm_tools.catalogue()] == STAGE_TOOLS
    # The GM's only way to change who holds the floor, or to give an extra a line, is the one handoff, applied with
    # its narration: act_as is gone from the catalogue.
    assert "act_as" not in [t.name for t in gm_tools.catalogue()]
    handoff = next(t for t in gm_tools.catalogue() if t.name == "handoff")
    assert set(handoff.parameters["properties"]) == {"kind", "speakers", "rolls", "outcome"}
    assert handoff.parameters["required"] == ["kind"]
    assert handoff.parameters["properties"]["kind"]["enum"] == ["speak", "roll", "end"]
    (checks, _) = handoff.parameters["properties"]["rolls"]["anyOf"]
    # Each check is the RollSpec model, defined once in the root $defs its reference names.
    assert checks["items"] == {"$ref": "#/$defs/RollSpec"}
    spec = handoff.parameters["$defs"]["RollSpec"]
    assert spec["required"] == ["seat", "formula", "basis"]
    assert set(spec["properties"]) == {"seat", "formula", "reason", "private_outcome", "basis", "target", "comparator"}
    direct = next(t for t in gm_tools.catalogue() if t.name == "roll_dice")
    assert direct.parameters["required"] == ["formula", "actor"]
    # No comparison is implied: both tools ask for one with a target, and neither schema carries a default to copy.
    for comparator in (spec["properties"]["comparator"], direct.parameters["properties"]["comparator"]):
        assert comparator["anyOf"] == [{"enum": [">=", "<=", ">", "<"], "type": "string"}, {"type": "null"}]
        assert comparator["default"] is None and "whenever you give a target" in comparator["description"]
    # An unidentified extra keeps the same public label in every field the table sees.
    assert "name or description the players know" in direct.parameters["properties"]["actor"]["description"]
    assert "public labels" in direct.parameters["properties"]["basis"]["description"]
    scene = next(t for t in gm_tools.catalogue() if t.name == "update_scene")
    removal = scene.parameters["properties"]["remove_members"]["description"]
    assert "Removed seats miss this beat’s narration and outcome" in removal
    assert direct.parameters["properties"]["private_outcome"] == spec["properties"]["private_outcome"]
    formula = spec["properties"]["formula"]["description"]
    assert direct.parameters["properties"]["formula"]["description"] == formula
    assert "2d8kh1+2" in formula and "2d8kl1+2" in formula
    # The scene sees the question for either kind of open roll.
    for properties in (spec["properties"], direct.parameters["properties"]):
        assert properties["reason"]["type"] == "string"
        assert properties["reason"]["default"] == ""
        assert "before rolling" in properties["reason"]["description"]
        assert "hidden answer" in properties["reason"]["description"]
    # An AI seat speaks, acts or holds back in its reply text, so its one tool keeps its notebook: there is no tool to
    # pass the turn. Its notebook comes with each turn, so there is no tool to read it either.
    assert [t.name for t in seat_tools.catalogue()] == ["write_note"]
    # A seated NPC's catalogue is the same.
    oren = await _tools(bench, game.id, "Oren")
    assert oren.seat.role == "npc" and [t.name for t in oren.catalogue()] == ["write_note"]
    give_clue = next(t for t in gm_tools.catalogue() if t.name == "give_clue")
    assert set(give_clue.parameters["properties"]) == {"title", "text", "doc", "image", "seats"}
    assert give_clue.parameters.get("required", []) == []


async def test_a_seats_private_records_hold_only_the_clues_it_can_see(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, mara, quinn = seats["GM"], seats["Mara"], seats["Quinn"]
    async with bench.env.write():
        await bench.table.write_note(game.id, mara.id, "Mara suspects the ferryman.")
        await bench.table.write_note(game.id, quinn.id, "Quinn plans to run.")
        await bench.table.write_note(game.id, gm.id, "The ferryman is the thief.")
        await bench.table.reveal(game.id, title="Harbor chart", text="The coves.")
        await bench.table.reveal(game.id, seats=[mara.id], title="Letter", text="Meet at midnight.")
        await bench.table.reveal(game.id, seats=[quinn.id], title="Ledger", text="Debts unpaid.")
        await bench.table.write_director_brief(game.id, "## Now\nThe mill burns.", through_seq=0)
    fresh = await bench.open()
    quinn_fresh = (await bench.seats(fresh.id))["Quinn"]
    # Only the clues need restoring. The notebook travels with the next turn.
    async with bench.env.read():
        seen = json.loads(await private_records(bench.table, mara.game_id, mara.id))
        empty = await private_records(bench.table, quinn_fresh.game_id, quinn_fresh.id)
    assert seen == {
        "clues": [
            {"to": "scene", "title": "Harbor chart", "text": "The coves."},
            {"to": ["Mara"], "title": "Letter", "text": "Meet at midnight."},
        ],
    }
    assert empty == ""


async def test_search_and_listing_cover_only_bound_material_and_the_reference_counts_only_what_is_bound(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    content = (await bench.games.version(game)).content
    index = documents_by_path(content)
    found = json.loads(await tools.search_docs(deps, "harbor"))
    # One search over everything the game binds: no scope to choose and none reported.
    assert set(found) == {"results"}
    assert all(set(row) == {"ref", "name", "doc_type", "excerpt"} for row in found["results"])
    assert {index[row["ref"]].name for row in found["results"]} == {"Mara", "Quinn", "Tavern"}
    assert {row["name"]: row["doc_type"] for row in found["results"]} == {
        "Mara": "character",
        "Quinn": "character",
        "Tavern": "text",
    }
    # A game without rules or worlds has no such documents, and the retired scopes are not document types.
    for retired in ("rule", "world", "module"):
        with pytest.raises(ValidationError, match="available_doc_types are: character, text") as refused:
            await tools.search_docs(deps, "harbor", retired)
        assert refused.value.details == {"available_doc_types": ["character", "text"]}
    reference = frozen_reference(await bench.turns.narrator_instructions(game, content, list(seats.values())))
    # Only the module is bound: no world or rule scope is counted, not even as empty, and nothing is core.
    assert reference["library_counts"] == {"module": {"doc_types": {"character": 3, "text": 2}}}
    assert "core_rules" not in reference
    assert reference["seated_cast"] == [
        {"name": "Mara", "role": "player", "ref": "Mara"},
        {"name": "Quinn", "role": "player", "ref": "Quinn"},
        {"name": "Oren", "role": "npc", "ref": "Oren"},
    ]
    # Browsing covers the same bound material, each seated character with its seat; an unbound scope lists nothing.
    listed = json.loads(await tools.list_docs(deps))
    tags = {index[item["ref"]].name: (item["doc_type"], item.get("seat")) for item in listed["items"]}
    assert tags == {
        "Mara": ("character", "player"),
        "Quinn": ("character", "player"),
        "Oren": ("character", "npc"),
        "Tavern": ("text", None),
        "Title Page": ("text", None),
    }
    for scope in ("world", "rule"):
        assert json.loads(await tools.list_docs(deps, scope=scope)) == {"items": [], "total": 0, "has_more": False}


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
    assert (mara["doc_type"], mara["has_avatar"]) == ("character", False)
    # A reference no bound document answers to (including legacy qualifiers) is refused as unknown.
    for ref in ("rule:Combat", "Combat"):
        with pytest.raises(ValidationError, match=f"No document of this game matches {ref!r}"):
            await tools.read_doc(deps, ref)


async def test_a_human_gms_npc_lines_voice_extras_and_redirect_seated_cast_to_their_own_floor(bench):
    # The AI GM has no act_as any more; a human GM still voices extras directly with speak_as (/npc-lines).
    game = await bench.open(bench.me(), bench.human_gm())
    seats = await bench.seats(game.id)
    before = len(await bench.visible(game.id, None))
    # A seated character is told apart from an extra, with who controls it, where it is and how to give it the floor.
    with pytest.raises(ValidationError) as present:
        async with bench.env.write():
            await bench.table.speak_as(game.id, "mara", speech="Hello.")
    assert present.value.message == (
        "Mara is a seated cast member with their own controller (a human player), not an unseated extra: only that "
        "controller writes their words, decisions and actions. Mara is on scene: call on them to give them the floor."
    )
    with pytest.raises(ValidationError) as away:
        async with bench.env.write():
            await bench.table.speak_as(game.id, "Oren", action="Slips a note under the door.")
    assert "their own controller (an AI controller), not an unseated extra" in away.value.message
    assert away.value.message.endswith(
        "Oren is off scene: if the fiction has them physically present, bring them on scene first and then call on "
        "them; otherwise leave them out of this beat."
    )
    # A refusal publishes nothing.
    assert len(await bench.visible(game.id, None)) == before
    async with bench.env.write():
        await bench.table.speak_as(game.id, "Ferryman", speech="All aboard.", action="Casts off the line.")
    published = (await bench.visible(game.id, None))[before:]
    assert [(e.kind, e.text, e.detail.voice, e.author_seat_id) for e in published] == [
        ("speech", "All aboard.", "Ferryman", seats["GM"].id),
        ("action", "Casts off the line.", "Ferryman", seats["GM"].id),
    ]
    # The lines take no turn: the floor stays with the GM.
    assert (await bench.games.game(game.id)).floor_queue == (GM,)
    with pytest.raises(ValidationError, match="Supply speech or action"):
        async with bench.env.write():
            await bench.table.speak_as(game.id, "Ferryman")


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
    (anchor,) = (await bench.visible(game.id, None))[events:]
    assert (anchor.kind, anchor.text, anchor.visibility.kind) == ("system", "Entered: Oren", "gm_only")
    assert all(not anchor.visibility.visible_to(seats[n].id) for n in ("Mara", "Quinn", "Oren"))
    await tools.update_scene(deps, add_members=["Oren"])
    assert len(await bench.visible(game.id, None)) == events + 1
    receipt = await tools.update_scene(deps, title="Belfry", remove_members=["Mara"])
    assert "left: Mara" in receipt and "miss narration until they rejoin" in receipt
    assert 'on_scene: ["Quinn", "Oren"], off_scene: ["Mara"]' in receipt
    unchanged = await tools.update_scene(deps, title="Belfry")
    assert 'off_scene: ["Mara"]' in unchanged and "miss narration" not in unchanged
    on_scene = {n: s.on_scene for n, s in (await bench.seats(game.id)).items()}
    assert on_scene == {"GM": True, "Mara": False, "Quinn": True, "Oren": True}
    (heading,) = (await bench.visible(game.id, None))[events + 1 :]
    assert (heading.kind, heading.text) == ("scene", "Belfry")
    await tools.update_scene(deps, remove_members=["Quinn"])
    (exit_event,) = (await bench.visible(game.id, None))[events + 2 :]
    assert (exit_event.kind, exit_event.text, exit_event.visibility.kind) == ("system", "Left: Quinn", "gm_only")
    assert exit_event.author_seat_id == seats["GM"].id
    with pytest.raises(ValidationError):
        await tools.update_scene(deps, add_members=["Quinn"], remove_members=["Quinn"])


async def test_update_scene_entry_cue_reaches_only_entering_seats_without_clue_pollution(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, mara, quinn, oren = seats["GM"], seats["Mara"], seats["Quinn"], seats["Oren"]
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, gm.id)
    with pytest.raises(ValidationError, match="requires add_members"):
        await tools.update_scene(deps, entry_cue="Footsteps echo behind the door.")
    cue = "Three crisp knocks sound outside the oak door; Mara says not to open it yet."
    out = await tools.update_scene(deps, add_members=["Oren"], entry_cue=cue)
    assert "entered: Oren" in out and "Entry cue delivered to Oren." in out
    # Only the entering seat and the GM receive the cue, as a scene-free system event (no reveal clue).
    oren_events = await bench.visible(game.id, oren.id)
    gm_events = await bench.visible(game.id, gm.id)
    mara_events = await bench.visible(game.id, mara.id)
    quinn_events = await bench.visible(game.id, quinn.id)
    cue_events = [e for e in gm_events if e.detail.mechanics.get("entry_cue") is True]
    assert len(cue_events) == 1
    assert cue_events[0].kind == "system" and cue_events[0].text == cue
    assert cue_events[0].visibility.kind == "seats"
    assert set(cue_events[0].visibility.seat_ids) == {gm.id, oren.id}
    assert any(e.id == cue_events[0].id for e in oren_events)
    assert not any(e.id == cue_events[0].id for e in mara_events)
    assert not any(e.id == cue_events[0].id for e in quinn_events)
    assert not [e for e in gm_events if e.kind == "reveal"]


async def test_public_rolls_reject_internal_paths_citations_and_degenerate_keep_selectors(bench):
    game = await _table_with_extras(bench, bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    # Internal directory paths and explicit ref: citations are rejected in public roll fields.
    with pytest.raises(ValidationError, match="internal document paths or citations"):
        await tools.handoff(
            deps,
            "roll",
            rolls=[RollSpec(seat="Mara", formula="1d20+2", reason="Listen", basis="WIS +2 (Cast/Bell Keeper)")],
        )
    with pytest.raises(ValidationError, match="internal document paths or citations"):
        await tools.handoff(
            deps,
            "roll",
            rolls=[RollSpec(seat="Mara", formula="1d20+2", reason="Check ref: Cast/Bell Keeper", basis="WIS +2")],
        )
    with pytest.raises(ValidationError, match="internal document paths or citations"):
        await tools.roll_dice(deps, "1d20+1", "Sentry", reason="Spot", basis="Alertness (ref: Cast/Bell Keeper)")
    # Private fields and secret rolls remain unrestricted.
    secret = json.loads(
        await tools.roll_dice(
            deps,
            "1d20+1",
            "Bell Keeper",
            reason="Notice Mara (ref: Cast/Bell Keeper)",
            basis="Cast/Bell Keeper +1",
            secret=True,
        )
    )
    assert secret["secret"] is True
    # Degenerate keep selectors that drop zero dice (such as 1d20kl1 or 2d20kh2) are rejected.
    for bad in ("1d20kl1+3", "1d20kh1", "2d20kh2+1"):
        with pytest.raises(ValidationError, match="drops nothing"):
            await tools.handoff(
                deps,
                "roll",
                rolls=[RollSpec(seat="Mara", formula=bad, reason="Sneak", basis="DEX +3")],
            )
        with pytest.raises(ValidationError, match="drops nothing"):
            await tools.roll_dice(deps, bad, "Sentry", reason="Spot", basis="WIS +1")
    # Valid keep selectors and clean public basis/reason with internal path only in private_outcome succeed.
    await tools.handoff(
        deps,
        "roll",
        rolls=[
            RollSpec(
                seat="Mara",
                formula="2d20kl1+3",
                reason="Move past the bell house",
                basis="DEX +3, disadvantage on heavy boots",
                private_outcome="DC 12 from Cast/Bell Keeper; failure wakes the keeper.",
                target=12,
                comparator=">=",
            )
        ],
    )
    assert tools.handoff_plan is not None and tools.handoff_plan.kind == "roll"


async def test_a_roll_with_a_target_states_how_it_is_compared(bench):
    """An omitted comparator is refused: read as >=, it would turn a roll-under success into a failure."""
    game = await bench.open(bench.me("Mara"))
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    recorded = len(await bench.visible(game.id, None))
    due = "target 60 needs its comparator"
    with pytest.raises(ValidationError, match=due):
        await tools.roll_dice(deps, "1d100", "Sentry", "Spot", basis="Spot 60", target=60)
    unstated = [_spec("Mara", "Listen"), _spec("Mara", "Spot", formula="1d100", target=60)]
    with pytest.raises(ValidationError, match=due):
        await tools.handoff(deps, "roll", rolls=unstated)
    # No die was rolled and no check was requested, so a corrected call still goes through.
    assert tools.handoff_plan is None and len(await bench.visible(game.id, None)) == recorded

    prompts: list[str] = []
    check = _check("Mara", "Spot", formula="1d100", target=60)
    replies = iter(
        [
            _handoff("roll", rolls=[check]),
            _handoff("roll", rolls=[check | {"comparator": "<="}]),
            "Something moves in the fog.",
        ]
    )

    def respond(messages, seed):
        prompts.append(messages[-1].content)
        reply = next(replies)
        return narration(reply) if isinstance(reply, str) else json.dumps(reply)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    bench.dice.faces = [37]
    assert await bench.step(game.id) == "gm"
    # The model reads the refusal as the failed call's result and states the comparison in the same beat.
    assert due in prompts[1] and "<= or < when a low roll does" in prompts[1]
    async with bench.env.write():
        rolled = await bench.table.roll(game.id, seats["Mara"].id)
    outcome = rolled.detail.roll
    assert (outcome.value, outcome.comparator, outcome.target, outcome.success) == (37, "<=", 60, True)


async def test_rolls_record_their_basis(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    hidden = json.loads(
        await tools.roll_dice(deps, "1d20+2", "Sentry", "Spot", basis="WIS 14 (+2)", target=12, comparator=">=")
    )
    assert hidden["basis"] == "WIS 14 (+2)"
    receipt = await tools.handoff(
        deps,
        "roll",
        rolls=[
            RollSpec(seat="Quinn", formula="1d20+1", reason="Climb", basis="STR 12 (+1)", target=10, comparator="<="),
            RollSpec(seat="Mara", formula="1d20", reason="Listen", basis="WIS 10 (+0)"),
        ],
    )
    assert "Quinn (formula: 1d20+1, comparator: <=, target: 10)" in receipt
    assert "Mara (formula: 1d20, comparator: >=, target: ungraded)" in receipt
    async with bench.env.write():
        requests = await bench.table.request_rolls(game.id, tools.handoff_plan.rolls)
        climbed = await bench.table.roll(game.id, seats["Quinn"].id)
    assert climbed.detail.roll.basis == "STR 12 (+1)"
    assert requests[0].detail.mechanics["requested_roll"]["basis"] == "STR 12 (+1)"
    async with bench.env.read():
        assert (await bench.games.view(game.id, seats["Mara"])).pending_roll.basis == "WIS 10 (+0)"
    async with bench.env.write():
        rolled = await bench.table.roll(game.id, seats["Mara"].id)
        # A human GM may still request a check without a basis; the request event then keeps its earlier shape.
        plain = await bench.table.request_roll(game.id, seats["Mara"].id, "Search", formula="1d6")
    assert rolled.detail.roll.basis == "WIS 10 (+0)"
    assert "basis" not in plain.detail.mechanics["requested_roll"]


def test_rejected_roll_json_is_private_in_both_the_call_and_the_structured_retry():
    broken = '{"private_outcome":"Hidden finding"'
    call = {"part_kind": "tool-call", "tool_name": "roll_dice", "args": broken}
    retry = {
        "part_kind": "tool-return",
        "tool_name": "roll_dice",
        "outcome": "retried",
        "content": [{"type": "json_invalid", "input": broken}],
    }
    raw = json.dumps([{"parts": [call]}, {"parts": [retry]}])
    public = json.dumps(trace_messages(raw))
    assert "private_outcome" not in public and "Hidden finding" not in public
    assert "roll_dice" in public and "retried" in public


async def test_roll_outcomes_stay_in_the_gm_conversation_across_adjudication(bench):
    game = await bench.open(bench.me("Mara"), bench.me("Quinn"))
    seats = await bench.seats(game.id)
    gm, mara, quinn = seats["GM"], seats["Mara"], seats["Quinn"]
    bench.dice.faces = [12, 5, 17]
    direct = "The ferryman recognizes the stolen seal."
    hidden = "There are three knocks behind the panel."
    reason = "Listen at the door"
    check = {"formula": "1d20", "basis": "No modifier applies.", "target": 12, "comparator": ">="}
    TestProviderControl.register_responder(
        Purpose.gm_turn,
        _reply(
            {
                "tool_name": "roll_dice",
                "arguments": {**check, "actor": "Ferryman", "reason": "  ", "private_outcome": direct},
            },
            _handoff(
                "roll",
                rolls=[
                    {**check, "seat": "Mara", "private_outcome": hidden},
                    {**check, "seat": "Quinn", "reason": reason},
                ],
            ),
            "The wind whistles under the door.",
            _handoff("speak", speakers=["Mara"]),
            "The wind dies down.",
        ),
    )

    def public_only(payload: str) -> None:
        for marker in ("private_outcome", direct, hidden):
            assert marker not in payload

    assert await bench.step(game.id) == "gm"
    window = await bench.env.repos.conversation_windows.get(gm.id)
    assert direct in window.messages_json and hidden in window.messages_json
    for roller, expected_reason in ((mara, ""), (quinn, reason)):
        public_only((await bench.games.game(game.id)).model_dump_json())
        async with bench.env.read():
            for viewer in (mara, quinn, gm, None):
                view = await bench.games.view(game.id, viewer)
                public_only(view.model_dump_json())
                assert (view.pending_roll.seat_id, view.pending_roll.reason) == (roller.id, expected_reason)
        async with bench.env.write():
            await bench.table.roll(game.id, roller.id)

    assert await bench.step(game.id) == "gm"
    resumed = await bench.env.repos.conversation_windows.get(gm.id)
    assert direct in resumed.messages_json and hidden in resumed.messages_json
    # The owner sees every event, including any that might have been marked GM-only.
    events = await bench.visible(game.id, None)
    for event in events:
        public_only(event.model_dump_json())
    assert [e.text for e in events if "requested_roll" in e.detail.mechanics] == [
        "Mara: 1d20",
        f"Quinn: {reason} (1d20)",
    ]
    rolls = [e.detail.roll for e in events if e.kind == "roll"]
    assert [(roll.actor, roll.reason, roll.value, roll.success) for roll in rolls] == [
        ("Ferryman", "", 12, True),
        ("Mara", "", 5, False),
        ("Quinn", reason, 17, True),
    ]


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
    # A calculation validates every edit before it writes any of them: one invalid edit rejects them all.
    rows = await bench.env.repos.game_state.for_game(game.id)
    last = await bench.env.repos.game_events.last_seq(game.id)
    for code, error in (
        ("set_doc('Quinn', 'hp', 5)\nset_doc('Mara', 'hp', 'x')", "expects a number"),
        ("set_doc('Mara', 'hp', 3)\nset_doc('Quinn', 'stance', 'angry')", "must be one of"),
        ("set_doc('Quinn', 'hp', 5)\nset_doc('Mara', ' ', 2)", "Supply text between 1 and"),
    ):
        calc, seq = await bench.table.prepare_calculation(game.id, code, "Bad")
        with pytest.raises(ValidationError, match=error):
            async with bench.env.write():
                await bench.table.record_calculation(game.id, calc, expected_seq=seq)
        assert await bench.env.repos.game_state.for_game(game.id) == rows
        assert await bench.env.repos.game_events.last_seq(game.id) == last
    assert await bench.env.repos.game_state.get(game.id, quinn.entity_id, "hp") is None
    # Every value belongs to a module document: a value without one is refused before anything is written.
    with pytest.raises(ValidationError, match="Name the module document"):
        async with bench.env.write():
            await bench.table.set_state(game.id, " ", "alarm", "ringing")
    assert await bench.env.repos.game_events.last_seq(game.id) == last
    async with bench.env.write():
        tavern = await bench.table.set_state(game.id, "Tavern", "open", True)
        cleared = await bench.table.set_state(game.id, "Mara", "hp", None)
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
            deps, "set_doc('Mara', 'HP', docs['Mara']['hp'] - 3)\nset_doc('Tavern', 'alarm', 'ringing')", "Wound"
        )
    )
    # The document, the stored key, the live value before and the committed value, in the order of the calls.
    assert wound == {
        "result": None,
        "note": CALCULATION_RESULT_NOTE,
        "committed_edits": [
            {"doc": "Mara", "key": "hp", "previous": 10, "value": 7},
            {"doc": "Tavern", "key": "alarm", "previous": None, "value": "ringing"},
        ],
    }
    assert json.loads(await tools.read_doc(deps, "Mara"))["attributes"]["hp"] == 7
    healed = json.loads(
        await tools.calculate(deps, "set_doc('Mara', 'hp', None)\nset_doc('Tavern', 'alarm', None)\n'healed'", "Rest")
    )
    # A value of None clears the runtime value: the frozen attribute is the committed value again.
    assert healed == {
        "result": "healed",
        "note": CALCULATION_RESULT_NOTE,
        "committed_edits": [
            {"doc": "Mara", "key": "hp", "previous": 7, "value": 10, "cleared": True},
            {"doc": "Tavern", "key": "alarm", "previous": "ringing", "value": None, "cleared": True},
        ],
    }
    assert await bench.env.repos.game_state.for_game(game.id) == ()
    assert json.loads(await tools.read_doc(deps, "Mara"))["attributes"]["hp"] == 10
    assert json.loads(await tools.calculate(deps, "1 + 1", "Sum")) == {
        "result": 2,
        "committed_edits": [],
        "note": CALCULATION_RESULT_NOTE,
    }
    calculations = [e for e in await bench.visible(game.id, None) if e.kind == "calculation"]
    assert [e.detail.mechanics["committed_edits"] for e in calculations] == [
        wound["committed_edits"],
        healed["committed_edits"],
    ]


async def _aliased_game(bench):
    """A game whose module gives Mara two aliases and a strength score."""
    modules = await bench.env.load(ModuleService)
    entities = await bench.env.load(EntityService)
    async with bench.env.write():
        await entities.update_entity(
            bench.entity("Mara"), aliases=["Captain Mara", "Cap"], attributes={"hp": 10, "str": 14}
        )
        version = await modules.save_version(bench.seeded.module_id)
        game = await bench.games.open(version.id, plans=(bench.me(),))
    bench.opened.append(game.id)
    seats = await bench.seats(game.id)
    return game, seats, await _tools(bench, game.id), _deps(game.id, seats["GM"].id)


async def _since(bench, game, seq):
    return [e for e in await bench.visible(game.id, None) if e.seq > seq]


@pytest.mark.parametrize("surface", ["tool", "desk"])
@pytest.mark.parametrize(
    ("code", "result", "saved_hp"),
    [
        ("docs['Cap']['hp'] = 1\ndocs['Mara']['hp']", 1, 27),
        ("set_doc('Cap', 'hp', 1)\ndocs['Mara']['hp']", 1, 1),
        ("docs['Cap']['hp'] = 1\nset_doc('Mara', 'hp', 5)\ndocs['Cap']['hp']", 5, 5),
    ],
    ids=["direct-mutation", "set-doc", "mixed"],
)
async def test_calculation_cues_distinguish_output_from_saved_attributes(bench, surface, code, result, saved_hp):
    game, seats, tools, deps = await _aliased_game(bench)
    async with bench.env.write():
        await bench.table.set_state(game.id, "Mara", "hp", 27)
    seq = await bench.env.repos.game_events.last_seq(game.id)
    if surface == "tool":
        cue = json.loads(await tools.calculate(deps, code, "Check HP"))
    else:
        calc, input_seq = await bench.table.prepare_calculation(game.id, code, "Check HP")
        async with bench.env.write():
            event = await bench.table.record_calculation(game.id, calc, expected_seq=input_seq)
        cue = event.detail.mechanics
    assert cue["result"] == result
    expected_edits = [] if saved_hp == 27 else [{"doc": "Mara", "key": "hp", "previous": 27, "value": saved_hp}]
    assert cue["committed_edits"] == expected_edits
    assert "Direct changes to docs or rolls are discarded" in cue["note"]
    assert "not the saved document attributes" in cue["note"]
    assert "Only committed_edits are saved" in cue["note"]
    assert (await bench.env.repos.game_state.get(game.id, seats["Mara"].entity_id, "hp")).value == saved_hp
    assert json.loads(await tools.read_doc(deps, "Mara"))["attributes"]["hp"] == saved_hp
    events = await _since(bench, game, seq)
    audits = [e for e in events if e.kind == "calculation"]
    if surface == "tool" and not expected_edits:
        assert events == []
    else:
        (audit,) = audits
        assert audit.visibility.kind == "gm_only"
        assert json.loads(audit.text) == {"result": result, "committed_edits": expected_edits, "note": cue["note"]}
        assert audit.detail.mechanics["note"] == cue["note"]


async def test_calculate_commits_a_set_doc_change_with_its_state_and_audit_events(bench):
    game, seats, tools, deps = await _aliased_game(bench)
    gm, mara = seats["GM"], seats["Mara"]
    seq = await bench.env.repos.game_events.last_seq(game.id)
    code = "set_doc('Mara', 'hp', docs['Mara']['hp'] - 5)"
    reply = json.loads(await tools.calculate(deps, code, "Arrow"))
    edit = {"doc": "Mara", "key": "hp", "previous": 10, "value": 5}
    # Nothing is returned, and nothing has to be: the change itself is the outcome.
    assert reply == {"result": None, "committed_edits": [edit], "note": CALCULATION_RESULT_NOTE}
    state, audit = await _since(bench, game, seq)
    assert (state.kind, state.detail.state.doc_key, state.detail.state.key, state.detail.state.value) == (
        "state",
        mara.entity_id,
        "hp",
        5,
    )
    assert state.visibility == EventVisibility(kind="seats", seat_ids=(gm.id, mara.id))
    assert (audit.kind, audit.visibility.kind, audit.author_seat_id) == ("calculation", "gm_only", gm.id)
    assert audit.detail.mechanics == {"code": code, "reason": "Arrow", **reply}
    assert (await bench.env.repos.game_state.get(game.id, mara.entity_id, "hp")).value == 5


async def test_calculate_changes_one_document_through_any_of_its_aliases(bench):
    game, seats, tools, deps = await _aliased_game(bench)
    mara = seats["Mara"]
    reply = json.loads(
        await tools.calculate(
            deps,
            "hp = docs['Captain Mara']['hp'] - 3\nset_doc('Captain Mara', 'hp', hp)\nset_doc('Cap', 'hp', hp - 2)\n"
            "docs['Mara']['hp']",
            "Hits",
        )
    )
    # Every reference names the one document, and the calls commit in order. The last write is visible immediately.
    assert reply == {
        "result": 5,
        "note": CALCULATION_RESULT_NOTE,
        "committed_edits": [
            {"doc": "Mara", "key": "hp", "previous": 10, "value": 7},
            {"doc": "Mara", "key": "hp", "previous": 7, "value": 5},
        ],
    }
    rows = await bench.env.repos.game_state.for_game(game.id)
    assert [(row.doc_key, row.key, row.value) for row in rows] == [(mara.entity_id, "hp", 5)]
    for ref in ("Mara", "Captain Mara", "Cap"):
        assert json.loads(await tools.read_doc(deps, ref))["attributes"]["hp"] == 5
    seen = json.loads(await tools.calculate(deps, "[docs['Cap']['hp'], docs['Captain Mara'] is docs['Mara']]", "See"))
    assert seen == {"result": [5, True], "committed_edits": [], "note": CALCULATION_RESULT_NOTE}


async def test_set_doc_with_none_clears_an_attribute_back_to_the_frozen_value(bench):
    game, _, tools, deps = await _aliased_game(bench)
    for ref in ("Captain Mara", "Cap", "Mara"):
        wounded = json.loads(await tools.calculate(deps, "set_doc('Mara', 'hp', 4)", "Wound"))
        assert wounded["committed_edits"] == [{"doc": "Mara", "key": "hp", "previous": 10, "value": 4}]
        # Deleting or nulling an attribute of docs is local to the calculation, so it clears nothing.
        kept = json.loads(await tools.calculate(deps, f"docs[{ref!r}]['hp'] = None\ndocs['Mara'].pop('hp')", "Heal"))
        assert kept == {"result": None, "committed_edits": [], "note": CALCULATION_RESULT_NOTE}
        cleared = json.loads(await tools.calculate(deps, f"set_doc({ref!r}, 'hp', None)\ndocs['Mara']['hp']", "Heal"))
        assert cleared["result"] == 10
        assert cleared["committed_edits"] == [
            {"doc": "Mara", "key": "hp", "previous": 4, "value": 10, "cleared": True}
        ], ref
        assert await bench.env.repos.game_state.for_game(game.id) == ()
        assert json.loads(await tools.read_doc(deps, "Mara"))["attributes"]["hp"] == 10


async def test_a_pure_calculation_writes_no_event_and_no_result_reaches_the_scene(bench):
    game, seats, tools, deps = await _aliased_game(bench)
    assert "secret" not in inspect.signature(TurnTools.calculate).parameters
    seq = await bench.env.repos.game_events.last_seq(game.id)
    code = "import math\nmath.floor((docs['Mara']['str'] - 10) / 2)"
    modifier = json.loads(await tools.calculate(deps, code, "Strength modifier"))
    # Scratch math stays in the tool result: no calculation event, no state, nothing on the scene.
    assert modifier == {"result": 2, "committed_edits": [], "note": CALCULATION_RESULT_NOTE}
    assert await _since(bench, game, seq) == []
    assert await bench.env.repos.game_state.for_game(game.id) == ()
    # A calculation that changes a document records the change and one audit event behind the screen, whatever its
    # result: a scalar never reaches the scene.
    changed = json.loads(await tools.calculate(deps, "set_doc('Mara', 'hp', 9)\n4", "Check"))
    assert changed == {
        "result": 4,
        "committed_edits": [{"doc": "Mara", "key": "hp", "previous": 10, "value": 9}],
        "note": CALCULATION_RESULT_NOTE,
    }
    state, audit = await _since(bench, game, seq)
    assert (state.kind, state.author_seat_id, state.visibility.kind) == ("state", seats["GM"].id, "seats")
    assert (audit.kind, audit.author_seat_id, audit.visibility.kind) == ("calculation", seats["GM"].id, "gm_only")


async def test_an_invalid_calculation_writes_nothing(bench):
    game, _, tools, deps = await _aliased_game(bench)
    await tools.calculate(deps, "set_doc('Mara', 'hp', 7)\nset_doc('Tavern', 'round', 1)", "Setup")
    rows = await bench.env.repos.game_state.for_game(game.id)
    last = await bench.env.repos.game_events.last_seq(game.id)
    for code, error in (
        ("set_doc('Mara', 'hp', 1)\nset_doc('Nobody', 'hp', 1)", "KeyError: docs has no document 'Nobody'"),
        ("set_doc('Mara', 'hp', 1)\nset_doc('Mara', 'pair', (1, 2))", "The value of set_doc must be JSON"),
        ("set_doc('Mara', 'hp', 1)\nset_doc('Mara', 'hp')", "set_doc() missing 1 required positional argument"),
        ("set_doc('Mara', 'hp', 1)\nstate['alarm'] = True", "NameError: name 'state' is not defined"),
        ("set_doc('Mara', 'hp', 1)\nset_doc('Cap', 'hp', 2)\n1 / 0", "ZeroDivisionError"),
        ("set_doc('Mara', 'hp', 1)\nset_doc('Tavern', 'K' * 200, 2)", "Supply text between 1 and"),
    ):
        with pytest.raises(ValidationError, match=re.escape(error)):
            await tools.calculate(deps, code, "Bad")
        assert await bench.env.repos.game_state.for_game(game.id) == rows, code
        assert await bench.env.repos.game_events.last_seq(game.id) == last, code


async def _world_bound_game(bench):
    """A game whose module binds a world, rewrites one of its documents and plays with a rule document."""
    from fireside_authoring.service.modules import ModuleService
    from fireside_models.rule import RuleDocument
    from fireside_authoring.service.entities import EntityService
    from fireside_authoring.service.references import WorldReferenceService
    from fireside_authoring.service.worlds import WorldService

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
    assert json.loads(await tools.read_doc(deps, "Sea Serpent"))["attributes"] == {"hp": 30}
    assert json.loads(await tools.read_doc(deps, "Combat"))["attributes"] == {"round": 1}
    # Bound rule and world documents are read-only: set_state refuses them before writing anything, and calculate's
    # docs holds module documents only, so set_doc cannot name one.
    for ref in (f"{source.name}/Sea Serpent", "Sea Serpent", "Combat", serpent.id):
        with pytest.raises(ValidationError, match="bound rule or world material") as refused:
            async with bench.env.write():
                await bench.table.set_state(game.id, ref, "hp", 25)
        assert "Record runtime values on a module document." in refused.value.message
        with pytest.raises(ValidationError, match=re.escape(f"KeyError: docs has no document {ref!r}")):
            await tools.calculate(deps, f"set_doc('Mara', 'hp', 5)\nset_doc({ref!r}, 'hp', 25)", "Strike")
        with pytest.raises(ValidationError, match=f"KeyError: {re.escape(ref)}"):
            await tools.calculate(deps, f"set_doc('Mara', 'hp', 5)\ndocs[{ref!r}]['hp']", "Strike")
    assert await bench.env.repos.game_state.for_game(game.id) == ()
    # A module rewrite of a world document is a module document: set_state reaches it under its world path or
    # its own name, and calculate under its own name.
    lit = json.loads(await tools.calculate(deps, "set_doc('Beacon', 'lit', True)", "Light"))
    assert lit["committed_edits"] == [{"doc": "Beacon", "key": "lit", "previous": False, "value": True}]
    async with bench.env.write():
        dimmed = await bench.table.set_state(game.id, f"{source.name}/Beacon", "lit", None)
    assert (dimmed.detail.state.doc_name, dimmed.detail.state.value) == ("Beacon", False)
    lit = json.loads(await tools.calculate(deps, "set_doc('Beacon', 'lit', True)", "Light"))
    assert lit["committed_edits"] == [{"doc": "Beacon", "key": "lit", "previous": False, "value": True}]
    async with bench.env.write():
        await bench.table.set_state(game.id, "Tavern", "open", True)
    readable = json.loads(
        await tools.calculate(deps, "[sorted(docs), docs['Beacon']['lit'], docs['Tavern']['open']]", "Read")
    )
    assert readable["result"] == [["Beacon", "Mara", "Oren", "Quinn", "Tavern", "Title Page"], True, True]
    assert json.loads(await tools.read_doc(deps, "Beacon"))["attributes"] == {"lit": True}
    # A value an earlier build stored under a world document, or as shared state under no document, stays out of
    # every view, as no write can reach it.
    async with bench.env.write() as repos:
        for doc_key in (serpent.id, ""):
            await repos.game_state.put(
                StateItem(game_id=game.id, doc_key=doc_key, key="hp", value=12, updated_at=bench.env.clock.now())
            )
    async with bench.env.read():
        desk = (await bench.games.view(game.id, None)).gm
    assert sorted((d.name, [(i.key, i.value) for i in d.state]) for d in desk.documents) == [
        ("Beacon", [("lit", True)]),
        ("Tavern", [("open", True)]),
    ]
    assert not any(d.name.startswith("ent_") for d in desk.documents)
    assert json.loads(await tools.read_doc(deps, "Sea Serpent"))["attributes"] == {"hp": 30}
    assert "Sea Serpent" not in json.loads(await tools.calculate(deps, "sorted(docs)", "List"))["result"]


async def test_an_end_handoff_publishes_the_closing_narration_before_the_game_closes(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    epilogue = "The fourth bell never rings.\n\nAt dawn Mara folds the letter away, and the harbor sleeps."
    outcome = "Gray Harbor keeps its secret, and the letter is never read again."
    requests = []

    def respond(messages, seed):
        requests.append(messages[-1].content)
        return json.dumps(_handoff("end", outcome=outcome)) if len(requests) == 1 else narration(epilogue)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    await bench.turns.run(game.id, seats["GM"].id)
    # One handoff and the narration: the completion check asks for nothing more on the closing turn.
    assert len(requests) == 2
    ended = await bench.games.game(game.id)
    assert (ended.status, ended.floor_queue, ended.channel.paused_queue) == ("ended", (), ())
    story = (await bench.games.events(game.id, mara)).events
    closing, last = story[-2:]
    for event in (closing, last):
        assert (event.kind, event.author_seat_id) == ("narration", seats["GM"].id)
        assert event.visibility.visible_to(mara.id)
    # The closing narration is on the scene before the game closes; the outcome follows it as the last lines.
    assert (closing.text, last.text) == (epilogue, outcome)
    assert closing.detail.beats == last.detail.beats == ()
    assert not [e for e in story if e.kind == "system"]
    _, transcript = await bench.games.transcript(game.id, mara)
    assert transcript.rstrip().endswith(f"{closing.text}\n\n{outcome}")
    session = await bench.env.repos.seat_turn_cursors.get(seats["GM"].id)
    assert session.last_synced_seq == last.seq
    assert await bench.games.next_step(game.id) == Step()
    # A human GM's plain end keeps the hidden system notice.
    human = await bench.open(bench.human_gm())
    async with bench.env.write():
        await bench.table.end(human.id)
    assert [(e.kind, e.text) for e in await bench.visible(human.id, None)] == [("system", "The game has ended.")]
    assert (await bench.games.game(human.id)).floor_queue == ()


async def test_an_unannounced_ending_is_steered_to_an_end_handoff(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    requests = []
    closing = "The bell falls silent over the empty quay."
    replies = iter(
        [
            narration(closing),
            _handoff("end", outcome="So ends the tale of Gray Harbor."),
            # Asked to finish, the model restates its block word for word around a private note.
            f"Handing the floor over as asked.\n{narration(closing)}",
        ]
    )

    def respond(messages, seed):
        requests.append(messages[-1].content)
        reply = next(replies)
        return reply if isinstance(reply, str) else json.dumps(reply)

    feedback = await tools.check_beat(narrated=True)
    assert "Call handoff once" in feedback and "use kind end" in feedback and "never repeat one" in feedback
    assert "Then write the beat's narration inside <narration>" in await tools.check_beat(narrated=False)
    with pytest.raises(ValidationError, match="kind end needs outcome"):
        await tools.handoff(_deps(game.id, seats["GM"].id), "end", outcome="  ")
    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    await bench.turns.run(game.id, seats["GM"].id)
    assert len(requests) == 3 and "use kind end" in requests[1] and "published as written" in requests[1]
    assert (await bench.games.game(game.id)).status == "ended"
    # The narration written before the handoff is the beat's: published once, before the outcome, and the note never.
    story = [e.text for e in await bench.visible(game.id, seats["Mara"].id) if e.kind == "narration"]
    assert story == [closing, "So ends the tale of Gray Harbor."]


async def test_end_handoff_preserves_beat_start_audience_even_after_remove_members(bench):
    game = await bench.open(bench.me("Mara"), bench.me("Quinn"))
    seats = await bench.seats(game.id)
    gm, mara, quinn, oren = seats["GM"], seats["Mara"], seats["Quinn"], seats["Oren"]
    # Oren starts off-scene; Mara and Quinn start on-scene. The GM removes Mara and ends in the same beat.
    assert mara.on_scene and quinn.on_scene and not oren.on_scene
    epilogue = "Mara vanishes into the alley while Quinn watches the lantern die."
    outcome = "The harbor keeps its peace until spring."
    TestProviderControl.register_responder(
        Purpose.gm_turn,
        _reply(
            {"tool_name": "update_scene", "arguments": {"remove_members": ["Mara"]}},
            _handoff("end", outcome=outcome),
            epilogue,
        ),
    )
    await bench.turns.run(game.id, gm.id)
    assert (await bench.games.game(game.id)).status == "ended"
    # Both beat-start participants (Mara and Quinn) receive the closing narration and outcome; Oren stays excluded.
    for seat in (mara, quinn):
        texts = [e.text for e in await bench.visible(game.id, seat.id) if e.kind == "narration"]
        assert texts[-2:] == [epilogue, outcome]
    oren_texts = [e.text for e in await bench.visible(game.id, oren.id) if e.kind == "narration"]
    assert epilogue not in oren_texts and outcome not in oren_texts


# ---------------------------------------------------------------- the two-tier cast


async def _table_with_extras(bench, *plans):
    """A table whose module also files three characters under Cast: the unseated Bell Keeper (alias Old Lantern)
    and the seated NPC sisters Asha and Bera, who share the alias Sister."""
    modules = await bench.env.load(ModuleService)
    entities = await bench.env.load(EntityService)
    worlds = await bench.env.load(WorldService)
    world_id = bench.seeded.world_id
    async with bench.env.write():
        world = await worlds.get_world(world_id)
        folder = TreeNode(id="dir_cast", kind="folder", name="Cast")
        await worlds.update_world(world_id, file_tree=(folder, *world.file_tree))
        await entities.create_entity(
            world_id, name="Bell Keeper", doc_type="character", aliases=("Old Lantern",), parent_id=folder.id
        )
        for name in ("Asha", "Bera"):
            await entities.create_entity(
                world_id,
                name=name,
                doc_type="character",
                aliases=("Sister",),
                meta=CharacterMeta(seat="npc"),
                parent_id=folder.id,
            )
        version = await modules.save_version(bench.seeded.module_id)
        game = await bench.games.open(version.id, plans=plans)
    bench.opened.append(game.id)
    return game


def _seat_uses(tools, deps, name: str):
    """Every tool argument that takes only a seated character, with what its refusal recommends for an extra.

    A speak handoff is not among them: it takes extras too, and the GM voices them.
    """
    check = _spec(name, "Ring the bell")
    scene = "Leave it out of add_members and remove_members: narrate its entrance or exit, and name it in a speak"
    return (
        (lambda: tools.update_scene(deps, add_members=[name]), scene),
        (lambda: tools.update_scene(deps, remove_members=[name]), scene),
        (lambda: tools.handoff(deps, "roll", rolls=[check]), "Roll for it yourself with roll_dice and narrate the"),
        (lambda: tools.give_clue(deps, title="Key", text="Brass.", seats=[name]), "It cannot hold a private clue"),
    )


async def test_seat_tools_tell_an_extra_from_a_seated_character_and_name_the_way_forward(bench):
    game = await _table_with_extras(bench)
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    before = len(await bench.visible(game.id, None))
    # An unseated character document is recognised by its name, alias or path, whatever the case.
    for name in ("Bell Keeper", "old lantern", "Cast/Bell Keeper"):
        for call, recovery in _seat_uses(tools, deps, name):
            with pytest.raises(ValidationError) as refused:
                await call()
            message = refused.value.message
            assert message.startswith(
                "Bell Keeper is an unseated extra, not a seated character: it has no seat, so it takes no part in "
                "scene membership, roll handoffs or private clues."
            )
            assert recovery in message
            assert "act_as" not in message
    # A name nobody answers to lists the seated cast by presence, and says what any other figure is.
    for call, recovery in _seat_uses(tools, deps, "Harbormaster"):
        with pytest.raises(ValidationError) as unknown:
            await call()
        message = unknown.value.message
        assert message.startswith("No seated character is named 'Harbormaster'.")
        roster = re.search(r"Seated characters on scene: (.+?); off scene: (.+?)\.", message)
        assert roster is not None
        assert {group: set(roster[group].split(", ")) for group in (1, 2)} == {
            1: {"Mara", "Quinn"},
            2: {"Oren", "Asha", "Bera"},
        }
        assert "Any other figure is an unseated extra." in message and recovery in message
    # An alias two seats share is refused with both names instead of a guess.
    for call, _ in _seat_uses(tools, deps, "sister"):
        with pytest.raises(ValidationError) as shared:
            await call()
        assert "'sister' matches more than one seated character (Asha, Bera)" in shared.value.message
        assert "Use one exact character name." in shared.value.message
    # None of the refusals touched the table.
    assert tools.handoff_plan is None
    assert len(await bench.visible(game.id, None)) == before
    assert {name for name, seat in (await bench.seats(game.id)).items() if seat.on_scene} == {"GM", "Mara", "Quinn"}
    # A seated character answers to the path of its document as well.
    assert "entered: Asha" in await tools.update_scene(deps, add_members=["Cast/Asha"])
    await tools.handoff(deps, "speak", speakers=["cast/asha", "Mara"])
    assert tools.handoff_plan.speakers == _speak(seats["Asha"], seats["Mara"])


async def test_a_speak_handoff_seats_the_cast_and_voices_every_other_name_in_order(bench):
    game = await _table_with_extras(bench)
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    content = (await bench.games.version(await bench.games.game(game.id))).content
    keeper = documents_by_path(content)["Cast/Bell Keeper"]
    before = len(await bench.visible(game.id, None))
    reply = await tools.handoff(
        deps, "speak", speakers=["Cast/Bell Keeper", "mara", "the harbormaster", "Quinn", "old lantern", "Mara"]
    )
    # Seated characters take SpeakActions; every other name is a voice, in the order the GM gave, each once. A
    # document path reads as the document's name, and an unseated character's name or alias shows its portrait.
    assert tools.handoff_plan.speakers == (
        VoiceAction(name="Bell Keeper", doc=keeper.id),
        SpeakAction(seat_id=seats["Mara"].id),
        VoiceAction(name="the harbormaster"),
        SpeakAction(seat_id=seats["Quinn"].id),
        VoiceAction(name="old lantern", doc=keeper.id),
    )
    assert reply == (
        "Bell Keeper, Mara, the harbormaster, Quinn, old lantern will take the floor in this order once your "
        "narration is published. You voice Bell Keeper, the harbormaster, old lantern in a separate turn. "
        "Do not write their dialogue or actions here, even outside the tags. If you already wrote the narration, "
        "reply only with Done. Otherwise finish this beat with the missing <narration> block."
    )
    # Nothing reaches the table before the narration.
    assert (await bench.games.game(game.id)).floor_queue == (GM,)
    assert len(await bench.visible(game.id, None)) == before


async def test_a_speak_handoff_refuses_empty_ambiguous_off_scene_and_self_names(bench):
    game = await _table_with_extras(bench)
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    for speakers, fault in (
        (["Mara", "  "], "Name each speaker: a seated character or a figure you voice."),
        (["sister"], "'sister' matches more than one seated character (Asha, Bera)"),
        (["Bell Keeper", "Oren"], "Oren is a seated character currently off scene"),
        (["GM"], "'GM' is you, the GM: the floor returns to you after the speakers anyway."),
        (["x" * 200], "Supply text between 1 and"),
    ):
        with pytest.raises(ValidationError, match=re.escape(fault)):
            await tools.handoff(deps, "speak", speakers=speakers)
        assert tools.handoff_plan is None
    assert (await bench.games.game(game.id)).floor_queue == (GM,)


async def test_a_handoff_to_an_off_scene_seat_says_to_bring_it_on_scene_first(bench):
    game = await _table_with_extras(bench)
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    with pytest.raises(ValidationError) as one:
        await tools.handoff(deps, "speak", speakers=["Mara", "Oren"])
    assert one.value.message == (
        "Oren is a seated character currently off scene, so the floor cannot go to them yet. If the fiction has "
        "them physically present, call update_scene(add_members=['Oren']) first and then call handoff again; "
        "otherwise hand the floor only to seats already on scene."
    )
    rolls = [_spec(name, "Hear the bell") for name in ("Asha", "Mara", "Oren", "Asha")]
    with pytest.raises(ValidationError) as several:
        await tools.handoff(deps, "roll", rolls=rolls)
    assert several.value.message.startswith("Asha, Oren are seated characters currently off scene")
    assert "call update_scene(add_members=['Asha', 'Oren']) first" in several.value.message
    assert tools.handoff_plan is None
    assert (await bench.games.game(game.id)).floor_queue == (GM,)
    # Following the advice works within the same beat.
    assert "entered: Oren" in await tools.update_scene(deps, add_members=["Oren"])
    assert (await tools.handoff(deps, "speak", speakers=["Oren"])).startswith("Oren will take the floor")


def _recording(script, seen: list[str]):
    """A scripted model that also keeps the last message of every request it answered."""

    def respond(messages, seed):
        seen.append(messages[-1].content)
        return script(messages, seed)

    return respond


async def test_a_refused_handoff_to_an_off_scene_npc_recovers_in_one_step_and_the_npc_speaks_for_itself(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, oren = seats["GM"], seats["Oren"]
    seen: list[str] = []
    script = _reply(
        _handoff("speak", speakers=["Oren"]),
        {"tool_name": "update_scene", "arguments": {"add_members": ["Oren"]}},
        _handoff("speak", speakers=["Oren"]),
        "A chair scrapes behind the counter.",
    )
    TestProviderControl.register_responder(Purpose.gm_turn, _recording(script, seen))
    assert await bench.step(game.id) == "gm"
    # The refusal named the category and the way out; each recovery step then succeeded at the first attempt.
    assert len(seen) == 4
    assert "Oren is a seated character currently off scene" in seen[1]
    assert "call update_scene(add_members=['Oren']) first and then call handoff again" in seen[1]
    assert "entered: Oren" in seen[2] and "Oren will take the floor" in seen[3]
    # A seated NPC named among the speakers is a seat on the floor, never a voice.
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(oren), GM)
    # The floor reaches the seated NPC, whose own agent session takes a real seat turn.
    assert await bench.step(game.id) == "seat"
    events = await bench.visible(game.id, None)
    assert not [e for e in events if e.detail.voice]
    (line,) = [e for e in events if e.kind == "speech"]
    assert line.author_seat_id == oren.id
    purposes = [call["purpose"] for call in TestProviderControl.history() if call["game_id"] == game.id]
    assert purposes.count(Purpose.seat_turn) == 1 and Purpose.gm_voice not in purposes
    async with bench.env.read() as repos:
        assert await repos.conversation_windows.get(oren.id) is not None
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=gm.id)


async def test_a_refused_scene_entry_recovers_in_one_step_by_naming_the_extra_among_the_speakers(bench):
    game = await _table_with_extras(bench, bench.me())
    seats = await bench.seats(game.id)
    seen: list[str] = []
    script = _reply(
        {"tool_name": "update_scene", "arguments": {"add_members": ["Old Lantern"]}},
        _handoff("speak", speakers=["Old Lantern", "Mara"]),
        "The stair creaks under the keeper's lamp.",
    )
    TestProviderControl.register_responder(Purpose.gm_turn, _recording(script, seen))
    assert await bench.step(game.id) == "gm"
    assert len(seen) == 3
    assert "Bell Keeper is an unseated extra, not a seated character" in seen[1]
    assert "name it in a speak handoff" in seen[1] and "act_as" not in seen[1]
    assert "Old Lantern, Mara will take the floor" in seen[2]
    # The extra never became a scene member; it waits on the floor as a voice, ahead of the player it addressed.
    assert {name for name, seat in (await bench.seats(game.id)).items() if seat.on_scene} == {"GM", "Mara", "Quinn"}
    game = await bench.games.game(game.id)
    content = (await bench.games.version(game)).content
    keeper = documents_by_path(content)["Cast/Bell Keeper"]
    assert game.floor_queue == (VoiceAction(name="Old Lantern", doc=keeper.id), *_speak(seats["Mara"]), GM)
    # The narration is published before the extra speaks, and the extra speaks through the GM, under its own name.
    assert await bench.step(game.id) == "voice"
    events = [e for e in await bench.visible(game.id, seats["Mara"].id) if e.kind in ("narration", "speech", "action")]
    assert [e.kind for e in events][-3:] == ["narration", "action", "speech"]
    line = events[-1]
    assert (line.detail.voice, line.detail.doc, line.author_seat_id) == ("Old Lantern", keeper.id, seats["GM"].id)
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(seats["Mara"]), GM)


async def test_an_off_scene_seated_npc_stays_hidden_from_the_players_until_it_enters(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara, quinn, oren = seats["GM"], seats["Mara"], seats["Quinn"], seats["Oren"]
    gm_requests: list[str] = []
    seat_requests: list[str] = []
    seat_turn = TestProviderControl.responder(Purpose.seat_turn)

    def as_quinn(messages, seed):
        seat_requests.append("\n".join(m.content for m in messages))
        return seat_turn(messages, seed)

    script = _reply(
        # The GM tries to give the hidden NPC the floor before bringing it in, then calls on a player instead.
        _handoff("speak", speakers=["Oren"]),
        _handoff("speak", speakers=["Quinn", "Mara"]),
        "Rain drums on the shutters.",
    )
    TestProviderControl.register_responder(Purpose.gm_turn, _recording(script, gm_requests))
    TestProviderControl.register_responder(Purpose.seat_turn, as_quinn)

    async def known_to(viewer) -> set[str]:
        async with bench.env.read():
            return {s.name for s in (await bench.games.view(game.id, viewer)).seats}

    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "seat"]
    # The GM's own input lists the seated NPC as off scene, and its refused handoff said so.
    assert [s["name"] for s in json.loads(gm_requests[0])["scene"]["off_scene"]] == ["Oren"]
    assert "Oren is a seated character currently off scene" in gm_requests[1]
    # Neither the player's table nor the AI player's whole request mentions the NPC, and nothing was published
    # about it: the refusal stayed between the tool and the GM.
    assert await known_to(mara) == {"GM", "Mara", "Quinn"}
    assert await known_to(None) == {"GM", "Mara", "Quinn", "Oren"}
    (request,) = seat_requests
    assert "Mara" in request and "Oren" not in request
    for viewer in (mara, quinn):
        assert not [e for e in await bench.visible(game.id, viewer.id) if "Oren" in e.text]
    assert await bench.visible(game.id, oren.id) == []
    # Once the GM brings the NPC on scene, the players see it; it never sees what happened before it entered.
    tools = await _tools(bench, game.id)
    assert "entered: Oren" in await tools.update_scene(_deps(game.id, gm.id), add_members=["Oren"])
    assert await known_to(mara) == {"GM", "Mara", "Quinn", "Oren"}
    assert not [e for e in await bench.visible(game.id, oren.id) if e.kind in ("narration", "speech")]


def test_the_prompts_and_tool_descriptions_keep_the_two_tiers_and_the_narration_boundary():
    for prompt in (NARRATOR_BASE, DIRECTOR_BASE):
        assert "npc_speak" not in prompt
    for prompt in (NARRATOR_BASE, DIRECTOR_BASE, VOICE_TASK):
        assert "act_as" not in prompt and "seats=[" not in prompt
    for rule in (
        "You voice extras yourself, through the same speak handoff that gives seated characters the floor",
        "a separate voice request asks you for that figure's line alone",
        "Extras have no seat: never put them in add_members, remove_members or a roll handoff.",
        "An extra's words belong in its own voiced line, not in your narration",
        'handoff(kind="speak", speakers=["the ferryman", "Mara"])',
        "Never write a seated character's dialogue, decisions, reactions or interactive actions in it",
        "Read-aloud text is material, not a script to recite",
        "end your narration just before it and hand that character the floor first",
        "Never repeat or quote in your narration a line or action that is already published",
        "first call update_scene with add_members, then hand off to them",
        "A promise to do something later leaves that step to the speaker",
        "Keep the resulting situation in place until someone changes it",
        "Update only the inventories of characters who actually took, received or gave up an item",
        "An offer or reservation leaves possession unchanged",
        'use handoff(kind="end") while they can still see the ending',
        "They can accept failure or leave a question unresolved",
        "Keep playing through a temporary pause, a pending decision or a request to continue",
        "Leave room for a wanted reply or an unfinished choice",
        "Never address seated NPCs and player characters together as one audience",
    ):
        assert rule in NARRATOR_BASE
    assert "name who should be brought on scene now, who should leave and who stays away" in DIRECTOR_BASE
    assert "off-scene seats stay hidden from the players" in DIRECTOR_BASE
    assert "never as something they have already said or done" in DIRECTOR_BASE
    assert "hand that character the floor first" in DIRECTOR_BASE
    assert "the front-stage GM voices itself when it names that figure in a speak handoff" in DIRECTOR_BASE
    # A floor the judge handed back is the GM's own call: advisory evidence, light pacing, nothing forced.
    for rule in (
        "a judge rated the latest turn as one you may need to answer (a very lightweight decision model, or a "
        "language model in its place)",
        "Treat it as advisory evidence, not an instruction: read the latest turn in the full current context",
        "keep the beat light, with a brief line of pacing or how the surroundings and the extras present react",
        "let the seated characters react in their own turns",
        "Never invent a roll, a conflict or a major turn of events just because the floor came back to you.",
    ):
        assert rule in NARRATOR_BASE
    # The voice tail asks for one figure's tagged line and nothing a beat does.
    for rule in (
        "This is a voice request, not a beat.",
        "<speech>...</speech>",
        "<action>...</action>",
        "never speak, decide or act for a seated character, and call no tool",
    ):
        assert rule in VOICE_TASK


# ---------------------------------------------------------------- the one handoff


async def test_a_beat_has_one_mutually_exclusive_handoff(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    check = _spec("Mara", "Listen at the door")
    # Speak, roll and end exclude each other, and each needs its own argument.
    for kind, arguments, fault in (
        ("speak", {"speakers": ["Mara"], "rolls": [check]}, "kind speak takes only speakers, not rolls"),
        ("roll", {"rolls": [check], "speakers": ["Quinn"]}, "kind roll takes only rolls, not speakers"),
        ("end", {"outcome": "The end.", "speakers": ["Mara"]}, "kind end takes only outcome, not speakers"),
        ("speak", {"outcome": "The end."}, "kind speak takes only speakers, not outcome"),
        ("speak", {}, "kind speak needs speakers"),
        ("speak", {"speakers": []}, "kind speak needs speakers"),
        ("roll", {"rolls": []}, "kind roll needs rolls"),
        ("end", {}, "kind end needs outcome"),
        ("end", {"outcome": "x" * 32001}, "Supply text"),
        ("speak", {"speakers": ["Oren"]}, "Oren is a seated character currently off scene"),
        ("roll", {"rolls": [check.model_copy(update={"formula": "a pile of dice"})]}, "formula"),
        (
            "roll",
            {"rolls": [check.model_copy(update={"seat": "Oren"})]},
            "Oren is a seated character currently off scene",
        ),
    ):
        with pytest.raises(ValidationError, match=fault):
            await tools.handoff(deps, kind, **arguments)
        assert tools.handoff_plan is None
    # Empty arguments of the other kinds are how models fill unused parameters, not a second choice.
    reply = await tools.handoff(deps, "speak", speakers=["Mara", "Quinn", "Mara"], rolls=[], outcome="")
    assert reply == "Mara, Quinn will take the floor in this order once your narration is published."
    assert tools.handoff_plan.speakers == _speak(mara, quinn)
    # Nothing changes at the table until the narration is published.
    assert (await bench.games.game(game.id)).floor_queue == (GM,)
    assert await tools.check_beat(narrated=True) is None
    # A second handoff is rejected instead of overwriting the first.
    for kind, arguments in (
        ("speak", {"speakers": ["Quinn"]}),
        ("roll", {"rolls": [check]}),
        ("end", {"outcome": "The end."}),
    ):
        with pytest.raises(ValidationError, match=r"already hands the floor over \(speak\)"):
            await tools.handoff(deps, kind, **arguments)
    assert tools.handoff_plan.speakers == _speak(mara, quinn)


async def test_a_seat_that_leaves_the_scene_drops_out_of_the_declared_handoff(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    await tools.handoff(deps, "speak", speakers=["Mara", "the ferryman", "Quinn"])
    assert "left: Quinn" in await tools.update_scene(deps, remove_members=["Quinn"])
    assert tools.handoff_plan.speakers == (*_speak(seats["Mara"]), VoiceAction(name="the ferryman"))
    # An unseated figure has no presence, so it keeps its line when the seats around it leave.
    assert "call handoff again" not in await tools.update_scene(deps, remove_members=["Mara"])
    assert tools.handoff_plan.speakers == (VoiceAction(name="the ferryman"),)
    tools.handoff_plan = None
    await tools.update_scene(deps, add_members=["Mara"])
    await tools.handoff(deps, "speak", speakers=["Mara"])
    emptied = await tools.update_scene(deps, remove_members=["Mara"])
    assert "call handoff again" in emptied and tools.handoff_plan is None
    # With nobody left on scene the beat needs no handoff, only its narration; once someone enters, it needs both.
    assert await tools.check_beat(narrated=True) is None
    assert "Your reply has no public narration yet" in await tools.check_beat(narrated=False)
    await tools.update_scene(deps, add_members=["Oren"])
    assert "Call handoff once" in await tools.check_beat(narrated=True)
    await tools.handoff(deps, "roll", rolls=[_spec("Oren", "Spot the tail")])
    assert [r.seat_id for r in tools.handoff_plan.rolls] == [seats["Oren"].id]


async def test_a_declared_handoff_is_checked_again_when_the_beat_is_published(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    for arguments in (
        {"kind": "roll", "rolls": [_spec("Quinn", "Leap the gap")]},
        {"kind": "speak", "speakers": ["Quinn"]},
    ):
        async with bench.env.write():
            await bench.table.set_scene(game.id, add_members=[seats["Quinn"].id])
        tools = await _tools(bench, game.id)
        await tools.handoff(_deps(game.id, seats["GM"].id), **arguments)
        # Another writer takes the seat off the scene while the GM is still composing its narration.
        async with bench.env.write():
            await bench.table.set_scene(game.id, remove_members=[seats["Quinn"].id])
        before = await bench.visible(game.id, None)
        with pytest.raises(ValidationError, match="on-scene|present in the scene"):
            async with tools.write():
                await bench.turns._publish(tools, [("narration", "The gap yawns.")])
        # The beat fails as a whole: neither its narration nor a floor action for the absent seat is recorded.
        assert await bench.visible(game.id, None) == before
        assert (await bench.games.game(game.id)).floor_queue == (GM,)


async def test_one_beat_gathers_two_human_rolls_before_the_gm_adjudicates_both(bench):
    game = await bench.open(bench.me("Mara"), bench.me("Quinn"))
    seats = await bench.seats(game.id)
    mara, quinn, gm = seats["Mara"], seats["Quinn"], seats["GM"]
    bench.dice.faces = [4, 17]
    save = {"formula": "1d20+1", "reason": "Dexterity save against the falling beam", "target": 12, "comparator": ">="}
    prompts = []
    replies = iter(
        [
            _handoff(
                "roll",
                rolls=[
                    save | {"seat": "Mara", "basis": "DEX 13 (+1)"},
                    save | {"seat": "Quinn", "basis": "DEX 12 (+1)"},
                ],
            ),
            "The beam cracks overhead.",
            _handoff("speak", speakers=["Mara"]),
            "The beam pins Mara while Quinn rolls clear.",
        ]
    )

    def respond(messages, seed):
        prompts.append(messages[-1].content)
        reply = next(replies)
        return narration(reply) if isinstance(reply, str) else json.dumps(reply)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    assert await bench.step(game.id) == "gm"
    queued = await bench.games.game(game.id)
    assert queued.floor_queue == (
        RollAction(seat_id=mara.id, formula="1d20+1", reason=save["reason"], target=12, basis="DEX 13 (+1)"),
        RollAction(seat_id=quinn.id, formula="1d20+1", reason=save["reason"], target=12, basis="DEX 12 (+1)"),
        GM,
    )
    # Each request is on the record after the narration, in order.
    tail = (await bench.visible(game.id, None))[-3:]
    assert [e.kind for e in tail] == ["narration", "system", "system"]
    assert [e.detail.mechanics["requested_roll"]["seat_id"] for e in tail[1:]] == [mara.id, quinn.id]
    async with bench.env.read():
        views = [await bench.games.view(game.id, seat) for seat in (mara, quinn)]
    # The dock shows one roll at a time: the head of the queue.
    assert [view.pending_roll.seat_id for view in views] == [mara.id, mara.id]
    assert await bench.games.next_step(game.id) == Step()
    with pytest.raises(ValidationError, match="Another action comes before this seat's roll"):
        async with bench.env.write():
            await bench.table.roll(game.id, quinn.id)
    async with bench.env.write():
        first = await bench.table.roll(game.id, mara.id)
    # Mara's roll moves the floor straight to Quinn; the GM is not woken in between.
    between = await bench.games.game(game.id)
    assert [(a.kind, getattr(a, "seat_id", None)) for a in between.floor_queue] == [("roll", quinn.id), ("gm", None)]
    assert await bench.games.next_step(game.id) == Step()
    async with bench.env.read():
        assert (await bench.games.view(game.id, quinn)).pending_roll.seat_id == quinn.id
    async with bench.env.write():
        second = await bench.table.roll(game.id, quinn.id)
    assert (first.detail.roll.success, second.detail.roll.success) == (False, True)
    assert (await bench.games.game(game.id)).floor_queue == (GM,)
    # With both results in, the GM resumes on its own and reads them together.
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=gm.id)
    assert await bench.step(game.id) == "gm"
    rolls = [e["roll"] for e in json.loads(prompts[2])["events"] if e["kind"] == "roll"]
    assert [(r["actor"], r["value"]) for r in rolls] == [("Mara", 5), ("Quinn", 18)]
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(mara), GM)


async def test_a_mixed_roll_handoff_resolves_the_ai_seat_and_waits_for_the_human(bench):
    game = await bench.open(bench.me("Mara"))
    seats = await bench.seats(game.id)
    mara, quinn, gm = seats["Mara"], seats["Quinn"], seats["GM"]
    prompts = []
    replies = iter(
        [
            _handoff(
                "roll",
                rolls=[_check("Quinn", "Hold the door"), _check("Mara", "Hold the door")],
            ),
            "The door shudders.",
            _handoff("speak", speakers=["Mara"]),
            "The door holds.",
        ]
    )

    def respond(messages, seed):
        prompts.append(messages[-1].content)
        reply = next(replies)
        return narration(reply) if isinstance(reply, str) else json.dumps(reply)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    assert await bench.step(game.id) == "gm"
    # The GM asked for both checks the same way; the worker rolls for the AI seat and stops at the human.
    assert await bench.step(game.id) == "roll"
    assert await bench.games.next_step(game.id) == Step()
    waiting = await bench.games.game(game.id)
    assert [(a.kind, getattr(a, "seat_id", None)) for a in waiting.floor_queue] == [("roll", mara.id), ("gm", None)]
    async with bench.env.write():
        await bench.table.roll(game.id, mara.id)
    assert await bench.step(game.id) == "gm"
    rolled = [e["roll"]["actor"] for e in json.loads(prompts[2])["events"] if e["kind"] == "roll"]
    assert rolled == ["Quinn", "Mara"]
    assert quinn.id != gm.id


async def test_a_queue_where_everyone_stays_silent_returns_the_floor_to_the_gm(bench):
    game = await bench.open(bench.me("Mara"), bench.me("Quinn"))
    seats = await bench.seats(game.id)
    mara, quinn, gm = seats["Mara"], seats["Quinn"], seats["GM"]
    assert await bench.step(game.id) == "gm"
    assert (await bench.games.game(game.id)).floor_queue == (*_speak(mara, quinn), GM)
    before = await bench.visible(game.id, None)
    async with bench.env.write():
        await bench.table.pass_turn(game.id, mara.id)
    assert await bench.games.next_step(game.id) == Step()
    async with bench.env.write():
        await bench.table.pass_turn(game.id, quinn.id)
    # Each silence is a scene event of its own, and the sentinel alone tells the GM to go on: no forced continue.
    silences = (await bench.visible(game.id, None))[len(before) :]
    assert [(e.kind, e.author_seat_id, e.detail.mechanics) for e in silences] == [
        ("system", mara.id, {"silence": True}),
        ("system", quinn.id, {"silence": True}),
    ]
    assert (await bench.games.game(game.id)).floor_queue == (GM,)
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=gm.id)
    beats: list[dict] = []
    script = _reply(_handoff("speak", speakers=["Mara"]), "The fog thickens over the quay.")

    def gm_turn(messages, seed):
        if messages[-1].content.startswith('{"beat"'):
            beats.append(json.loads(messages[-1].content))
        return script(messages, seed)

    TestProviderControl.register_responder(Purpose.gm_turn, gm_turn)
    assert await bench.step(game.id) == "gm"
    # The GM's next beat learns who held back instead of finding nothing new.
    assert [(e["kind"], e["author"], e["text"]) for e in beats[0]["events"]] == [
        ("system", "Mara", "Mara stays silent."),
        ("system", "Quinn", "Quinn stays silent."),
    ]


async def test_a_busy_beat_still_hands_off_within_the_ordinary_tool_budget(bench, monkeypatch):
    # The ordinary budget is generous: a beat that reads at length still reaches its handoff. The handoff is counted
    # like any other call, with no slot or exemption of its own.
    assert PlayConfig().max_tool_calls == 64
    game = await bench.open()
    seats = await bench.seats(game.id)
    traces = _Traces()
    monkeypatch.setattr(
        bench.turns, "agent_host", AgentHost(bench.turns.agent_host.gateway, windows=bench.windows, traces=traces)
    )
    reads = 40
    script = _reply(
        *[{"tool_name": "read_doc", "arguments": {"ref": "Mara"}}] * reads,
        _handoff("speak", speakers=["Mara"]),
        "The harbor bell rings twice.",
    )
    replies: list[str] = []

    def gm_turn(messages, seed):
        replies.append(messages[-1].content)
        return script(messages, seed)

    TestProviderControl.register_responder(Purpose.gm_turn, gm_turn)
    await bench.turns.run(game.id, seats["GM"].id)
    assert len(replies) == reads + 2 and not any(ENOUGH in reply for reply in replies)
    [trace] = traces.recorded
    assert [call.name for call in trace.tool_calls] == ["read_doc"] * reads + ["handoff"]
    assert not any(call.error for call in trace.tool_calls)
    async with bench.env.read():
        assert (await bench.games.game(game.id)).floor_queue == (*_speak(seats["Mara"]), GM)


# ---------------------------------------------------------------- background compaction


class _Templates:
    def __init__(self, harness: HarnessSettings) -> None:
        self.harness = harness

    async def get(self, role):
        return default_template(role).model_copy(update={"harness": self.harness})


def test_compaction_threshold_takes_whichever_gate_fires_first():
    assert HarnessSettings().compact_threshold(100_000) == 70_000
    assert HarnessSettings().compact_threshold(1_050_000) == 120_000
    assert HarnessSettings(compact_trigger_tokens=50_000).compact_threshold(100_000) == 50_000
    assert HarnessSettings(compact_trigger_tokens=90_000).compact_threshold(100_000) == 70_000
    assert HarnessSettings(compact_target_fraction=0.5, compact_trigger_tokens=None).compact_threshold(10_000) == 5_000


async def test_compaction_becomes_due_at_the_absolute_trigger(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    await _inflate(bench, gm.id)
    jobs = BackgroundJobs()
    await bench.take_turn(gm, jobs)
    assert not jobs.tasks
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact_trigger_tokens=1_000))
    await bench.take_turn(gm, jobs)
    assert len(jobs.tasks) == 1
    await jobs.finish()
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact=False, compact_trigger_tokens=1_000))
    await bench.take_turn(gm, jobs)
    assert len(jobs.tasks) == 1
    async with bench.env.write():
        await bench.table.set_pace(game.id, "paused")
    with pytest.raises(DomainError) as interrupted:
        await bench.take_turn(gm, jobs)
    assert interrupted.value.code == ErrorCode.E_INTERRUPTED and len(jobs.tasks) == 1


def _hold_summary(monkeypatch):
    summarized, release = asyncio.Event(), asyncio.Event()
    summarize = AsyncCompaction._summarize

    async def held(self, *args):
        summary = await summarize(self, *args)
        summarized.set()
        await release.wait()
        return summary

    monkeypatch.setattr(AsyncCompaction, "_summarize", held)
    return summarized, release


async def test_background_compaction_keeps_turns_committed_meanwhile(bench, monkeypatch):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    await _inflate(bench, gm.id)
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact_trigger_tokens=1_000))
    jobs = BackgroundJobs()
    summarized, release = _hold_summary(monkeypatch)
    jobs.release.set()
    await bench.take_turn(gm, jobs)
    await asyncio.wait_for(summarized.wait(), 10)
    snapshot = await bench.windows.load(gm.id)
    async with bench.env.write():
        await bench.table.narrate(game.id, "Meanwhile the tide turns.")
    await bench.turns.run(game.id, gm.id)
    during = await bench.windows.load(gm.id)
    cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
    release.set()
    await jobs.finish()
    after = await bench.windows.load(gm.id)
    kept = json.loads(during.messages_json)[len(json.loads(snapshot.messages_json)) :]
    assert kept and json.loads(after.messages_json)[-len(kept) :] == kept
    assert len(json.loads(after.messages_json)) < len(json.loads(during.messages_json))
    assert await bench.env.repos.seat_turn_cursors.get(gm.id) == cursor
    assert after.model_id == during.model_id
    restored = ModelMessagesTypeAdapter.validate_json(after.messages_json)
    assert any(isinstance(part, CompactionPart) for message in restored for part in message.parts)


async def test_a_summary_of_a_rewritten_history_is_discarded(bench, monkeypatch):
    traces = _Traces()
    monkeypatch.setattr(bench.turns.agent_host, "traces", traces)
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    await _inflate(bench, gm.id)
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact_trigger_tokens=1_000))
    jobs = BackgroundJobs()
    summarized, release = _hold_summary(monkeypatch)
    jobs.release.set()
    await bench.take_turn(gm, jobs)
    await asyncio.wait_for(summarized.wait(), 10)
    async with bench.env.write() as repos:
        window = await bench.windows.load(gm.id)
        await repos.conversation_windows.put(
            gm.id, window.model_copy(update={"model_id": "other:model", "messages_json": "[]"})
        )
    release.set()
    await jobs.finish()
    current = await bench.windows.load(gm.id)
    assert (current.model_id, current.messages_json) == ("other:model", "[]")
    [trace] = [t for t in traces.recorded if t.purpose == "compact"]
    assert trace.output == {"compaction": False}


async def test_non_shrinking_compaction_stays_message_count_based_and_records_discarded_trace(bench, monkeypatch):
    from fireside_agents.compaction import SessionSnapshot

    # shrinks remains strictly message-count based, even if the replacement is shorter in characters.
    long_request = json.dumps([{"kind": "request", "parts": [{"content": "x" * 500}]}])
    assert not SessionSnapshot.of("test:model", long_request).shrinks(
        json.dumps([{"kind": "request", "parts": [{"content": "y"}]}])
    )
    assert SessionSnapshot.of("test:model", json.dumps([{"a": 1}, {"a": 2}])).shrinks(json.dumps([{"a": 1}]))

    traces = _Traces()
    monkeypatch.setattr(
        bench.turns, "agent_host", AgentHost(bench.turns.agent_host.gateway, windows=bench.windows, traces=traces)
    )
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    jobs = BackgroundJobs()
    bench.turns.agent_host.templates = _Templates(
        HarnessSettings(compact_trigger_tokens=1_000, compact_keep_messages=100)
    )
    await bench.take_turn(gm, jobs)
    before = await bench.windows.load(gm.id)
    assert before is not None
    await jobs.finish()
    after = await bench.env.repos.conversation_windows.get(gm.id)
    assert after == before
    compact_traces = [t for t in traces.recorded if t.purpose == "compact"]
    assert len(compact_traces) == 1 and compact_traces[0].output == {"compaction": False}


class _Traces:
    def __init__(self) -> None:
        self.recorded: list[AgentTrace] = []

    async def record(self, trace: AgentTrace) -> None:
        self.recorded.append(trace)


async def test_background_compaction_is_metered_and_traced_as_compact_on_the_seats_turn_model(bench, monkeypatch):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    await bench.turns.run(game.id, gm.id)
    models = {
        "test:cheap": ModelConfig(provider="test", model="cheap"),
        "test:seat": ModelConfig(provider="test", model="seat", tools=True),
    }
    gateway = build_gateway(
        LlmConfig(
            models=models,
            slots=ModelDefaults(default="test:default", cheap="test:cheap"),
            purposes={Purpose.compact: "test:cheap"},
        ),
        repos=bench.env.repos,
        transaction=transaction_scope,
        clock=bench.env.clock,
        secrets=InMemorySecretsStore(),
    )
    assert gateway.resolve_model(Purpose.compact, CallContext()).id == "test:cheap"
    for purpose in (Purpose.gm_turn, Purpose.seat_turn):
        assert gateway.resolve_model(purpose, CallContext()).id == "test:default"
    traces = _Traces()
    monkeypatch.setattr(bench.turns, "agent_host", AgentHost(gateway, windows=bench.windows, traces=traces))

    async def ledger() -> dict:
        async with bench.env.read() as repos:
            return {u.id: u for u in await repos.usage.list(UsageQuery(game_id=game.id, seat_id=gm.id), limit=100)}

    async def compact(override: str | None) -> tuple[list, AgentTrace]:
        async with bench.env.write():
            await bench.table.set_model(game.id, gm.id, override)
        await _inflate(bench, gm.id)
        jobs = BackgroundJobs()
        bench.turns.agent_host.templates = _Templates(HarnessSettings(compact_trigger_tokens=1_000))
        await bench.take_turn(gm, jobs)
        calls, before = len(TestProviderControl.history()), await ledger()
        await jobs.finish()
        assert [c["purpose"] for c in TestProviderControl.history()[calls:]] == [Purpose.compact]
        recorded = [(u.purpose, u.model) for i, u in (await ledger()).items() if i not in before]
        return recorded, traces.recorded[-1]

    billed, trace = await compact(None)
    assert billed == [(Purpose.compact, "test:default")]
    assert (trace.purpose, trace.role, trace.requested_model, trace.model) == ("compact", "gm", None, "test:default")
    assert trace.output == {"compaction": True} and trace.tokens_in > 0
    # A seat's own model is kept for its compaction.
    billed, trace = await compact("test:seat")
    assert billed == [(Purpose.compact, "test:seat")]
    assert (trace.purpose, trace.requested_model, trace.model) == ("compact", "test:seat", "test:seat")


#: Every summary request opens with this line, whatever its focus.
SUMMARY_OPENING = SUMMARY_PROMPT.split("\n", 1)[0]


async def _summary(repos, seat_id) -> str:
    """The one summary in the seat's stored conversation."""
    session = await repos.conversation_windows.get(seat_id)
    restored = ModelMessagesTypeAdapter.validate_json(session.messages_json)
    [summary] = [p.content for m in restored for p in m.parts if isinstance(p, CompactionPart)]
    return summary


def _assert_role_focus(request: str, *, gm: bool) -> None:
    """The summary request carries the focus of its role and not the other one."""
    own, other = (
        (NARRATOR_COMPACTION_FOCUS, SEAT_COMPACTION_FOCUS) if gm else (SEAT_COMPACTION_FOCUS, NARRATOR_COMPACTION_FOCUS)
    )
    assert request.startswith(SUMMARY_OPENING) and own in request and other not in request


def test_the_gm_and_seat_compaction_focus_keep_what_each_role_needs():
    assert NARRATOR_COMPACTION_FOCUS != SEAT_COMPACTION_FOCUS
    for focus in (NARRATOR_COMPACTION_FOCUS, SEAT_COMPACTION_FOCUS):
        # Both write in the table's language and leave the records restored after the summary to that restoration.
        assert "Simplified Chinese" in focus and "verbatim" in focus and focus.count("\n## ") == 4
    # Only the GM's focus mentions the Director brief.
    assert "Director brief" in NARRATOR_COMPACTION_FOCUS and "Director" not in SEAT_COMPACTION_FOCUS
    assert "first person" in SEAT_COMPACTION_FOCUS


async def test_background_compaction_summarizes_the_gm_and_a_seat_with_their_own_focus(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    async with bench.env.write():
        await bench.table.call_on(game.id, [mara.id])
        await bench.table.reveal(game.id, seats=[mara.id], title="Cipher", text="The private bell number is 712.")
    # The GM's beat follows the Director's opening brief, which stays out of the summary.
    assert [await bench.step(game.id) for _ in range(2)] == ["seat", "gm"]
    requests: list[str] = []

    def summarize(messages, seed):
        requests.append(messages[-1].content)
        return "The bell rang twice."

    TestProviderControl.register_responder(Purpose.compact, summarize)
    try:
        for seat in (gm, mara):
            await _inflate(bench, seat.id)
            jobs = BackgroundJobs()
            bench.turns.agent_host.templates = _Templates(HarnessSettings(compact_trigger_tokens=1_000))
            await bench.take_turn(seat, jobs)
            await jobs.finish()
    finally:
        TestProviderControl.unregister_responder(Purpose.compact)
    gm_request, seat_request = requests
    _assert_role_focus(gm_request, gm=True)
    _assert_role_focus(seat_request, gm=False)
    # Each summary is followed by its own seat's current records, verbatim.
    async with bench.env.read() as repos:
        for seat in (gm, mara):
            records = await private_records(bench.table, seat.game_id, seat.id)
            assert set(json.loads(records)) == {"clues"} and "The private bell number is 712." in records
            assert await _summary(repos, seat.id) == f"The bell rang twice.\n\nCurrent private records\n{records}"


async def test_seated_open_rolls_require_a_handoff_even_by_alias(bench):
    game, seats, tools, deps = await _aliased_game(bench)
    for actor in ("Mara", "cap", "Captain Mara", seats["Mara"].id, "Quinn"):
        with pytest.raises(ValidationError, match="handoff"):
            await tools.roll_dice(deps, "1d6", actor)
    await tools.roll_dice(deps, "1d6", "Cap", secret=True)
    await tools.roll_dice(deps, "1d6", "Mara's shadow")
    assert len([e for e in await bench.visible(game.id, None) if e.kind == "roll"]) == 2


async def test_runtime_attributes_are_readable_until_cleared(bench):
    _, _, tools, deps = await _aliased_game(bench)
    reply = json.loads(
        await tools.calculate(
            deps,
            """
set_doc('Cap', 'coins', 12)
set_doc('Mara', 'coins', docs['Captain Mara']['coins'] - 2)
set_doc('Tavern', 'tax_paid', True)
set_doc('Tavern', 'tax_paid', None)
[docs['Cap']['coins'], 'tax_paid' in docs['Tavern']]
""",
            "Tax",
        )
    )
    assert reply["result"] == [10, False]
    assert len(reply["committed_edits"]) == 4


@pytest.mark.parametrize("updated", [False, True], ids=["already-read", "new-brief"])
async def test_first_beat_after_a_splice_restores_only_current_records(bench, updated):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    traces = _Traces()
    bench.turns.agent_host.traces = traces
    await bench.turns.run(game.id, gm.id)
    await _inflate(bench, gm.id)
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, "Old notebook.")
        await bench.table.write_director_brief(game.id, "Plan A.", through_seq=0)
    # The brief is inside the tail that the harness will keep. It has already been
    # delivered, so without a refresh the unchanged plan would never be sent again.
    bench.turns.agent_host.templates = _Templates(
        HarnessSettings(compact_trigger_tokens=1_000, compact_keep_messages=8)
    )
    TestProviderControl.register_responder(Purpose.compact, lambda messages, seed: "The bell rang.")
    jobs = BackgroundJobs()
    await bench.take_turn(gm, jobs)
    before = await bench.windows.load(gm.id)
    assert "Plan A." in before.messages_json
    cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
    await jobs.finish()
    assert await bench.env.repos.seat_turn_cursors.get(gm.id) == cursor
    after = await bench.windows.load(gm.id)
    assert await _summary(bench.env.repos, gm.id) == "The bell rang."
    assert "Plan A." not in after.messages_json and "Old notebook." not in after.messages_json
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, "New notebook.")
        if updated:
            await bench.table.write_director_brief(game.id, "Plan B.", through_seq=0)
    traces.recorded.clear()
    for _ in range(2):
        await bench.turns.run(game.id, gm.id)
    first, second = [trace for trace in traces.recorded if trace.purpose == Purpose.gm_turn]
    expected = "Plan B." if updated else "Plan A."
    for trace in (first, second):
        assert trace.messages_json.count(expected) == 1
        assert "Old notebook." not in trace.messages_json
        if updated:
            assert "Plan A." not in trace.messages_json
        prompts = [
            p.content
            for m in ModelMessagesTypeAdapter.validate_json(trace.messages_json)
            for p in m.parts
            if isinstance(p, UserPromptPart)
        ]
        prompt, _, ephemeral = prompts[-1]
        assert json.loads(ephemeral) == {"my_note": "New notebook."}
        assert json.loads(prompt).get("director_brief_update") == (expected if trace is first else None)
    saved = await bench.windows.load(gm.id)
    assert saved.messages_json.count(expected) == 1 and "New notebook." not in saved.messages_json
