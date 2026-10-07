"""llm 账本与嵌入缓存仓储（ORM）：llm_usage / embedding_cache（02-llm.md §3.1，18-mediagen.md §4.6）。"""

from __future__ import annotations

import logging
import struct
from collections.abc import Sequence

from fireside_kernel.ids import ChannelId, RunId, UsageId
from fireside_llm.types import ModalityAggregate, PurposeAggregate, UsageAggregate, UsageQuery, UsageRecord
from sqlalchemy import ColumnElement, and_, func, select, true
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.llm import EmbeddingCacheEntity, LlmUsageEntity
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)


def _where(q: UsageQuery) -> ColumnElement[bool]:
    u = LlmUsageEntity
    conds: list[ColumnElement[bool]] = []
    for value, col in (
        (q.world_id, u.world_id),
        (q.channel_id, u.channel_id),
        (q.branch_id, u.branch_id),
        (q.act_id, u.act_id),
        (q.run_id, u.run_id),
        (q.seat_id, u.seat_id),
        (q.job_id, u.job_id),
        (q.modality, u.modality),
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
        by_modality_rows = await self._execute(
            select(u.modality, func.count(), func.sum(u.units), func.sum(u.cost_usd_micros))
            .where(where)
            .group_by(u.modality)
            .order_by(u.modality)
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
            by_modality=tuple(
                ModalityAggregate(modality=m, calls=c, units=units or 0, cost_usd_micros=cost or 0)
                for m, c, units, cost in by_modality_rows
            ),
        )

    async def sum_by_run(self, run_id: RunId) -> UsageAggregate:
        return await self.aggregate(UsageQuery(run_id=run_id))

    async def recent_by_purpose(self, purpose: str, channel_id: ChannelId | None, limit: int) -> list[UsageRecord]:
        u = LlmUsageEntity
        stmt = select(u).where(u.purpose == purpose)
        if channel_id is not None:
            stmt = stmt.where(u.channel_id == channel_id)
        rows = await self._execute(stmt.order_by(u.ts.desc(), u.id.desc()).limit(limit))
        return [r.to_domain() for r in rows.scalars()]

    async def list(self, query: UsageQuery, *, limit: int = 100) -> list[UsageRecord]:
        u = LlmUsageEntity
        rows = await self._execute(select(u).where(_where(query)).order_by(u.ts.desc(), u.id.desc()).limit(limit))
        return [r.to_domain() for r in rows.scalars()]

    async def get(self, usage_id: UsageId) -> UsageRecord | None:
        e = await self._get_entity(usage_id)
        return e.to_domain() if e else None


def pack_vector(vec: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes, dim: int) -> list[float]:
    return list(struct.unpack(f"<{dim}f", blob))


class SqlEmbeddingCacheRepository(BaseEntityRepository[EmbeddingCacheEntity]):
    async def get_many(self, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], list[float]]:
        out: dict[tuple[str, str], list[float]] = {}
        e = EmbeddingCacheEntity
        for text_hash, model in keys:
            row = (
                await self._execute(select(e.dim, e.vector).where(e.text_hash == text_hash, e.model == model))
            ).first()
            if row is not None:
                out[(text_hash, model)] = unpack_vector(row[1], row[0])
        logger.debug("embedding cache lookup: %d/%d hit(s)", len(out), len(keys))
        return out

    async def put_many(self, items: Sequence[tuple[str, str, list[float]]]) -> None:
        if not items:
            return
        now = get_clock().now()
        rows = [
            self._columns(EmbeddingCacheEntity, text_hash=h, model=m, dim=len(v), vector=pack_vector(v), created_at=now)
            for h, m, v in items
        ]
        stmt = sqlite_insert(EmbeddingCacheEntity)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["text_hash", "model"],
                set_={"dim": stmt.excluded.dim, "vector": stmt.excluded.vector, "created_at": stmt.excluded.created_at},
            ),
            rows,
        )
        logger.debug("embedding cache stored %d vector(s)", len(items))


__all__ = ["SqlEmbeddingCacheRepository", "SqlUsageRepository", "pack_vector", "unpack_vector"]
