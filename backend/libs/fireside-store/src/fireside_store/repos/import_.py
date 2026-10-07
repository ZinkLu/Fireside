"""import 仓储（ORM）：imports / import_items / import_chunks（索引列 + data_json）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import cast

from fireside_import.domain.job import (
    Chunk,
    ChunkStatus,
    ImportItem,
    ImportJob,
    ImportStatus,
    ItemCounts,
    ItemKind,
    ItemStatus,
)
from fireside_kernel.ids import ImportId, ImportItemId, WorldId
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.transfer import ImportChunkEntity, ImportEntity, ImportItemEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


class SqlImportRepository(BaseEntityRepository[ImportEntity]):
    # ------------------------------------------------------------ jobs
    async def add_job(self, job: ImportJob) -> None:
        await self._add_entity(ImportEntity.from_domain(job))
        logger.debug("import job added id=%s kind=%s", job.id, job.kind)

    async def get_job(self, job_id: ImportId) -> ImportJob | None:
        rows = await self._execute(select(ImportEntity.data).where(ImportEntity.id == job_id))
        return rows.scalar_one_or_none()

    async def update_job(self, job: ImportJob) -> None:
        await self._execute(
            update(ImportEntity)
            .where(ImportEntity.id == job.id)
            .values(status=job.status, world_id=job.world_id, data=job, updated_at=job.updated_at)
        )
        logger.debug("import job updated id=%s status=%s", job.id, job.status)

    async def list_jobs(
        self, *, status: ImportStatus | None = None, world_id: WorldId | None = None
    ) -> list[ImportJob]:
        stmt = select(ImportEntity.data)
        if status:
            stmt = stmt.where(ImportEntity.status == status)
        if world_id:
            stmt = stmt.where(ImportEntity.world_id == world_id)
        rows = await self._execute(stmt.order_by(ImportEntity.created_at, ImportEntity.id))
        return list(rows.scalars())

    # ------------------------------------------------------------ items
    async def add_items(self, items: Sequence[ImportItem]) -> None:
        if not items:
            return
        # ORM 批量 INSERT（参数列表）按实体属性名取值（``data`` → 列 ``data_json``，经 JsonOf 序列化）。
        rows = [
            {
                "id": it.id,
                "job_id": it.job_id,
                "kind": it.kind,
                "status": it.status,
                "data": it,
                "created_at": it.created_at,
                "dedupe_key": it.dedupe_key,
                "source_id": it.source_id,
            }
            for it in items
        ]
        await self._execute(insert(ImportItemEntity), rows)
        logger.debug("import items added job=%s n=%d", items[0].job_id, len(items))

    async def get_item(self, item_id: ImportItemId) -> ImportItem | None:
        rows = await self._execute(select(ImportItemEntity.data).where(ImportItemEntity.id == item_id))
        return rows.scalar_one_or_none()

    async def update_item(self, item: ImportItem) -> None:
        await self._execute(
            update(ImportItemEntity).where(ImportItemEntity.id == item.id).values(status=item.status, data=item)
        )
        logger.debug("import item updated id=%s status=%s", item.id, item.status)

    async def list_items(
        self,
        job_id: ImportId,
        *,
        status: ItemStatus | None = None,
        kind: ItemKind | None = None,
        limit: int = 100,
        after_id: ImportItemId | None = None,
    ) -> list[ImportItem]:
        e = ImportItemEntity
        stmt = select(e.data).where(e.job_id == job_id)
        if status:
            stmt = stmt.where(e.status == status)
        if kind:
            stmt = stmt.where(e.kind == kind)
        if after_id:
            stmt = stmt.where(e.id > after_id)
        rows = await self._execute(stmt.order_by(e.id).limit(limit))
        return list(rows.scalars())

    async def items_by_dedupe(self, job_id: ImportId, key: str) -> list[ImportItem]:
        e = ImportItemEntity
        rows = await self._execute(select(e.data).where(e.job_id == job_id, e.dedupe_key == key).order_by(e.id))
        return list(rows.scalars())

    async def count_items(self, job_id: ImportId) -> ItemCounts:
        e = ImportItemEntity
        rows = await self._execute(select(e.status, func.count()).where(e.job_id == job_id).group_by(e.status))
        counts: dict[str, int] = {}
        for r in rows:
            status, n = cast("tuple[str, int]", tuple(r))
            counts[status] = n
        return ItemCounts(
            proposed=counts.get("proposed", 0),
            accepted=counts.get("accepted", 0),
            rejected=counts.get("rejected", 0),
            conflicted=counts.get("conflicted", 0),
        )

    # ------------------------------------------------------------ chunks
    async def upsert_chunks(self, chunks: Sequence[Chunk]) -> None:
        for c in chunks:
            values = self._columns(ImportChunkEntity, job_id=c.job_id, idx=c.index, status=c.status, data=c)
            stmt = sqlite_insert(ImportChunkEntity).values(values)
            stmt = stmt.on_conflict_do_update(
                index_elements=["job_id", "idx"],
                set_={"status": stmt.excluded.status, "data_json": stmt.excluded.data_json},
            )
            await self._execute(stmt)
        if chunks:
            logger.debug("import chunks upserted job=%s n=%d", chunks[0].job_id, len(chunks))

    async def next_pending_chunk(self, job_id: ImportId) -> Chunk | None:
        e = ImportChunkEntity
        rows = await self._execute(
            select(e.data).where(e.job_id == job_id, e.status == "pending").order_by(e.idx).limit(1)
        )
        return rows.scalar_one_or_none()

    async def mark_chunk(self, job_id: ImportId, index: int, status: ChunkStatus, error: str | None = None) -> None:
        e = ImportChunkEntity
        cur = (await self._execute(select(e.data).where(e.job_id == job_id, e.idx == index))).scalar_one_or_none()
        if cur is None:
            logger.warning("mark_chunk on missing chunk job=%s idx=%d", job_id, index)
            return
        new = replace(cur, status=status, error=error)
        await self._execute(update(e).where(e.job_id == job_id, e.idx == index).values(status=status, data=new))
        logger.debug("import chunk marked job=%s idx=%d status=%s", job_id, index, status)

    async def chunks(self, job_id: ImportId) -> list[Chunk]:
        e = ImportChunkEntity
        rows = await self._execute(select(e.data).where(e.job_id == job_id).order_by(e.idx))
        return list(rows.scalars())


__all__ = ["SqlImportRepository"]
