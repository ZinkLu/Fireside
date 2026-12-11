"""An AI seat's long-lived agent: one model agent across its turns and voiced lines, and its own compaction."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest
from pydantic_ai.messages import (
    CompactionPart,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from fireside.agents.defaults import default_template
from fireside.agents.instance import AgentInstance
from fireside.llm._pai import _TestModelFunction, get_current_metering
from fireside.llm.testing import TestProviderControl
from fireside.models.agents import HarnessSettings
from fireside.models.ids import GameId, SeatId
from fireside.models.llm import Purpose, UsageQuery
from fireside.models.agents import ConversationWindow
from fireside.agents.service.conversations import FiresideConversationStore
from fireside.play.service.director import DirectorService
from fireside.play.service.seat_agent import SeatAgent
from fireside.store.orm.session import close_current_session
from tests.support.public_output import narration

#: Where the long-lived agent reports each model agent it builds.
LOOP_LOGGER = "fireside.agents.loops.pydantic_ai"


class _Templates:
    """Role templates with these harness settings and, for the GM, these preferences."""

    def __init__(self, harness: HarnessSettings | None = None, *, preferences: str = "") -> None:
        self.harness = harness or HarnessSettings()
        self.preferences = preferences

    async def get(self, role):
        update: dict[str, object] = {"harness": self.harness}
        if role == "gm" and self.preferences:
            update["system_prompt"] = self.preferences
        return default_template(role).model_copy(update=update)


def _spawn(job):
    """Run a background job as a task that releases its database session when it ends, as the server's rooms do."""

    async def run() -> None:
        try:
            await job()
        finally:
            await close_current_session()

    return asyncio.get_running_loop().create_task(run())


def _builds(caplog, seat_id: SeatId) -> int:
    """How many model agents were built for the GM's beats and voiced lines; the Director runs apart."""
    built = tuple(f"agent gm.{seat_id} built for {purpose.value} " for purpose in (Purpose.gm_turn, Purpose.gm_voice))
    return sum(1 for r in caplog.records if r.name == LOOP_LOGGER and r.getMessage().startswith(built))


async def _step(bench, game_id: GameId, agents: dict[SeatId, SeatAgent]) -> str:
    """Run one step as a game room does, on the long-lived agents of the seats."""

    def agent(seat_id: SeatId) -> SeatAgent:
        return agents.setdefault(seat_id, SeatAgent(bench.turns, game_id, seat_id, spawn=_spawn))

    async with bench.env.read():
        step = await bench.games.next_step(game_id)
        if step.kind == "gm" and step.seat_id:
            director = await bench.env.load(DirectorService)
            if (trigger := await director.due(game_id)) is not None and trigger.reason == "open":
                await director.run(game_id, trigger)
        if step.kind in ("gm", "seat") and step.seat_id:
            await agent(step.seat_id).take_turn()
        elif step.kind == "voice":
            gm = next(s for s in (await bench.seats(game_id)).values() if s.role == "gm")
            await agent(gm.id).voice()
    return step.kind


def _handoff(*speakers: str) -> str:
    return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(speakers)}})


def _gm(*steps: str) -> None:
    """Script the front-stage GM: each beat request takes the next step, and any later request narrates."""
    queue = list(steps)
    TestProviderControl.register_responder(
        Purpose.gm_turn, lambda messages, seed: queue.pop(0) if queue else narration("The fog thickens.")
    )


async def test_the_gms_beats_and_voiced_lines_share_one_model_agent_until_its_instructions_change(bench, caplog):
    caplog.set_level(logging.DEBUG, logger=LOOP_LOGGER)
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    agents: dict[SeatId, SeatAgent] = {}
    _gm(
        _handoff("the ferryman", "Mara"),
        narration("The ferry bumps against the pier."),
        _handoff("Mara"),
        narration("The ferry casts off."),
        _handoff("Mara"),
    )
    assert await _step(bench, game.id, agents) == "gm"
    assert await _step(bench, game.id, agents) == "voice"
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, speech="We board.")
    assert await _step(bench, game.id, agents) == "gm"
    # The opening beat, the voiced line and the next beat ran on the GM's one agent, built once.
    assert list(agents) == [gm.id] and _builds(caplog, gm.id) == 1
    lines = [e for e in await bench.visible(game.id, mara.id) if e.detail.voice]
    assert [e.kind for e in lines] == ["action", "speech"]
    # The owner edits the GM role's preferences: the next beat's instructions differ, so the agent is rebuilt.
    bench.turns.agent_host.templates = _Templates(preferences="Keep every beat brisk.")
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, speech="Onward.")
    assert await _step(bench, game.id, agents) == "gm"
    assert _builds(caplog, gm.id) == 2
    for agent in agents.values():
        await agent.aclose()


