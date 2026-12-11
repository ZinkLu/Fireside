"""Module workspaces and immutable versions."""

from datetime import datetime
from typing import Self

from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_models.ids import EntityId, MediaAssetId, ModuleId, ModuleVersionId, WorldId
from fireside_models.module import Module, ModuleContent, ModuleVersion, ModuleVersionSummary
from fireside_models.world import WorldSource
from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class ModuleEntity(Base):
    __tablename__ = "modules"
    __table_args__ = (
        CheckConstraint("revision >= 1", name="revision"),
        CheckConstraint("length(trim(title)) > 0", name="title"),
    )

    id: Mapped[ModuleId] = mapped_column(Text, primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(Text, ForeignKey("worlds.id"), unique=True)
    title: Mapped[str]
    seed: Mapped[str]
    revision: Mapped[int]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    front_page_id: Mapped[EntityId] = mapped_column(Text, ForeignKey("documents.id"))
    source_world_id: Mapped[WorldId | None] = mapped_column(Text, default=None)
    sources: Mapped[tuple[WorldSource, ...]] = mapped_column(
        "sources_json", JsonOf(tuple[WorldSource, ...]), default=(), server_default=text("'[]'")
    )
    rules: Mapped[str] = mapped_column(default="", server_default=text("''"))

    def to_domain(self, cover_ref: str | None) -> Module:
        return Module(
            id=self.id,
            world_id=self.world_id,
            title=self.title,
            seed=self.seed,
            rules=self.rules,
            source_world_id=self.source_world_id,
            sources=self.sources,
            front_page_id=self.front_page_id,
            cover_ref=MediaAssetId(cover_ref) if cover_ref else None,
            revision=self.revision,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: Module) -> Self:
        return cls(
            id=value.id,
            world_id=value.world_id,
            title=value.title,
            seed=value.seed,
            rules=value.rules,
            revision=value.revision,
            created_at=value.created_at,
            updated_at=value.updated_at,
            source_world_id=value.source_world_id,
            sources=value.sources,
            front_page_id=value.front_page_id,
        )


class ModuleVersionEntity(Base):
    """A frozen module revision."""

    __tablename__ = "module_versions"
    __table_args__ = (
        CheckConstraint("number >= 1", name="number"),
        CheckConstraint("json_valid(content_json)", name="content_json"),
        UniqueConstraint("module_id", "number", name="uq_module_versions_number"),
        Index("idx_version_cover", "cover_ref"),
    )

    id: Mapped[ModuleVersionId] = mapped_column(Text, primary_key=True)
    module_id: Mapped[ModuleId] = mapped_column(Text, ForeignKey("modules.id", ondelete="CASCADE"))
    number: Mapped[int]
    label: Mapped[str]
    fingerprint: Mapped[str]
    content: Mapped[ModuleContent] = mapped_column("content_json", JsonOf(ModuleContent))
    cover_ref: Mapped[MediaAssetId | None] = mapped_column(
        Text, Computed("json_extract(content_json, '$.cover_ref')", persisted=False), init=False, deferred=True
    )
    created_at: Mapped[datetime]

    def to_summary(self) -> ModuleVersionSummary:
        """Version summary without loading the content projection."""
        return ModuleVersionSummary(
            id=self.id,
            module_id=self.module_id,
            number=self.number,
            label=self.label,
            fingerprint=self.fingerprint,
            created_at=self.created_at,
        )

    def to_domain(self) -> ModuleVersion:
        return ModuleVersion(
            id=self.id,
            module_id=self.module_id,
            number=self.number,
            label=self.label,
            fingerprint=self.fingerprint,
            content=self.content,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, value: ModuleVersion) -> Self:
        return cls(
            id=value.id,
            module_id=value.module_id,
            number=value.number,
            label=value.label,
            fingerprint=value.fingerprint,
            content=value.content,
            created_at=value.created_at,
        )


__all__ = ["ModuleEntity", "ModuleVersionEntity"]
