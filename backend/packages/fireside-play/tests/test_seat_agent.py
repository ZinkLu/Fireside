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

from fireside_agents.defaults import default_template
from fireside_agents.instance import AgentInstance
from fireside_agents.loops.async_compaction import AsyncCompaction
from tests.support.background_jobs import BackgroundJobs
from fireside_llm._pai import _TestModelFunction, get_current_metering
from fireside_llm.testing import TestProviderControl
from fireside_models.agents import HarnessSettings
from fireside_models.ids import GameId, SeatId
from fireside_models.llm import Purpose, UsageQuery
from fireside_agents.service.conversations import FiresideConversationStore
from fireside_play.service.director import DirectorService
from fireside_play.service.seat_agent import SeatAgent
from fireside_store.orm.session import close_current_session
from tests.support.public_output import narration

#: Where the long-lived agent reports each model agent it builds.
LOOP_LOGGER = "fireside_agents.loops.pydantic_ai"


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


async def test_a_turn_that_leaves_the_conversation_past_the_threshold_compacts_it_in_the_background(bench):
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact=False))
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    jobs = BackgroundJobs()
    agent = SeatAgent(bench.turns, game.id, gm.id, spawn=jobs.spawn)
    async with bench.env.read():
        await agent.take_turn()
        # With compaction off for the role, the committed turn starts nothing.
        assert not agent.busy
    bench.turns.agent_host.templates = _Templates(COMPACT_SOON)
    _gm(_handoff("Mara"), LONG_BEAT)
    async with bench.env.read():
        await agent.take_turn()
        # The turn has committed; its conversation is summarized behind it, with nobody asking.
        assert agent.busy
        during = await bench.windows.load(gm.id)
        cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
    await jobs.finish()
    async with bench.env.read() as repos:
        after = await repos.conversation_windows.get(gm.id)
        billed = [u.purpose for u in await repos.usage.list(UsageQuery(game_id=game.id, seat_id=gm.id), limit=100)]
    restored = ModelMessagesTypeAdapter.validate_json(after.messages_json)
    assert any(isinstance(part, CompactionPart) for message in restored for part in message.parts)
    assert len(json.loads(after.messages_json)) < len(json.loads(during.messages_json))
    # The summary keeps the model that produced the conversation.
    assert after.model_copy(update={"messages_json": during.messages_json}) == during
    assert await bench.env.repos.seat_turn_cursors.get(gm.id) == cursor
    assert billed.count(Purpose.compact) == 1
    await agent.aclose()


@pytest.mark.parametrize("operation", ["cancel", "close"])
async def test_interrupting_a_seat_agent_cancels_its_compaction_and_writes_nothing_back(bench, monkeypatch, operation):
    bench.turns.agent_host.templates = _Templates(COMPACT_SOON)
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    jobs, summarizing = BackgroundJobs(), asyncio.Event()

    async def held(*args):
        summarizing.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(AsyncCompaction, "_summarize", held)
    agent = SeatAgent(bench.turns, game.id, gm.id, spawn=jobs.spawn)
    async with asyncio.timeout(15):
        async with bench.env.read():
            await agent.take_turn()
            saved = await bench.windows.load(gm.id)
        jobs.release.set()
        await summarizing.wait()
        if operation == "close":
            agent.close()
        else:
            agent.cancel()
        await asyncio.wait(jobs.tasks)
        assert not agent.busy and jobs.tasks[0].cancelled()
        async with bench.env.read():
            assert await bench.windows.load(gm.id) == saved
        if operation == "cancel":
            async with bench.env.read():
                await agent.take_turn()
            assert len(jobs.tasks) == 2
        await agent.aclose()


async def test_closing_a_seat_before_its_first_turn_starts_no_work(bench):
    from fireside_kernel.errors import DomainError, ErrorCode

    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    jobs = BackgroundJobs()
    agent = SeatAgent(bench.turns, game.id, gm.id, spawn=jobs.spawn)
    agent.close()
    with pytest.raises(DomainError) as stopped:
        await agent.take_turn()
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    assert not jobs.tasks and await bench.windows.load(gm.id) is None