#: Low enough that one GM beat crosses it: the estimate counts the GM's instructions the provider reported.
COMPACT_SOON = HarnessSettings(compact_trigger_tokens=1_000, compact_keep_messages=2)
LONG_BEAT = narration("The bell tolls over the drowned nave. " * 150)


def _saved(agent: SeatAgent) -> list[ConversationWindow]:
    """Record each conversation the agent's turns commit, as its compaction receives it."""
    saved: list[ConversationWindow] = []
    after_turn = agent.compaction.after_turn

    async def record(session: ConversationWindow, **kwargs) -> None:
        saved.append(session)
        await after_turn(session, **kwargs)

    agent.compaction.after_turn = record
    return saved


async def test_a_turn_that_leaves_the_conversation_past_the_threshold_compacts_it_in_the_background(bench):
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact=False))
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    agent = SeatAgent(bench.turns, game.id, gm.id, spawn=_spawn)
    saved = _saved(agent)
    async with bench.env.read():
        await agent.take_turn()
        # With compaction off for the role, the committed turn starts nothing.
        assert not agent.compaction.running
    bench.turns.agent_host.templates = _Templates(COMPACT_SOON)
    _gm(_handoff("Mara"), LONG_BEAT)
    async with bench.env.read():
        await agent.take_turn()
        # The turn has committed; its conversation is summarized behind it, with nobody asking.
        assert agent.compaction.running
    await agent.compaction.wait()
    during = saved[-1]
    async with bench.env.read() as repos:
        after = await repos.conversation_windows.get(gm.id)
        billed = [u.purpose for u in await repos.usage.list(UsageQuery(game_id=game.id, seat_id=gm.id), limit=100)]
    restored = ModelMessagesTypeAdapter.validate_json(after.messages_json)
    assert any(isinstance(part, CompactionPart) for message in restored for part in message.parts)
    assert len(json.loads(after.messages_json)) < len(json.loads(during.messages_json))
    # The summary keeps the model that produced the conversation.
    assert after.model_copy(update={"messages_json": during.messages_json}) == during
    assert billed.count(Purpose.compact) == 1
    await agent.aclose()


async def test_closing_a_seat_agent_cancels_its_compaction_and_writes_nothing_back(bench, monkeypatch):
    bench.turns.agent_host.templates = _Templates(COMPACT_SOON)
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    summarizing, summarized = asyncio.Event(), asyncio.Event()
    original = AgentInstance.compact

    async def held(self, **kwargs):
        summarizing.set()
        await asyncio.Event().wait()
        summarized.set()
        return await original(self, **kwargs)

    monkeypatch.setattr(AgentInstance, "compact", held)
    agent = SeatAgent(bench.turns, game.id, gm.id, spawn=_spawn)
    saved = _saved(agent)
    async with bench.env.read():
        await agent.take_turn()
    await summarizing.wait()
    # A seat change closes the agent at once, from the event bus; the cancelled job ends on its own.
    agent.close()
    await agent.compaction.wait()
    assert not agent.compaction.running and not summarized.is_set()
    async with bench.env.read() as repos:
        assert await repos.conversation_windows.get(gm.id) == saved[-1]
    # A closed agent starts no further compaction.
    await agent.compaction.after_turn(saved[-1])
    assert not agent.compaction.running
    await agent.aclose()


