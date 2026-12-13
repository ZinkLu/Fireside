"""Media provenance, content addresses and editable metadata."""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Self

from pydantic import Field
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_models.ids import MediaAssetId, WorldId
from fireside_models.media import (
    FaceFocus,
    MediaAsset,
    MediaKind,
    MediaProvenance,
    MediaProvenanceKind,
    MediaRole,
    MediaStatus,
    StageFrame,
)
from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


@dataclass(frozen=True, kw_only=True)
class MediaAssetData:
    """Mutable fields stored alongside content and provenance."""

    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    title: str = ""
    caption: str | None = None
    tags: tuple[str, ...] = ()
    license_note: str | None = None
    focus: FaceFocus | None = None
    stage_frame: Annotated[StageFrame | None, Field(exclude_if=lambda value: value is None)] = None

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
            focus=a.focus,
            stage_frame=a.stage_frame,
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
    world_id: Mapped[WorldId | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"), default=None)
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
            focus=d.focus,
            stage_frame=d.stage_frame,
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


__all__ = ["MediaAssetData", "MediaAssetEntity"]
