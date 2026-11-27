"""Accumulate and query model usage."""

from __future__ import annotations

import builtins
import logging

from sqlalchemy import ColumnElement, and_, func, select, true

from fireside.store.entities.llm import LlmUsageEntity
from fireside.store.orm.repository import BaseEntityRepository
from fireside_models.ids import GameId, UsageId
from fireside_models.llm import PurposeAggregate, UsageAggregate, UsageQuery, UsageRecord

logger = logging.getLogger(__name__)


def _where(q: UsageQuery) -> ColumnElement[bool]:
    u = LlmUsageEntity
    conds: list[ColumnElement[bool]] = []
    for value, col in (
        (q.world_id, u.world_id),
        (q.game_id, u.game_id),
        (q.seat_id, u.seat_id),
        (q.job_id, u.job_id),
        (q.purpose, u.purpose),
        (q.outcome, u.outcome),
    ):
        if value is not None:
            conds.append(col == value)
    if q.since is not None:
        conds.append(u.ts >= q.since)
    if q.until is not None:
        conds.append(u.ts < q.until)
    return and_(true(), *conds)


class SqlUsageRepository(BaseEntityRepository[LlmUsageEntity]):
    async def add(self, rec: UsageRecord) -> None:
        await self._add_entity(LlmUsageEntity.from_domain(rec))
        logger.debug("usage %s inserted (purpose=%s outcome=%s)", rec.id, rec.purpose, rec.outcome)

    async def aggregate(self, query: UsageQuery) -> UsageAggregate:
        u = LlmUsageEntity
        where = _where(query)
        tot = (
            await self._execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(u.tokens_in), 0),
                    func.coalesce(func.sum(u.tokens_out), 0),
                    func.coalesce(func.sum(u.cost_usd_micros), 0),
                    func.coalesce(func.max(u.cost_unknown), 0),
                ).where(where)
            )
        ).one()
        by_purpose_rows = await self._execute(
            select(u.purpose, func.count(), func.sum(u.tokens_in), func.sum(u.tokens_out), func.sum(u.cost_usd_micros))
            .where(where)
            .group_by(u.purpose)
            .order_by(u.purpose)
        )
        return UsageAggregate(
            calls=tot[0],
            tokens_in=tot[1],
            tokens_out=tot[2],
            cost_usd_micros=tot[3],
            cost_unknown=tot[4],
            by_purpose=tuple(
                PurposeAggregate(purpose=p, calls=c, tokens_in=ti or 0, tokens_out=to or 0, cost_usd_micros=cost or 0)
                for p, c, ti, to, cost in by_purpose_rows
            ),
        )

    async def recent_by_purpose(self, purpose: str, game_id: GameId | None, limit: int) -> builtins.list[UsageRecord]:
        u = LlmUsageEntity
        stmt = select(u).where(u.purpose == purpose)
        if game_id is not None:
            stmt = stmt.where(u.game_id == game_id)
        rows = await self._execute(stmt.order_by(u.ts.desc(), u.id.desc()).limit(limit))
        return [r.to_domain() for r in rows.scalars()]

    async def list(self, query: UsageQuery, *, limit: int = 100) -> builtins.list[UsageRecord]:
        u = LlmUsageEntity
        rows = await self._execute(select(u).where(_where(query)).order_by(u.ts.desc(), u.id.desc()).limit(limit))
        return [r.to_domain() for r in rows.scalars()]

    async def get(self, usage_id: UsageId) -> UsageRecord | None:
        e = await self._get_entity(usage_id)
        return e.to_domain() if e else None


__all__ = ["SqlUsageRepository"]