@pytest.mark.parametrize("seat_name", ["GM", "Mara"])
@pytest.mark.parametrize("splice_first", [True, False], ids=["splice-before-publish", "publish-before-splice"])
async def test_compaction_survives_an_overlapping_turn_and_reduces_its_next_input(
    bench, monkeypatch, seat_name, splice_first
):
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact=False))
    game = await bench.open()
    seat = (await bench.seats(game.id))[seat_name]
    purpose = Purpose.gm_turn if seat.role == "gm" else Purpose.seat_turn
    agent = SeatAgent(bench.turns, game.id, seat.id, spawn=_spawn)
    saved = _saved(agent)
    if seat.role != "gm":
        async with bench.env.write():
            await bench.table.call_on(game.id, [seat.id])
    async with bench.env.read():
        await agent.take_turn()
    async with bench.env.write() as repos:
        original = await repos.conversation_windows.get(seat.id)
        history = ModelMessagesTypeAdapter.validate_json(original.messages_json)
        for beat in range(12):
            history.extend(
                [
                    ModelRequest(parts=[UserPromptPart(f"Beat {beat}: " + "The tower has a bell. " * 600)]),
                    ModelResponse(parts=[TextPart(f"Decision {beat}.")]),
                ]
            )
        original = original.model_copy(update={"messages_json": ModelMessagesTypeAdapter.dump_json(history).decode()})
        await repos.conversation_windows.put(seat.id, original)
    bench.turns.agent_host.templates = _Templates(
        HarnessSettings(compact_trigger_tokens=20_000, compact_keep_messages=2)
    )
    TestProviderControl.register_responder(Purpose.compact, lambda messages, seed: "The bell rang twice.")
    _gm(_handoff("Mara"), narration("The ferry arrives."), _handoff("Mara"), narration("The ferry leaves."))
    summarized, release_summary = asyncio.Event(), asyncio.Event()
    generated, release_turn = asyncio.Event(), asyncio.Event()
    compact, run, answer = AgentInstance.compact, AgentInstance.run, _TestModelFunction.__call__
    results, summaries, inputs = [], [], []

    async def held_summary(self, **kwargs):
        result = await compact(self, **kwargs)
        summaries.append(result)
        summarized.set()
        await release_summary.wait()
        return result

    async def held_turn(self, **kwargs):
        result = await run(self, **kwargs)
        if self.purpose == purpose:
            results.append(result)
            generated.set()
            await release_turn.wait()
        return result

    def record_input(self, messages, info, *, apply_latency=True):
        result = answer(self, messages, info, apply_latency=apply_latency)
        if get_current_metering().purpose == purpose:
            inputs.append(result.usage.input_tokens)
        return result

    monkeypatch.setattr(AgentInstance, "compact", held_summary)
    monkeypatch.setattr(AgentInstance, "run", held_turn)
    monkeypatch.setattr(_TestModelFunction, "__call__", record_input)

    async def turn():
        if seat.role != "gm":
            async with bench.env.write():
                await bench.table.call_on(game.id, [seat.id])
        async with bench.env.read():
            await agent.take_turn()

    task = None
    try:
        async with asyncio.timeout(20):
            async with bench.env.read():
                await agent.compaction.after_turn(original)
            await summarized.wait()
            task = asyncio.create_task(turn())
            await generated.wait()
            if splice_first:
                # The turn has loaded the old history, but the summary commits before it can publish.
                release_summary.set()
                await agent.compaction.wait()
            release_turn.set()
            await task
            if not splice_first:
                release_summary.set()
                await agent.compaction.wait()
            async with bench.env.read() as repos:
                after = await repos.conversation_windows.get(seat.id)
            messages = ModelMessagesTypeAdapter.validate_json(after.messages_json)
            assert any(isinstance(part, CompactionPart) for message in messages for part in message.parts)
            added = json.loads(results[0].session_json)[len(history) :]
            assert added and json.loads(after.messages_json) == json.loads(summaries[0].messages_json) + added
            assert after.model_copy(update={"messages_json": saved[-1].messages_json}) == saved[-1]
            if splice_first:
                assert saved[-1] == after  # The turn returns the reconciled conversation it actually committed.
            assert not agent.compaction.running
            next_request = len(inputs)
            await turn()
            assert inputs[next_request] < inputs[0] / 2
            async with bench.env.read():
                assert not await agent.compaction.due(saved[-1])
            await agent.compaction.wait()
            async with bench.env.read() as repos:
                billed = await repos.usage.list(UsageQuery(game_id=game.id, seat_id=seat.id), limit=100)
            assert sum(u.purpose == Purpose.compact for u in billed) == 1
    finally:
        release_summary.set()
        release_turn.set()
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await agent.aclose()
        TestProviderControl.unregister_responder(Purpose.compact)


async def test_a_conversation_is_saved_only_in_the_write_that_publishes_its_turn(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    async with bench.env.read():
        await bench.turns.run(game.id, gm.id)
    store = await bench.env.load(FiresideConversationStore)
    async with bench.env.read():
        session = await store.load(gm.id)
        assert session is not None
        with pytest.raises(RuntimeError, match="saved in the write that publishes its turn"):
            await store.save(gm.id, session.model_copy(update={"messages_json": "[]"}), previous=session)
    async with bench.env.read() as repos:
        assert await repos.conversation_windows.get(gm.id) == session
