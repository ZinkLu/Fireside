from datetime import datetime

from fireside_kernel.ids import RuleSnapshotId, WorldId
from fireside_world.domain.doc_schemas import DocumentTypeSchema
from fireside_world.domain.rules import Rule, RuleSnapshot
from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class RuleSnapshotEntity(Base):
    __tablename__ = "rule_snapshots"
    id: Mapped[RuleSnapshotId] = mapped_column(Text, primary_key=True)
    system: Mapped[str]
    fingerprint: Mapped[str] = mapped_column(unique=True)
    title: Mapped[str]
    content: Mapped[RuleSnapshot] = mapped_column("content_json", JsonOf(RuleSnapshot))
    created_at: Mapped[datetime]


class RuleEntity(Base):
    __tablename__ = "rules"
    system: Mapped[str] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id"), unique=True)
    title: Mapped[str]
    doc_types: Mapped[tuple[DocumentTypeSchema, ...]] = mapped_column(
        "doc_types_json", JsonOf(tuple[DocumentTypeSchema, ...])
    )
    active_snapshot_id: Mapped[RuleSnapshotId | None] = mapped_column(Text, ForeignKey("rule_snapshots.id"))

    def to_domain(self) -> Rule:
        return Rule(
            system=self.system,
            world_id=self.world_id,
            title=self.title,
            doc_types=self.doc_types,
            active_snapshot_id=self.active_snapshot_id,
        )
