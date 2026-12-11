"""An AI seat's long-lived agent at a table, with the background compaction of its conversation.

The table keeps one SeatAgent for each AI seat that has played. It holds the seat's long-lived model agent, built on the
seat's first turn and reused by every turn after it; the GM's also voices the unseated figures the GM names, in forks
that save nothing. The conversation itself stays in the conversation store, which the turn writes in the write that
publishes it, so the agent holds no history between turns. Once a committed turn leaves the conversation past the
seat's threshold, the agent compacts it in the background by itself; the table only closes the agent, when the seat's
controller or model changes and when the table closes.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fireside.agents.compaction import SessionSnapshot
from fireside.agents.loop import LoopAgent
from fireside.models.agents import ConversationWindow
from fireside.models.ids import GameId, SeatId
from fireside.models.llm import CallContext, Purpose
from fireside.play.service.turns import DraftSink, TurnService, compaction_focus

logger = logging.getLogger(__name__)

#: Starts a background job and returns its task. A server bounds the jobs with its task runner.
type Spawn = Callable[[Callable[[], Awaitable[None]]], asyncio.Task[None]]


def spawn_task(job: Callable[[], Awaitable[None]]) -> asyncio.Task[None]:
    """Run a background job as a plain task of the running loop, for tables played outside a server."""

    async def run() -> None:
        await job()

    return asyncio.get_running_loop().create_task(run(), name="fireside-compaction")


class AsyncCompaction:
    """The background compaction of one AI seat's conversation.

    After each committed turn, the conversation the turn saved is measured against the seat's threshold, the lower of
    the role template's fraction of the model's context window and its absolute trigger. Past it, one background job
    summarizes the conversation as committed, metered and traced as `compact` on the model the seat's turns use, while
    play continues on the full history. Only one job runs at a time; turns committed while it runs stay verbatim after
    its summary. The job keeps its snapshot as a fingerprint and writes the summary back at once, in one short
    compare-and-swap transaction, or discards it when the conversation no longer begins with the snapshot. Nothing is
    held in memory past the write-back, so closing only cancels the job in flight.
    """

    def __init__(
        self,
        turns: TurnService,
        game_id: GameId,
        seat_id: SeatId,
        *,
        agent: Callable[[], Awaitable[LoopAgent]],
        spawn: Spawn = spawn_task,
    ) -> None:
        self._turns = turns
        self.game_id = game_id
        self.seat_id = seat_id
        self._agent = agent
        self._spawn = spawn
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self._revision = 0

    @property
    def revision(self) -> int:
        """The number of summaries this agent has successfully spliced into its conversation."""
        return self._revision

    @property
    def running(self) -> bool:
        """Whether a job is queued or summarizing."""
        return self._task is not None and not self._task.done()

    async def after_turn(self, saved: ConversationWindow, *, revision: int | None = None) -> None:
        """Start a job when the turn just committed left the conversation past the threshold.

        `revision` is the successful-splice count before the turn started. A job already in flight keeps the newly
        committed turn verbatim, so none is started beside it. A failure to measure or to start leaves play alone;
        a later turn tries again.
        """
        if self._closed or self.running:
            return
        # A turn that overlapped a splice reports usage for its old, longer input. Its save preserves the summary,
        # but measuring that usage would immediately compact it again. The next turn reads the summary and measures
        # the new window; defer the threshold check until then.
        if revision is not None and revision != self.revision:
            return
        try:
            if await self.due(saved):
                self._task = self._spawn(self._job)
        except Exception:  # noqa: BLE001 - compaction is housekeeping and never fails a turn
            logger.warning(
                "Could not start compaction for seat %s in game %s", self.seat_id, self.game_id, exc_info=True
            )

    async def due(self, session: ConversationWindow) -> bool:
        """Whether a committed conversation crossed the seat's threshold on the model it was written for.

        Only an AI seat of a table in play compacts: a paused or ended table stays quiet.
        """
        turns = self._turns
        game = await turns.game_service.game(self.game_id)
        if game.status != "active" or game.pace == "paused":
            return False
        seat = await turns.game_service.seat(self.game_id, self.seat_id)
        if not seat.is_ai:
            return False
        purpose = Purpose.gm_turn if seat.role == "gm" else Purpose.seat_turn
        instance = await turns.agent_host.instance(seat.role, purpose.value)
        ctx = CallContext(game_id=self.game_id, seat_id=self.seat_id, model_override=seat.model_id)
        model = turns.agent_host.context_model(instance.template, instance.purpose, ctx)
        if model.id != session.model_id:
            return False
        return instance.compaction_due(session.messages_json, context_window=model.context_window)

    async def run(self) -> bool:
        """Summarize the committed conversation once and write the summary back; True when it replaced the snapshot.

        The summary keeps what the seat's role focus names and the seat's private records follow it verbatim. It runs
        on the model the seat's turns use: the seat's own model, else its role template's, else the default slot that
        turns share.
        """
        turns = self._turns
        seat = await turns.game_service.seat(self.game_id, self.seat_id)
        stored = await turns.conversations.load(self.seat_id)
        if stored is None:
            return False
        snapshot = SessionSnapshot.of(stored.model_id, stored.messages_json)
        instance = await turns.agent_host.instance(seat.role, Purpose.compact.value)
        compacted = await instance.compact(
            session_json=stored.messages_json,
            ctx=CallContext(game_id=self.game_id, seat_id=self.seat_id, model_override=seat.model_id),
            private_records=lambda: turns.private_records(seat),
            compaction_focus=compaction_focus(seat),
            agent=await self._agent(),
        )
        # The write-back compares the snapshot's fingerprint, so the snapshot itself is not kept past the summary.
        del stored
        applied = False
        try:
            if snapshot.shrinks(compacted.messages_json):
                applied = await turns.conversations.splice(self.seat_id, snapshot, compacted.messages_json)
                if applied:
                    self._revision += 1
        finally:
            await instance.record_compaction(compacted, applied=applied)
        return applied

    async def _job(self) -> None:
        try:
            if await self.run():
                logger.info("Compacted the conversation of seat %s in game %s", self.seat_id, self.game_id)
        except Exception:  # noqa: BLE001 - a failed summary leaves the full conversation in place
            logger.warning(
                "Background compaction failed for seat %s in game %s", self.seat_id, self.game_id, exc_info=True
            )

    def cancel(self) -> None:
        """Stop the job in flight; a later committed turn past the threshold starts a new one."""
        if self._task is not None:
            self._task.cancel()

    async def wait(self) -> None:
        """Wait until the job in flight, if any, has ended."""
        if self._task is not None:
            await asyncio.wait({self._task})

    def close(self) -> None:
        """Cancel the job in flight and start no other; the cancelled job ends on its own."""
        self._closed = True
        self.cancel()

    async def aclose(self) -> None:
        """Close, then wait until the job in flight, if any, has ended."""
        self.close()
        await self.wait()
        self._task = None


class SeatAgent:
    """One AI seat's long-lived agent at a table: its turns, the GM's voiced lines and its background compaction."""

    def __init__(self, turns: TurnService, game_id: GameId, seat_id: SeatId, *, spawn: Spawn = spawn_task) -> None:
        self._turns = turns
        self.game_id = game_id
        self.seat_id = seat_id
        self._agent: LoopAgent | None = None
        self.compaction = AsyncCompaction(turns, game_id, seat_id, agent=self._loop_agent, spawn=spawn)

    @property
    def busy(self) -> bool:
        """Whether the seat's background compaction is queued or running."""
        return self.compaction.running

    async def _loop_agent(self) -> LoopAgent:
        """The seat's long-lived model agent, built on first use on the loop its role template selects."""
        if self._agent is None:
            seat = await self._turns.game_service.seat(self.game_id, self.seat_id)
            self._agent = await self._turns.agent_host.agent(seat.role)
        return self._agent

    async def take_turn(self, *, on_draft: DraftSink | None = None) -> None:
        """Play the seat's turn on its long-lived agent, then compact its conversation if the turn grew it too far."""
        revision = self.compaction.revision
        saved = await self._turns.run(self.game_id, self.seat_id, on_draft=on_draft, agent=await self._loop_agent())
        await self.compaction.after_turn(saved, revision=revision)

    async def voice(self, *, on_draft: DraftSink | None = None) -> None:
        """Voice the unseated figure at the head of the floor in a fork of the GM's conversation that saves nothing."""
        await self._turns.voice(self.game_id, on_draft=on_draft, agent=await self._loop_agent())

    def cancel(self) -> None:
        """Stop the background compaction in flight, as pausing the table does; the agent stays."""
        self.compaction.cancel()

    def close(self) -> None:
        """Release the seat now: close its background compaction and drop its model agent.

        The cancelled job ends on its own; `aclose` also waits for that. A closed agent starts no further compaction.
        """
        self.compaction.close()
        if self._agent is not None:
            self._agent.close()
            self._agent = None

    async def aclose(self) -> None:
        """Release the seat and wait until its background compaction has ended."""
        self.close()
        await self.compaction.aclose()


__all__ = ["AsyncCompaction", "SeatAgent", "Spawn", "spawn_task"]
