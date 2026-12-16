"""Unseated figures on the floor: the unified speak handoff, the discarded GM voice fork, the judge and the drafts."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

import pytest
from fireside_kernel.errors import ValidationError
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart
from pydantic_ai.models.function import AgentInfo

from fireside_llm._pai import _TestModelFunction, get_current_metering, prompt_cache_key
from fireside_llm.testing import TestProviderControl
from fireside_models.agents import AgentTemplate
from fireside_models.llm import CallContext, Purpose
from fireside_models.play import GmAction, RollAction, SpeakAction, Step, VoiceAction
from fireside_models.world import TreeNode
from fireside_authoring.service.modules import ModuleService
from fireside_play.offline import VOICE_REPLY
from fireside_play.prompts import DEFAULT_GM_PERSONA, DIRECTOR_BASE, NARRATOR_BASE, RULE_MODES, VOICE_TASK
from fireside_play.service.agent_tools import documents_by_path
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.worlds import WorldService
from tests.support.jev import jev
from tests.support.prompts import blocks
from tests.support.public_output import narration

GM = GmAction()
FERRYMAN = VoiceAction(name="the ferryman")


@dataclass(frozen=True)
class Request:
    """One model request as pydantic-ai handed it to the offline model."""

    purpose: Purpose
    ctx: CallContext
    messages: list[ModelMessage]
    info: AgentInfo

    @property
    def history(self) -> bytes:
        """Everything before the request's own new prompt, serialized as the session stores it."""
        return ModelMessagesTypeAdapter.dump_json(self.messages[:-1])

    @property
    def prompt(self) -> str:
        (part,) = [p for p in self.messages[-1].parts if isinstance(p, UserPromptPart)]
        assert isinstance(part.content, str)
        return part.content

    @property
    def tools(self) -> str:
        return json.dumps([asdict(tool) for tool in self.info.function_tools], ensure_ascii=False)


@pytest.fixture
def wire(monkeypatch) -> list[Request]:
    """Record every request the offline model answers, with its tools, settings and full message history."""
    seen: list[Request] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        seen.append(Request(get_current_metering().purpose, get_current_metering().ctx, list(messages), info))
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    return seen


def _handoff(*speakers: str) -> str:
    return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(speakers)}})


def _gm(*steps: str, seen: list[str] | None = None) -> None:
    """Script the front-stage GM: each beat request takes the next step, and any later request narrates."""
    queue = list(steps)

    def respond(messages, seed):
        if seen is not None:
            seen.append(messages[-1].content)
        return queue.pop(0) if queue else narration("The fog thickens over the water.")

    TestProviderControl.register_responder(Purpose.gm_turn, respond)


def _voices(reply: str = VOICE_REPLY) -> list[str]:
    """Script the voice fork and return the tails it is sent."""
    tails: list[str] = []

    def respond(messages, seed):
        tails.append(messages[-1].content)
        return reply

    TestProviderControl.register_responder(Purpose.gm_voice, respond)
    return tails


def _judge(decision: str) -> list[dict]:
    """Have the decision model rule this way on every judged turn; returns the contexts it reads."""
    prompts: list[dict] = []

    def respond(request):
        prompts.append(request.state)
        return jev(0.9 if decision == "gm_intervene" else 0.1)

    TestProviderControl.register_decision_responder(Purpose.channel_judge.value, respond)
    return prompts


async def _session(bench, seat_id):
    async with bench.env.read() as repos:
        return await repos.conversation_windows.get(seat_id)


async def _with_bell_keeper(bench, *plans):
    """A table whose module also files the unseated Bell Keeper, alias Old Lantern, under Cast."""
    modules = await bench.env.load(ModuleService)
    entities = await bench.env.load(EntityService)
    worlds = await bench.env.load(WorldService)
    world_id = bench.seeded.world_id
    async with bench.env.write():
        world = await worlds.get_world(world_id)
        folder = TreeNode(id="dir_cast", kind="folder", name="Cast")
        await worlds.update_world(world_id, file_tree=(folder, *world.file_tree))
        await entities.create_entity(
            world_id,
            name="Bell Keeper",
            doc_type="character",
            aliases=("Old Lantern",),
            summary="Keeps the harbor bell.",
            body_markdown="He rings the bell at every drowning.",
            attributes={"mood": "wary"},
            parent_id=folder.id,
        )
        version = await modules.save_version(bench.seeded.module_id)
        game = await bench.games.open(version.id, plans=plans)
    bench.opened.append(game.id)
    return game


