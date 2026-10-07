"""media 表：media_assets / media_bindings / media_binding_knowledge / media_style_presets / media_generations。"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal, Self

from fireside_kernel.ids import BindingId, EntityId, GenerationId, MediaAssetId, StylePresetId, WorldId
from fireside_media.domain.asset import (
    MediaAsset,
    MediaKind,
    MediaProvenance,
    MediaProvenanceKind,
    MediaRole,
    MediaStatus,
)
from fireside_media.domain.binding import MediaBinding, Slot, Target, TargetKind
from fireside_media.domain.generation import GenerationJob, JobStatus
from fireside_media.domain.style import StylePreset
from fireside_world.domain.model import Knowledge
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import IntBool, JsonOf


@dataclass(frozen=True, kw_only=True)
class MediaAssetData:
    """``media_assets.data_json`` 的形状：可变元数据（出处与内容列之外）。"""

    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    title: str = ""
    caption: str | None = None
    tags: tuple[str, ...] = ()
    license_note: str | None = None

    @classmethod
    def of(cls, a: MediaAsset) -> Self:
        return cls(
            width=a.width,
            height=a.height,
            duration_ms=a.duration_ms,
            title=a.title,
            caption=a.caption,
            tags=tuple(a.tags),
            license_note=a.license_note,
        )


class MediaAssetEntity(Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        CheckConstraint("kind IN ('image','audio')", name="kind"),
        CheckConstraint(
            "role IN ('portrait','scene','cover','bgm','ambience','sfx','voice','reference','other')", name="role"
        ),
        CheckConstraint("prov_kind IN ('uploaded','generated','imported','sample')", name="prov_kind"),
        CheckConstraint("json_valid(prov_json)", name="prov_json"),
        CheckConstraint("status IN ('active','archived')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_media_world", "world_id", "kind", "status"),
        Index("idx_media_blob", "world_id", "blob_ref"),
    )

    id: Mapped[MediaAssetId] = mapped_column(primary_key=True)
    kind: Mapped[MediaKind] = mapped_column(Text)
    role: Mapped[MediaRole] = mapped_column(Text)
    blob_ref: Mapped[str]
    mime: Mapped[str]
    size_bytes: Mapped[int]
    prov_kind: Mapped[MediaProvenanceKind] = mapped_column(Text)
    prov: Mapped[MediaProvenance] = mapped_column("prov_json", JsonOf(MediaProvenance))
    data: Mapped[MediaAssetData] = mapped_column("data_json", JsonOf(MediaAssetData))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    world_id: Mapped[WorldId | None] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), default=None)
    status: Mapped[MediaStatus] = mapped_column(Text, default="active", server_default=text("'active'"))

    def to_domain(self) -> MediaAsset:
        d = self.data
        return MediaAsset(
            id=self.id,
            world_id=self.world_id,
            kind=self.kind,
            role=self.role,
            blob_ref=self.blob_ref,
            mime=self.mime,
            size_bytes=self.size_bytes,
            width=d.width,
            height=d.height,
            duration_ms=d.duration_ms,
            title=d.title,
            caption=d.caption,
            tags=d.tags,
            license_note=d.license_note,
            provenance=self.prov,
            status=self.status,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, a: MediaAsset) -> Self:
        return cls(
            id=a.id,
            kind=a.kind,
            role=a.role,
            blob_ref=a.blob_ref,
            mime=a.mime,
            size_bytes=a.size_bytes,
            prov_kind=a.provenance.kind,
            prov=a.provenance,
            data=MediaAssetData.of(a),
            created_at=a.created_at,
            updated_at=a.updated_at,
            world_id=a.world_id,
            status=a.status,
        )


KnowledgeScope = Literal["common", "secret"]


class MediaBindingEntity(Base):
    __tablename__ = "media_bindings"
    __table_args__ = (
        CheckConstraint("target_kind IN ('world','entity','channel','act','fact')", name="target_kind"),
        CheckConstraint("slot IN ('cover','scene','bgm','ambience','gallery','illustration')", name="slot"),
        CheckConstraint("knowledge_scope IS NULL OR knowledge_scope IN ('common','secret')", name="knowledge_scope"),
        CheckConstraint("(target_kind = 'fact') = (knowledge_scope IS NULL)", name="fact_has_scope"),
        CheckConstraint("(slot = 'illustration') = (target_kind = 'fact')", name="illustration_is_fact"),
        Index(
            "uq_media_bindings_slot",
            "target_kind",
            "target_id",
            "slot",
            unique=True,
            sqlite_where=text("slot NOT IN ('gallery','illustration')"),
        ),
        Index("idx_media_bindings_target", "target_kind", "target_id"),
        Index("idx_media_bindings_asset", "asset_id"),
    )

    id: Mapped[BindingId] = mapped_column(primary_key=True)
    asset_id: Mapped[MediaAssetId] = mapped_column(ForeignKey("media_assets.id", ondelete="CASCADE"))
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))
    target_kind: Mapped[TargetKind] = mapped_column(Text)
    target_id: Mapped[str]
    slot: Mapped[Slot] = mapped_column(Text)
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    knowledge_scope: Mapped[KnowledgeScope | None] = mapped_column(Text, default=None)
    sort_order: Mapped[int] = mapped_column(default=0, server_default=text("0"))

    def to_domain(self, known_by: tuple[EntityId, ...] = ()) -> MediaBinding:
        """``known_by`` 来自 ``media_binding_knowledge``（只对 secret 有意义）。"""
        scope = self.knowledge_scope
        return MediaBinding(
            id=self.id,
            world_id=self.world_id,
            asset_id=self.asset_id,
            target=Target(kind=self.target_kind, id=self.target_id),
            slot=self.slot,
            knowledge=None if scope is None else Knowledge(scope=scope, known_by=known_by),
            sort_order=self.sort_order,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, b: MediaBinding) -> Self:
        return cls(
            id=b.id,
            asset_id=b.asset_id,
            world_id=b.world_id,
            target_kind=b.target.kind,
            target_id=b.target.id,
            slot=b.slot,
            created_at=b.created_at,
            updated_at=b.updated_at,
            knowledge_scope=b.knowledge.scope if b.knowledge else None,
            sort_order=b.sort_order,
        )


class MediaBindingKnowledgeEntity(Base):
    __tablename__ = "media_binding_knowledge"

    binding_id: Mapped[BindingId] = mapped_column(ForeignKey("media_bindings.id", ondelete="CASCADE"), primary_key=True)
    entity_id: Mapped[EntityId] = mapped_column(primary_key=True)


class MediaStylePresetEntity(Base):
    __tablename__ = "media_style_presets"
    __table_args__ = (
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("uq_style_default", "world_id", unique=True, sqlite_where=text("is_default = 1")),
    )

    id: Mapped[StylePresetId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))
    name: Mapped[str]
    data: Mapped[StylePreset] = mapped_column("data_json", JsonOf(StylePreset))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    is_default: Mapped[bool] = mapped_column(IntBool(), default=False, server_default=text("0"))

    def to_domain(self) -> StylePreset:
        """``is_default`` / ``name`` 以列为准（``set_default`` 只改列）。"""
        return replace(self.data, is_default=self.is_default, name=self.name)

    @classmethod
    def from_domain(cls, p: StylePreset) -> Self:
        return cls(
            id=p.id,
            world_id=p.world_id,
            name=p.name,
            data=p,
            created_at=p.created_at,
            updated_at=p.updated_at,
            is_default=p.is_default,
        )


class MediaGenerationEntity(Base):
    __tablename__ = "media_generations"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','succeeded','failed','cancelled')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_generations_world", "world_id", "status"),
    )

    id: Mapped[GenerationId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))
    status: Mapped[JobStatus] = mapped_column(Text)
    data: Mapped[GenerationJob] = mapped_column("data_json", JsonOf(GenerationJob))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> GenerationJob:
        return self.data

    @classmethod
    def from_domain(cls, j: GenerationJob) -> Self:
        return cls(
            id=j.id,
            world_id=j.world_id,
            status=j.status,
            data=j,
            created_at=j.created_at,
            updated_at=j.updated_at,
        )


__all__ = [
    "MediaAssetData",
    "MediaAssetEntity",
    "MediaBindingEntity",
    "MediaBindingKnowledgeEntity",
    "MediaGenerationEntity",
    "MediaStylePresetEntity",
]