@pytest.mark.parametrize("seat_name", ["GM", "Mara"])
@pytest.mark.parametrize("splice_first", [True, False], ids=["splice-before-publish", "publish-before-splice"])
async def test_compaction_survives_an_overlapping_turn_and_reduces_its_next_input(
    bench, monkeypatch, seat_name, splice_first
):
    bench.turns.agent_host.templates = _Templates(HarnessSettings(compact=False))
    game = await bench.open()
    seat = (await bench.seats(game.id))[seat_name]
    purpose = Purpose.gm_turn if seat.role == "gm" else Purpose.seat_turn
    jobs = BackgroundJobs()
    agent = SeatAgent(bench.turns, game.id, seat.id, spawn=jobs.spawn)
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
    # This commit crosses the threshold and schedules the summary. Its snapshot is the next turn's input.
    if seat.role != "gm":
        async with bench.env.write():
            await bench.table.call_on(game.id, [seat.id])
    async with bench.env.read():
        await agent.take_turn()
        original = await bench.windows.load(seat.id)
    assert agent.busy
    summarized, release_summary = asyncio.Event(), asyncio.Event()
    generated, release_turn = asyncio.Event(), asyncio.Event()
    compact, run, answer = AsyncCompaction._summarize, AgentInstance.run, _TestModelFunction.__call__
    proposals, summaries, inputs = [], [], []
    save = bench.windows.save

    async def record_save(key, window, **kwargs):
        proposals.append(window)
        return await save(key, window, **kwargs)

    async def held_summary(self, *args):
        summary = await compact(self, *args)
        summaries.append(summary)
        summarized.set()
        await release_summary.wait()
        return summary

    async def held_turn(self, **kwargs):
        result = await run(self, **kwargs)
        if self.purpose == purpose:
            generated.set()
            await release_turn.wait()
        return result

    def record_input(self, messages, info, *, apply_latency=True):
        result = answer(self, messages, info, apply_latency=apply_latency)
        if get_current_metering().purpose == purpose:
            inputs.append(result.usage.input_tokens)
        return result

    monkeypatch.setattr(AsyncCompaction, "_summarize", held_summary)
    monkeypatch.setattr(bench.windows, "save", record_save)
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
            jobs.release.set()
            await summarized.wait()
            task = asyncio.create_task(turn())
            await generated.wait()
            if splice_first:
                # The turn has loaded the old history, but the summary commits before it can publish.
                release_summary.set()
                await jobs.finish()
            release_turn.set()
            await task
            cursor = await bench.env.repos.seat_turn_cursors.get(seat.id)
            if not splice_first:
                release_summary.set()
                await jobs.finish()
            async with bench.env.read() as repos:
                after = await repos.conversation_windows.get(seat.id)
            messages = ModelMessagesTypeAdapter.validate_json(after.messages_json)
            assert any(isinstance(part, CompactionPart) for message in messages for part in message.parts)
            added = json.loads(proposals[0].messages_json)[len(json.loads(original.messages_json)) :]
            assert added and json.loads(after.messages_json) == json.loads(summaries[0]) + added
            assert await bench.env.repos.seat_turn_cursors.get(seat.id) == cursor
            assert not agent.busy and len(jobs.tasks) == 1
            next_request = len(inputs)
            await turn()
            assert inputs[next_request] < inputs[0] / 2
            assert len(jobs.tasks) == 1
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


async def test_publication_rollback_discards_the_window_cursor_and_pending_background_work(bench, monkeypatch):
    bench.turns.agent_host.templates = _Templates(COMPACT_SOON)
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    jobs = BackgroundJobs()
    agent = SeatAgent(bench.turns, game.id, gm.id, spawn=jobs.spawn)
    save = bench.windows.save

    async def fail_after_save(*args, **kwargs):
        await save(*args, **kwargs)
        raise RuntimeError("Publish failed")

    monkeypatch.setattr(bench.windows, "save", fail_after_save)
    async with bench.env.read():
        with pytest.raises(RuntimeError, match="Publish failed"):
            await agent.take_turn()
        assert await bench.windows.load(gm.id) is None
        assert await bench.env.repos.seat_turn_cursors.get(gm.id) is None
        assert (await bench.games.game(game.id)).floor_queue == game.floor_queue
    assert not jobs.tasks
    assert not any(e.kind == "narration" for e in await bench.visible(game.id, None))
    await agent.aclose()


async def test_a_worker_with_only_an_opaque_thread_can_publish_and_fork(bench):
    from fireside_kernel.context import write_transaction
    from fireside_agents.loop import LoopResult
    from fireside_agents.tool_host import ToolHost

    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, "Listen for the bell.")

    class Worker:
        def __init__(self):
            self.thread = None
            self.forks = []

        async def run(self, request, capture):
            if request.ephemeral:
                self.forks.append(self.thread)
                assert not request.ephemeral_prompt and request.tool_choice == "none"
                line = "<speech>It rang twice.</speech>"
                request.on_response((line,))
                return LoopResult(output=line, requests=1, usage=None)
            assert "Listen for the bell." in request.ephemeral_prompt
            reply = await ToolHost.for_request(request).call(
                "handoff", {"kind": "speak", "speakers": ["the ferryman", "Mara"]}, call_id="hand-over"
            )
            assert not reply.is_error
            line = narration("The ferry arrives.")
            request.on_response((line,))

            async def commit():
                assert write_transaction.get()
                self.thread = "thread-1"

            return LoopResult(output=line, requests=1, usage=None, commit=commit)

        def cancel(self):
            pass

        def close(self):
            pass

    worker = Worker()
    async with bench.env.read():
        await bench.turns.run(game.id, gm.id, agent=worker)
        cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
        assert cursor is not None and cursor.last_synced_seq > 0
        await bench.turns.voice(game.id, agent=worker)
        assert await bench.env.repos.seat_turn_cursors.get(gm.id) == cursor
        assert await bench.windows.load(gm.id) is None
    assert worker.forks == ["thread-1"]
    assert [event.text for event in await bench.visible(game.id, None) if event.detail.voice] == ["It rang twice."]
