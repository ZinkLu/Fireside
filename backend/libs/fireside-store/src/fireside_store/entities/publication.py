"""作品索引、不可变版本快照引用。仅 work_id 有外键，来源世界/版本线不设外键。"""

from datetime import datetime
from typing import Literal

from fireside_export.domain.job import ExportKind
from fireside_export.domain.publication import Work, WorkVersion
from fireside_kernel.ids import WorkId, WorkVersionId
from sqlalchemy import CheckConstraint, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class WorkEntity(Base):
    __tablename__ = "works"
    __table_args__ = (CheckConstraint("kind IN ('module','script')", name="kind"),)
    id: Mapped[WorkId] = mapped_column(Text, primary_key=True)
    kind: Mapped[ExportKind] = mapped_column(Text)
    title: Mapped[str]
    description: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> Work:
        return Work(
            id=self.id,
            kind=self.kind,
            title=self.title,
            description=self.description,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, work: Work) -> "WorkEntity":
        return cls(
            id=work.id,
            kind=work.kind,
            title=work.title,
            description=work.description,
            created_at=work.created_at,
            updated_at=work.updated_at,
        )


class WorkVersionEntity(Base):
    __tablename__ = "work_versions"
    __table_args__ = (
        UniqueConstraint("work_id", "number"),
        UniqueConstraint("work_id", "fingerprint"),
        CheckConstraint("status IN ('published','withdrawn')", name="status"),
        CheckConstraint("number >= 1", name="number"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    id: Mapped[WorkVersionId] = mapped_column(Text, primary_key=True)
    work_id: Mapped[WorkId] = mapped_column(Text, ForeignKey("works.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[Literal["published", "withdrawn"]] = mapped_column(Text)
    fingerprint: Mapped[str]
    data: Mapped[WorkVersion] = mapped_column("data_json", JsonOf(WorkVersion))

    def to_domain(self) -> WorkVersion:
        return self.data

    @classmethod
    def from_domain(cls, version: WorkVersion) -> "WorkVersionEntity":
        return cls(
            id=version.id,
            work_id=version.work_id,
            number=version.number,
            status=version.status,
            fingerprint=version.fingerprint,
            data=version,
        )
