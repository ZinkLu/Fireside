"""Store and query agent traces."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, and_, delete, select, true

from fireside.store.entities.agents import AgentTraceEntity
from fireside.store.orm.repository import BaseEntityRepository
from fireside_models.agents import AgentTrace
from fireside_models.ids import AgentTraceId, GameId, SeatId

logger = logging.getLogger(__name__)

TRACE_LIST_MAX = 500


class SqlAgentTraceRepository(BaseEntityRepository[AgentTraceEntity]):
    async def add(self, trace: AgentTrace) -> None:
        await self._add_entity(AgentTraceEntity.from_domain(trace))
        logger.debug("agent trace %s inserted (role=%s outcome=%s)", trace.id, trace.role, trace.outcome)

    async def get(self, trace_id: AgentTraceId) -> AgentTrace | None:
        e = await self._get_entity(trace_id)
        return e.to_domain() if e else None

    async def for_game(self, game_id: GameId) -> Sequence[AgentTrace]:
        stmt = (
            select(AgentTraceEntity)
            .where(AgentTraceEntity.game_id == game_id)
            .order_by(AgentTraceEntity.started_at, AgentTraceEntity.id)
        )
        return tuple(row.to_domain() for row in (await self._execute(stmt)).scalars())

    async def list(
        self, *, game_id: GameId | None = None, seat_id: SeatId | None = None, limit: int = 50
    ) -> Sequence[AgentTrace]:
        t = AgentTraceEntity
        conds: list[ColumnElement[bool]] = [
            col == value for col, value in ((t.game_id, game_id), (t.seat_id, seat_id)) if value
        ]
        stmt = (
            select(t)
            .where(and_(true(), *conds))
            .order_by(t.started_at.desc(), t.id.desc())
            .limit(max(1, min(limit, TRACE_LIST_MAX)))
        )
        return tuple(r.to_domain() for r in (await self._execute(stmt)).scalars())

    async def prune(self, before: datetime) -> int:
        result = await self._execute(delete(AgentTraceEntity).where(AgentTraceEntity.started_at < before))
        n = int(getattr(result, "rowcount", 0) or 0)
        logger.debug("agent traces pruned before=%s count=%d", before.isoformat(), n)
        return n


__all__ = ["SqlAgentTraceRepository"]
