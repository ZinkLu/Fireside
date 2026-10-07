"""本地作品与固定版本的异步 ORM 仓储。"""

import logging
from datetime import datetime

from fireside_export.domain.publication import Work, WorkVersion
from fireside_kernel.ids import WorkId, WorkVersionId
from sqlalchemy import select, update

from fireside_store.entities.publication import WorkEntity, WorkVersionEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


class SqlWorkRepository(BaseEntityRepository[WorkEntity]):
    async def add(self, work: Work) -> None:
        await self._add_entity(WorkEntity.from_domain(work))

    async def get(self, work_id: WorkId) -> Work | None:
        row = (await self._execute(select(WorkEntity).where(WorkEntity.id == work_id))).scalar_one_or_none()
        return row.to_domain() if row is not None else None

    async def touch(self, work_id: WorkId, when: datetime) -> None:
        await self._execute(update(WorkEntity).where(WorkEntity.id == work_id).values(updated_at=when))

    async def all(self) -> list[Work]:
        rows = await self._execute(select(WorkEntity).order_by(WorkEntity.updated_at.desc(), WorkEntity.id.desc()))
        return [row.to_domain() for row in rows.scalars()]


class SqlWorkVersionRepository(BaseEntityRepository[WorkVersionEntity]):
    async def add(self, version: WorkVersion) -> None:
        await self._add_entity(WorkVersionEntity.from_domain(version))

    async def get(self, version_id: WorkVersionId) -> WorkVersion | None:
        return (
            await self._execute(select(WorkVersionEntity.data).where(WorkVersionEntity.id == version_id))
        ).scalar_one_or_none()

    async def for_work(self, work_id: WorkId) -> list[WorkVersion]:
        rows = await self._execute(
            select(WorkVersionEntity.data)
            .where(WorkVersionEntity.work_id == work_id)
            .order_by(WorkVersionEntity.number.desc())
        )
        return list(rows.scalars())

    async def withdraw(self, version: WorkVersion) -> None:
        await self._execute(
            update(WorkVersionEntity)
            .where(WorkVersionEntity.id == version.id)
            .values(status=version.status, data=version)
        )
