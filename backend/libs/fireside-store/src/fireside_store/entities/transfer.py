"""导入导出作业的表：exports / imports / import_items / import_chunks（索引列 + data_json）。

``data_json`` 存整个领域对象（``ExportJob`` / ``ImportJob`` / ``ImportItem`` / ``Chunk``）；索引列（kind / status /
world_id / dedupe_key …）是它的冗余投影，只用于查询与 CHECK 约束——``to_domain()`` 以 ``data`` 为准，
``from_domain()`` 同时写两边。
"""

from datetime import datetime
from typing import Self

from fireside_export.domain.job import ExportJob, ExportKind, ExportStatus
from fireside_import.domain.job import (
    Chunk,
    ChunkStatus,
    ImportItem,
    ImportJob,
    ImportKind,
    ImportStatus,
    ItemKind,
    ItemStatus,
)
from fireside_kernel.ids import ExportId, ImportId, ImportItemId, WorldId
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class ExportEntity(Base):
    __tablename__ = "exports"
    __table_args__ = (
        CheckConstraint("kind IN ('module','script')", name="kind"),
        CheckConstraint("status IN ('queued','rendering','ready','failed')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_exports_status", "status", "created_at"),
    )

    id: Mapped[ExportId] = mapped_column(primary_key=True)
    kind: Mapped[ExportKind] = mapped_column(Text)
    status: Mapped[ExportStatus] = mapped_column(Text)
    data: Mapped[ExportJob] = mapped_column("data_json", JsonOf(ExportJob))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> ExportJob:
        return self.data

    @classmethod
    def from_domain(cls, job: ExportJob) -> Self:
        return cls(
            id=job.id,
            kind=job.kind,
            status=job.status,
            data=job,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )


class ImportEntity(Base):
    __tablename__ = "imports"
    __table_args__ = (
        CheckConstraint("kind IN ('module','rulebook','script')", name="kind"),
        CheckConstraint("status IN ('uploaded','parsing','proposed','accepting','done','failed')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_imports_status", "status", "created_at"),
        Index("idx_imports_world", "world_id"),
    )

    id: Mapped[ImportId] = mapped_column(primary_key=True)
    kind: Mapped[ImportKind] = mapped_column(Text)
    status: Mapped[ImportStatus] = mapped_column(Text)
    data: Mapped[ImportJob] = mapped_column("data_json", JsonOf(ImportJob))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    world_id: Mapped[WorldId | None] = mapped_column(default=None)

    def to_domain(self) -> ImportJob:
        return self.data

    @classmethod
    def from_domain(cls, job: ImportJob) -> Self:
        return cls(
            id=job.id,
            kind=job.kind,
            status=job.status,
            data=job,
            created_at=job.created_at,
            updated_at=job.updated_at,
            world_id=job.world_id,
        )


class ImportItemEntity(Base):
    __tablename__ = "import_items"
    __table_args__ = (
        CheckConstraint("kind IN ('entity','fact')", name="kind"),
        CheckConstraint("status IN ('proposed','accepted','rejected','conflicted')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_import_items_job", "job_id", "status"),
        Index("idx_import_items_dedupe", "job_id", "dedupe_key"),
    )

    id: Mapped[ImportItemId] = mapped_column(primary_key=True)
    job_id: Mapped[ImportId] = mapped_column(ForeignKey("imports.id", ondelete="CASCADE"))
    kind: Mapped[ItemKind] = mapped_column(Text)
    status: Mapped[ItemStatus] = mapped_column(Text)
    data: Mapped[ImportItem] = mapped_column("data_json", JsonOf(ImportItem))
    created_at: Mapped[datetime]
    dedupe_key: Mapped[str | None] = mapped_column(default=None)
    source_id: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> ImportItem:
        return self.data

    @classmethod
    def from_domain(cls, item: ImportItem) -> Self:
        return cls(
            id=item.id,
            job_id=item.job_id,
            kind=item.kind,
            status=item.status,
            data=item,
            created_at=item.created_at,
            dedupe_key=item.dedupe_key,
            source_id=item.source_id,
        )


class ImportChunkEntity(Base):
    __tablename__ = "import_chunks"
    __table_args__ = (
        CheckConstraint("status IN ('pending','done','failed')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_import_chunks_status", "job_id", "status", "idx"),
    )

    job_id: Mapped[ImportId] = mapped_column(ForeignKey("imports.id", ondelete="CASCADE"), primary_key=True)
    idx: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    status: Mapped[ChunkStatus] = mapped_column(Text)
    data: Mapped[Chunk] = mapped_column("data_json", JsonOf(Chunk))

    def to_domain(self) -> Chunk:
        return self.data

    @classmethod
    def from_domain(cls, chunk: Chunk) -> Self:
        return cls(job_id=chunk.job_id, idx=chunk.index, status=chunk.status, data=chunk)


__all__ = ["ExportEntity", "ImportChunkEntity", "ImportEntity", "ImportItemEntity"]
