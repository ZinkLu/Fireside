"""export 仓储（ORM）：exports 表（索引列 + data_json）。"""

from __future__ import annotations

import logging

from fireside_export.domain.job import ExportJob, ExportStatus
from fireside_kernel.ids import ExportId
from sqlalchemy import delete, select, update

from fireside_store.entities.transfer import ExportEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


class SqlExportJobRepository(BaseEntityRepository[ExportEntity]):
    async def add(self, job: ExportJob) -> None:
        await self._add_entity(ExportEntity.from_domain(job))
        logger.debug("export job added id=%s status=%s", job.id, job.status)

    async def get(self, job_id: ExportId) -> ExportJob | None:
        row = (await self._execute(select(ExportEntity.data).where(ExportEntity.id == job_id))).scalar_one_or_none()
        return row

    async def update(self, job: ExportJob) -> None:
        await self._execute(
            update(ExportEntity)
            .where(ExportEntity.id == job.id)
            .values(status=job.status, data=job, updated_at=job.updated_at)
        )
        logger.debug("export job updated id=%s status=%s", job.id, job.status)

    async def list(self, *, status: ExportStatus | None = None, limit: int = 100) -> list[ExportJob]:
        stmt = select(ExportEntity.data)
        if status:
            stmt = stmt.where(ExportEntity.status == status)
        rows = await self._execute(stmt.order_by(ExportEntity.created_at.desc(), ExportEntity.id.desc()).limit(limit))
        return list(rows.scalars())

    async def delete(self, job_id: ExportId) -> None:
        await self._execute(delete(ExportEntity).where(ExportEntity.id == job_id))
        logger.info("export job deleted id=%s", job_id)


__all__ = ["SqlExportJobRepository"]
