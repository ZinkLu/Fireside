"Read, record and prune agent traces."

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import timedelta

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound
from fireside_kernel.repositories import TransactionScope

from fireside.store.repos.agents import SqlAgentTraceRepository
from fireside_models.agents import AgentTrace
from fireside_models.ids import AgentTraceId, GameId, SeatId

logger = logging.getLogger(__name__)


class AgentTraceService(BaseService):
    agent_traces: SqlAgentTraceRepository
    clock: Clock

    async def list_traces(
        self, *, game_id: GameId | None = None, seat_id: SeatId | None = None, limit: int = 50
    ) -> Sequence[AgentTrace]:
        return await self.agent_traces.list(game_id=game_id, seat_id=seat_id, limit=limit)

    async def get_trace(self, trace_id: AgentTraceId) -> AgentTrace:
        trace = await self.agent_traces.get(trace_id)
        if trace is None:
            raise NotFound("agent_trace", trace_id)
        return trace

    async def prune_traces(self, days: int) -> int:
        removed = await self.agent_traces.prune(self.clock.now() - timedelta(days=days))
        logger.info("agent traces pruned count=%d days=%d", removed, days)
        return removed


class RepoTraceSink(BaseService):
    "Record each trace in a short transaction after the model call."

    agent_traces: SqlAgentTraceRepository
    transaction: TransactionScope

    async def record(self, trace: AgentTrace) -> None:
        async with self.transaction():
            await self.agent_traces.add(trace)
        logger.debug("agent trace %s recorded (role=%s outcome=%s)", trace.id, trace.role, trace.outcome)


__all__ = ["AgentTraceService", "RepoTraceSink"]
