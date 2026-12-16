"""Bind a room's AI seat to its long-lived loop agent."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial

from fireside_kernel.errors import DomainError, ErrorCode

from fireside_agents.loop import Conversation, LoopAgent, Spawn
from fireside_models.ids import GameId, SeatId
from fireside_play.prompts import NARRATOR_COMPACTION_FOCUS, SEAT_COMPACTION_FOCUS
from fireside_play.service.agent_tools import private_records
from fireside_play.service.turns import DraftSink, TurnService


class SeatAgent:
    """The room supplies the lifetime and task runner for the seat's agent."""

    def __init__(self, turns: TurnService, game_id: GameId, seat_id: SeatId, *, spawn: Spawn) -> None:
        self._turns = turns
        self.game_id = game_id
        self.seat_id = seat_id
        self._spawn = spawn
        self._agent: LoopAgent | None = None
        self._closed = False
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def busy(self) -> bool:
        return any(not task.done() for task in self._tasks)

    def _start(self, job: Callable[[], Awaitable[None]]) -> asyncio.Task[None]:
        task = self._spawn(job)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _loop_agent(self) -> LoopAgent:
        if self._closed:
            raise DomainError(ErrorCode.E_INTERRUPTED, "The seat agent has closed.")
        if self._agent is None:
            seat = await self._turns.game_service.seat(self.game_id, self.seat_id)
            focus = NARRATOR_COMPACTION_FOCUS if seat.role == "gm" else SEAT_COMPACTION_FOCUS
            agent = await self._turns.agent_host.agent(
                seat.role,
                Conversation(
                    key=self.seat_id,
                    spawn=self._start,
                    private_records=partial(private_records, self._turns.table_service, self.game_id, self.seat_id),
                    compaction_focus=lambda: focus,
                ),
            )
            if self._closed:
                # A controller change or room shutdown can arrive during construction.
                agent.close()
                raise DomainError(ErrorCode.E_INTERRUPTED, "The seat agent has closed.")
            self._agent = agent
        return self._agent

    async def take_turn(self, *, on_draft: DraftSink | None = None) -> None:
        await self._turns.run(self.game_id, self.seat_id, on_draft=on_draft, agent=await self._loop_agent())

    async def voice(self, *, on_draft: DraftSink | None = None) -> None:
        await self._turns.voice(self.game_id, on_draft=on_draft, agent=await self._loop_agent())

    def cancel(self) -> None:
        if self._agent is not None:
            self._agent.cancel()

    def close(self) -> None:
        self._closed = True
        if self._agent is not None:
            self._agent.close()
            self._agent = None

    async def aclose(self) -> None:
        self.close()
        if self._tasks:
            await asyncio.wait(self._tasks)


__all__ = ["SeatAgent"]
