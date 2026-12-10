"""An AI seat's long-lived agent: one model agent across its turns and voiced lines, and its own compaction."""

from __future__ import annotations

import asyncio
import json
import logging

import pytest
from pydantic_ai.messages import CompactionPart, ModelMessagesTypeAdapter

from fireside.agents.defaults import default_template
from fireside.agents.instance import AgentInstance
from fireside.llm.testing import TestProviderControl
from fireside.models.agents import HarnessSettings
from fireside.models.ids import GameId, SeatId
from fireside.models.llm import Purpose, UsageQuery
from fireside.models.play import SeatAgentSession
from fireside.play.service.conversations import FiresideConversationStore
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


def _saved(agent: SeatAgent) -> list[SeatAgentSession]:
    """Record each conversation the agent's turns commit, as its compaction receives it."""
    saved: list[SeatAgentSession] = []
    after_turn = agent.compaction.after_turn

    async def record(session: SeatAgentSession) -> None:
        saved.append(session)
        await after_turn(session)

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
        after = await repos.seat_agent_sessions.get(gm.id)
        billed = [u.purpose for u in await repos.usage.list(UsageQuery(game_id=game.id, seat_id=gm.id), limit=100)]
    restored = ModelMessagesTypeAdapter.validate_json(after.messages_json)
    assert any(isinstance(part, CompactionPart) for message in restored for part in message.parts)
    assert len(json.loads(after.messages_json)) < len(json.loads(during.messages_json))
    # Only the messages changed: the watermarks and the model belong to the turns.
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
        assert await repos.seat_agent_sessions.get(gm.id) == saved[-1]
    # A closed agent starts no further compaction.
    await agent.compaction.after_turn(saved[-1])
    assert not agent.compaction.running
    await agent.aclose()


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
            await store.save(session.model_copy(update={"messages_json": "[]"}))
    async with bench.env.read() as repos:
        assert await repos.seat_agent_sessions.get(gm.id) == session