# ---------------------------------------------------------------- the floor queue


async def test_a_mixed_handoff_is_queued_in_order_and_played_seat_by_seat_and_voice_by_voice(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, mara, quinn = seats["GM"], seats["Mara"], seats["Quinn"]
    _gm(
        _handoff("the ferryman", "Mara", "the harbormaster", "Quinn"),
        narration("The ferry comes in."),
        _handoff("Mara"),
    )
    tails = _voices()
    assert await bench.step(game.id) == "gm"
    # The queue persists the voices between the seats, in the order handed over, before the GM sentinel.
    harbormaster = VoiceAction(name="the harbormaster")
    expected = (FERRYMAN, SpeakAction(seat_id=mara.id), harbormaster, SpeakAction(seat_id=quinn.id), GM)
    assert (await bench.games.game(game.id)).floor_queue == expected
    assert await bench.games.next_step(game.id) == Step(kind="voice", seat_id=gm.id)
    # A voice runs without a judgment; a seat that speaks while a voice waits is judged first.
    steps = [await bench.step(game.id) for _ in range(7)]
    assert steps == ["voice", "seat", "judge", "voice", "seat", "gm", "seat"]
    assert [json.loads(tail)["voice"] for tail in tails] == ["the ferryman", "the harbormaster"]
    lines = [
        (e.author_seat_id, e.detail.voice, e.kind)
        for e in await bench.visible(game.id, None)
        if e.kind in ("speech", "action")
    ]
    assert lines[:6] == [
        (gm.id, "the ferryman", "action"),
        (gm.id, "the ferryman", "speech"),
        (mara.id, "", "action"),
        (mara.id, "", "speech"),
        (gm.id, "the harbormaster", "action"),
        (gm.id, "the harbormaster", "speech"),
    ]


async def test_a_voice_at_the_head_holds_the_floor_for_an_ai_gm_only(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    async with bench.env.write():
        await bench.table.queue_speakers(game.id, [FERRYMAN, SpeakAction(seat_id=mara.id)])
    async with bench.env.read():
        view = await bench.games.view(game.id, mara)
        desk = await bench.games.view(game.id, gm)
    # No seat holds the floor while the GM voices the figure, so the player is not shown as up next yet.
    assert (view.pending_speakers, view.pending_roll) == ((), None)
    assert desk.has_pending_work and await bench.games.next_step(game.id) == Step(kind="voice", seat_id=gm.id)
    with pytest.raises(ValidationError, match="Wait until the GM gives this seat the floor"):
        async with bench.env.write():
            await bench.table.post(game.id, mara.id, speech="Too early.")
    # A human GM cannot fork a session: a queued voice waits until the GM calls on someone, which replaces it.
    human = await bench.open(bench.me(), bench.human_gm())
    mara = (await bench.seats(human.id))["Mara"]
    async with bench.env.write():
        await bench.table.queue_speakers(human.id, [FERRYMAN, SpeakAction(seat_id=mara.id)])
    assert await bench.games.next_step(human.id) == Step()
    async with bench.env.write():
        await bench.table.call_on(human.id, [mara.id])
    assert (await bench.games.game(human.id)).floor_queue == (SpeakAction(seat_id=mara.id), GM)


async def test_voices_survive_scene_changes_rolls_go_ahead_of_them_and_names_are_checked(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    async with bench.env.write():
        await bench.table.queue_speakers(game.id, [SpeakAction(seat_id=quinn.id), FERRYMAN, FERRYMAN])
        await bench.table.set_scene(game.id, remove_members=[quinn.id])
    # The seat that left loses its turn; the unseated figure has no presence and keeps its line, once.
    assert (await bench.games.game(game.id)).floor_queue == (FERRYMAN, GM)
    async with bench.env.write():
        check = await bench.table.roll_action(
            await bench.games.game(game.id), mara.id, "Spot the ferry", formula="1d20"
        )
        await bench.table.request_rolls(game.id, [check])
    assert (await bench.games.game(game.id)).floor_queue == (check, FERRYMAN, GM)
    assert isinstance(check, RollAction)
    for speakers, fault in (
        ([VoiceAction(name="   ")], "Supply text between 1 and"),
        ([VoiceAction(name="x" * 500)], "Supply text between 1 and"),
        ([SpeakAction(seat_id=quinn.id)], "Call on seats present in the scene."),
        ([], "Call on seats present in the scene."),
    ):
        with pytest.raises(ValidationError, match=fault):
            async with bench.env.write():
                await bench.table.queue_speakers(game.id, speakers)
    # A voice name is stored trimmed.
    async with bench.env.write():
        await bench.table.queue_speakers(game.id, [VoiceAction(name="  the ferryman  ")])
    assert (await bench.games.game(game.id)).floor_queue == (check, FERRYMAN, GM)


async def test_post_voice_publishes_only_for_the_figure_at_the_head(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    async with bench.env.write():
        await bench.table.queue_speakers(game.id, [FERRYMAN, SpeakAction(seat_id=seats["Mara"].id)])
    for voice in (VoiceAction(name="the harbormaster"), VoiceAction(name="the ferryman", doc=seats["Mara"].entity_id)):
        with pytest.raises(ValidationError, match="The floor has moved on from this figure."):
            async with bench.env.write():
                await bench.table.post_voice(game.id, voice, [("speech", "Not mine.")])
    async with bench.env.write():
        lines = await bench.table.post_voice(game.id, FERRYMAN, [("speech", "All aboard.")], client_key="k")
        again = await bench.table.post_voice(game.id, FERRYMAN, [("speech", "All aboard.")], client_key="k")
    # A retried line finds the events it already published, and the floor moved on once.
    assert [e.id for e in again] == [e.id for e in lines]
    game = await bench.games.game(game.id)
    assert (game.floor_queue, game.channel.unjudged_seq) == ((SpeakAction(seat_id=seats["Mara"].id), GM), 0)


# ---------------------------------------------------------------- the discarded GM session fork


async def test_the_voice_fork_repeats_the_gm_prefix_byte_for_byte_and_leaves_the_gm_session_untouched(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(_handoff("the ferryman", "Mara"), narration("The ferry bumps against the pier."), _handoff("Mara"))
    assert await bench.step(game.id) == "gm"
    before = await _session(bench, gm.id)
    cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
    stored = ModelMessagesTypeAdapter.validate_json(before.messages_json)
    beat = [r for r in wire if r.purpose == Purpose.gm_turn][-1]
    assert await bench.step(game.id) == "voice"
    forked = len(wire)
    (fork,) = [r for r in wire if r.purpose == Purpose.gm_voice]
    # The same instructions, the same advertised tools and the same history, byte for byte, then a short tail.
    assert fork.info.instructions == beat.info.instructions
    names = [t.name for t in fork.info.function_tools]
    assert fork.tools == beat.tools and {"handoff", "update_scene", "give_clue"} <= set(names)
    assert "act_as" not in names
    assert fork.history == ModelMessagesTypeAdapter.dump_json(stored)
    assert isinstance(fork.messages[-1], ModelRequest) and json.loads(fork.prompt)["task"] == VOICE_TASK
    # Tools stay advertised but the provider is asked for text only, on the GM's own model and cache key.
    assert (fork.info.model_settings or {}).get("tool_choice") == "none"
    assert "tool_choice" not in (beat.info.model_settings or {})
    assert (fork.ctx.game_id, fork.ctx.seat_id) == (game.id, gm.id)
    assert prompt_cache_key(fork.ctx, fork.purpose) == prompt_cache_key(beat.ctx, Purpose.gm_turn)
    # The fork is discarded: the GM's conversation, its event horizon and its brief watermark are as they were.
    assert await _session(bench, gm.id) == before
    assert await bench.env.repos.seat_turn_cursors.get(gm.id) == cursor
    lines = [e for e in await bench.visible(game.id, mara.id) if e.detail.voice]
    assert [(e.kind, e.text, e.author_seat_id, e.detail.doc) for e in lines] == [
        ("action", "Looks up from the shadows.", gm.id, None),
        ("speech", "You are not the first to come this way.", gm.id, None),
    ]
    assert all(e.visibility.kind == "scene" and mara.id in e.visibility.seat_ids for e in lines)
    # The GM's next beat continues from its own history and reads the figure's lines as ordinary stage events.
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, speech="We board.")
    assert await bench.step(game.id) == "gm"
    resumed = next(r for r in wire[forked:] if r.purpose == Purpose.gm_turn)
    assert resumed.history == ModelMessagesTypeAdapter.dump_json(stored)
    seen = json.loads(resumed.prompt)["events"]
    assert [(e["author"], e["voice"], e["kind"]) for e in seen] == [
        ("GM", "the ferryman", "action"),
        ("GM", "the ferryman", "speech"),
        ("Mara", "", "speech"),
    ]
    # Nothing of the fork reached the GM's conversation: neither its task nor its reply, whose private note
    # outside the tags reaches no one at all.
    note = "The figure only knows the path."
    assert VOICE_REPLY.startswith(f"{note}\n<action>")
    for request in (resumed, *[r for r in wire if r.purpose == Purpose.gm_turn]):
        dumped = ModelMessagesTypeAdapter.dump_json(request.messages).decode()
        assert VOICE_TASK[:40] not in dumped and note not in dumped and "<speech>You are" not in dumped
    session = await _session(bench, gm.id)
    assert VOICE_TASK not in session.messages_json and note not in session.messages_json
    assert not any(note in e.text for e in await bench.visible(game.id, None))
    assert (await bench.env.repos.seat_turn_cursors.get(gm.id)).last_synced_seq >= lines[-1].seq


async def test_the_owners_gm_prompt_ends_the_beat_and_its_fork_and_never_reaches_the_director(bench, wire, monkeypatch):
    class Templates:
        """The owner's GM role template carries a prompt of their own; every other role keeps the default."""

        async def get(self, role):
            return AgentTemplate(role=role, system_prompt="  Keep every scene short.  ") if role == "gm" else None

    monkeypatch.setattr(bench.turns.agent_host, "templates", Templates())
    game = await bench.open(bench.me())
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: "## Now\nThe ferry waits.")
    _gm(_handoff("the ferryman", "Mara"), narration("The ferry bumps against the pier."), _handoff("Mara"))
    _voices()
    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "voice"]
    (prep,) = [r for r in wire if r.purpose == Purpose.gm_prep]
    beats = [r for r in wire if r.purpose == Purpose.gm_turn]
    (fork,) = [r for r in wire if r.purpose == Purpose.gm_voice]
    # Every request of the beat and the voice fork send one set of instructions and one catalogue, byte for byte.
    assert {r.info.instructions for r in (*beats, fork)} == {fork.info.instructions}
    assert {r.tools for r in (*beats, fork)} == {fork.tools}
    assert "list_docs" in [t.name for t in fork.info.function_tools]
    # The owner's prompt is the GM's last block, below everything it may not override.
    gm = blocks(fork.info.instructions)
    assert list(gm) == ["engine_kernel", "frozen_reference", "gm_persona", "user_preferences"]
    # This game binds no rules, so the front stage's kernel closes with the freeform rule mode.
    assert (gm["engine_kernel"], gm["user_preferences"]) == (
        f"{NARRATOR_BASE}\n\n{RULE_MODES['freeform']}",
        "Keep every scene short.",
    )
    assert fork.info.instructions.endswith("<user_preferences>\nKeep every scene short.\n</user_preferences>")
    # The Director runs on the GM role's model but shares only the kernel and the persona: no front-stage prompt.
    director = blocks(prep.info.instructions)
    assert list(director) == ["engine_kernel", "frozen_reference", "gm_persona"]
    assert (director["engine_kernel"], director["gm_persona"]) == (DIRECTOR_BASE, gm["gm_persona"])
    assert gm["gm_persona"] == DEFAULT_GM_PERSONA
    assert "Keep every scene short." not in prep.info.instructions


async def test_the_voice_tail_carries_the_latest_stage_the_pending_brief_and_the_character_card(bench):
    game = await _with_bell_keeper(bench, bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    content = (await bench.games.version(await bench.games.game(game.id))).content
    keeper = documents_by_path(content)["Cast/Bell Keeper"]
    _gm(_handoff("Mara", "Old Lantern", "a gull"))
    tails = _voices()
    judged = _judge("continue_queue")
    assert await bench.step(game.id) == "gm"
    briefed = (await bench.env.repos.seat_turn_cursors.get(gm.id)).brief_seq
    # Play moves on after the GM's beat: the Director writes a brief and the player speaks before the keeper.
    async with bench.env.write():
        await bench.table.write_director_brief(game.id, "## Now\nThe keeper is lying.", through_seq=0)
        await bench.table.set_state(game.id, "Bell Keeper", "mood", "shaken")
        await bench.table.post(game.id, mara.id, speech="Keeper, who rang the bell last night?")
    assert [await bench.step(game.id) for _ in range(3)] == ["judge", "voice", "voice"]
    assert judged[0]["next"] == "Old Lantern"
    keeper_tail, gull_tail = (json.loads(tail) for tail in tails)
    assert keeper_tail["voice"] == "Old Lantern" and keeper_tail["task"] == VOICE_TASK
    assert keeper_tail["director_brief_update"] == "## Now\nThe keeper is lying."
    assert [(e["author"], e["text"]) for e in keeper_tail["events"]][-1] == (
        "Mara",
        "Keeper, who rang the bell last night?",
    )
    assert keeper_tail["character"] == {
        "name": "Bell Keeper",
        "aliases": ["Old Lantern"],
        "summary": "Keeps the harbor bell.",
        "attributes": {"mood": "shaken"},
        "body": "He rings the bell at every drowning.",
    }
    assert {"on_scene", "off_scene"} <= set(keeper_tail["scene"])
    # The next voice sees the keeper's published line; an improvised figure has no card.
    assert [e.get("voice") for e in gull_tail["events"]][-2:] == ["Old Lantern", "Old Lantern"]
    assert "character" not in gull_tail
    lines = [e for e in await bench.visible(game.id, mara.id) if e.detail.voice == "Old Lantern"]
    assert {e.detail.doc for e in lines} == {keeper.id}
    # The brief reaches the GM's next beat too: the forks did not move its watermark.
    assert (await bench.env.repos.seat_turn_cursors.get(gm.id)).brief_seq == briefed
    seen: list[str] = []
    _gm(_handoff("Mara"), seen=seen)
    assert await bench.step(game.id) == "gm"
    prompt_part, *ephemeral = seen[0].split("\n\n", 1)
    assert json.loads(prompt_part)["director_brief_update"] == "## Now\nThe keeper is lying."
    assert ephemeral and json.loads(ephemeral[0]) == {"live_state": {"Cast/Bell Keeper": {"mood": "shaken"}}}


async def test_an_empty_voice_reply_passes_the_floor_and_a_human_gm_is_never_forked(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    _gm(_handoff("the ferryman", "Mara"))
    _voices("<speech> </speech>\n<action></action>")
    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "voice"]
    assert not [e for e in await bench.visible(game.id, None) if e.detail.voice]
    assert (await bench.games.game(game.id)).floor_queue == (SpeakAction(seat_id=seats["Mara"].id), GM)
    human = await bench.open(bench.me(), bench.human_gm())
    async with bench.env.write():
        await bench.table.queue_speakers(human.id, [FERRYMAN])
    with pytest.raises(ValidationError, match="The GM seat has a human controller."):
        await bench.turns.voice(human.id)
    with pytest.raises(ValidationError, match="No unseated figure holds the floor."):
        await bench.turns.voice(game.id)


async def test_voice_drafts_name_the_figure_and_show_only_the_first_beat(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _voices("<speech>Hold the rope.\n\nNo, the other one.</speech>\n<action>Points.</action>")
    voice = VoiceAction(name="the ferryman", doc=None)
    async with bench.env.write():
        await bench.table.queue_speakers(game.id, [voice, SpeakAction(seat_id=mara.id)])
    drafts: list[tuple] = []
    await bench.turns.voice(game.id, on_draft=lambda *draft: drafts.append(draft))
    assert drafts
    for seat_id, field, text, vis, drafted in drafts:
        assert (seat_id, field, vis.kind, drafted) == (gm.id, "speech", "scene", voice)
        assert "Hold the rope.".startswith(text) and "<" not in text
    assert drafts[-1][2] == "Hold the rope."
    lines = [e for e in await bench.visible(game.id, mara.id) if e.detail.voice]
    assert [(e.kind, e.text) for e in lines] == [
        ("speech", "Hold the rope.\n\nNo, the other one."),
        ("action", "Points."),
    ]


# ---------------------------------------------------------------- the channel judge


async def test_a_seated_turn_ahead_of_a_voice_is_judged_with_the_voice_in_view_and_the_voice_never_is(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(_handoff("Mara", "the innkeeper", "the ferryman"))
    _voices()
    prompts = _judge("continue_queue")
    assert await bench.step(game.id) == "gm"
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, speech="Innkeeper, who rented the upstairs room?")
    async with bench.env.read():
        assert (await bench.games.view(game.id, mara)).pending_speakers == ()
    assert await bench.step(game.id) == "judge"
    (prompt,) = prompts
    assert (prompt["speaker"], prompt["next"]) == ("Mara", "the innkeeper")
    assert prompt["queue"] == [{"kind": "voice", "name": "the innkeeper"}, {"kind": "voice", "name": "the ferryman"}]
    # The judge let the turn run on into the queued voice; the GM's own voices are never judged.
    assert await bench.step(game.id) == "voice"
    game_now = await bench.games.game(game.id)
    assert (game_now.channel.unjudged_seq, game_now.floor_head) == (0, VoiceAction(name="the ferryman"))
    assert await bench.games.next_step(game.id) == Step(kind="voice", seat_id=gm.id)
    assert await bench.step(game.id) == "voice"
    assert await bench.games.next_step(game.id) == Step(kind="gm", seat_id=gm.id)
    assert len(prompts) == 1


async def test_an_intervention_suspends_the_queued_voices_until_the_gm_answers(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(_handoff("Mara", "the innkeeper"))
    _judge("gm_intervene")
    assert await bench.step(game.id) == "gm"
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, action="I kick the door open.")
    assert await bench.step(game.id) == "judge"
    after = await bench.games.game(game.id)
    assert (after.floor_queue, after.channel.paused_queue) == ((GM,), (VoiceAction(name="the innkeeper"),))
    seen: list[str] = []
    _gm(_handoff("the innkeeper"), seen=seen)
    assert await bench.step(game.id) == "gm"
    beat = json.loads(seen[0])
    assert beat["paused_queue"] == ["the innkeeper"]
    assert beat["judge_reason"] == after.channel.judge_reason and "advisory evidence" in beat["judge_reason"]
    # The GM's answer resumes with the voice and closes the suspended queue.
    after = await bench.games.game(game.id)
    assert (after.floor_queue, after.channel.paused_queue) == ((VoiceAction(name="the innkeeper"), GM), ())
    assert await bench.games.next_step(game.id) == Step(kind="voice", seat_id=gm.id)
