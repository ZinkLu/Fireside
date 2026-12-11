"""Asset metadata, provenance and references."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Literal, get_args

from pydantic import Field

from fireside_models.base import FrozenModel
from fireside_models.ids import EntityId, MediaAssetId, ModuleId, ModuleVersionId, PrincipalId, WorldId

logger = logging.getLogger(__name__)

MediaKind = Literal["image", "audio"]
MediaRole = Literal["portrait", "scene", "cover", "bgm", "ambience", "sfx", "voice", "reference", "other"]
MediaStatus = Literal["active", "archived"]
MediaProvenanceKind = Literal["uploaded", "generated", "imported", "sample"]

MEDIA_KINDS: frozenset[str] = frozenset(get_args(MediaKind))
MEDIA_ROLES: frozenset[str] = frozenset(get_args(MediaRole))

IMAGE_ROLES: frozenset[str] = frozenset({"portrait", "scene", "cover", "reference", "other"})
AUDIO_ROLES: frozenset[str] = frozenset({"bgm", "ambience", "sfx", "voice", "other"})

# Fields editable through PATCH.
MUTABLE_FIELDS: frozenset[str] = frozenset({"title", "caption", "tags", "role", "license_note", "focus", "stage_frame"})


class MediaProvenance(FrozenModel):
    """Immutable information about the origin of a media asset."""

    kind: MediaProvenanceKind
    license_note: str | None = None


class FaceFocus(FrozenModel):
    """The square that small avatars show, in the pixel coordinates of the stored original."""

    x: int = Field(ge=0, description="Left edge")
    y: int = Field(ge=0, description="Top edge")
    s: int = Field(ge=1, description="Side length")


class StageFrame(FrozenModel):
    """A rectangular stage composition in pixels of the stored original."""

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class ImageView(FrozenModel):
    """An image as payloads carry it: the content digest, the original size and the face variant name.

    Clients build every image address from these values, so payloads never contain a URL or a storage location.
    """

    key: str = Field(description="SHA-256 digest of the stored original")
    width: int
    height: int
    face: str = Field(description="Variant name of the face crop, such as face-384-122-768")
    stage_frame: StageFrame | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Author's stage frame for any use of this asset",
    )
    portrait_frame: StageFrame | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Automatic frame for use as a character portrait",
    )


class MediaAsset(FrozenModel):
    id: MediaAssetId
    world_id: WorldId | None
    kind: MediaKind
    role: MediaRole
    blob_ref: str
    mime: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    title: str = ""
    caption: str | None = None
    tags: tuple[str, ...] = ()
    license_note: str | None = None  # Editable license statement, initially copied from provenance.
    #: The face box chosen by the author; images without one use the default box.
    focus: FaceFocus | None = None
    stage_frame: StageFrame | None = None
    provenance: MediaProvenance
    status: MediaStatus = "active"
    created_at: datetime
    updated_at: datetime


class References(FrozenModel):
    """All persistent uses of a media asset."""

    entity_avatar_ids: tuple[EntityId, ...] = ()
    #: Documents whose typed metadata names the asset, such as a future character expression or map pin.
    entity_meta_ids: tuple[EntityId, ...] = ()
    #: Documents whose Markdown body embeds the asset as a standalone image block.
    entity_body_ids: tuple[EntityId, ...] = ()
    principal_ids: tuple[PrincipalId, ...] = ()
    #: Modules whose live cover references this asset.
    module_cover_ids: tuple[ModuleId, ...] = ()
    #: Frozen modules retain their cover, avatar and body image references until they are removed.
    module_version_ids: tuple[ModuleVersionId, ...] = ()

    world_snapshot_ids: tuple[str, ...] = ()
    rule_snapshot_ids: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not (
            self.entity_avatar_ids
            or self.entity_meta_ids
            or self.entity_body_ids
            or self.principal_ids
            or self.module_cover_ids
            or self.module_version_ids
            or self.world_snapshot_ids
            or self.rule_snapshot_ids
        )

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "entity_avatar_ids": list(self.entity_avatar_ids),
            "entity_meta_ids": list(self.entity_meta_ids),
            "entity_body_ids": list(self.entity_body_ids),
            "principal_ids": list(self.principal_ids),
            "module_cover_ids": list(self.module_cover_ids),
            "module_version_ids": list(self.module_version_ids),
            "world_snapshot_ids": list(self.world_snapshot_ids),
            "rule_snapshot_ids": list(self.rule_snapshot_ids),
        }


class AvatarFile(FrozenModel):
    data: bytes
    mime: str
    name: str = ""
    role: MediaRole | None = None
    focus: FaceFocus | None = None
    stage_frame: StageFrame | None = None
    license_note: str | None = None


class UploadResult(FrozenModel):
    asset: MediaAsset
    created: bool  # False indicates an existing asset with the same content.


class ContentHandle(FrozenModel):
    """Resolved asset content returned to a reader."""

    mime: str
    size_bytes: int
    etag: str  # SHA-256 digest of the original.
    path: Path | None = None
    data: bytes | None = None


class GcReport(FrozenModel):
    scanned: int
    orphans: int
    freed_bytes: int
    dry_run: bool
    orphan_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, int]:
        return {"scanned": self.scanned, "orphans": self.orphans, "freed_bytes": self.freed_bytes}


class IntegrityCheck(FrozenModel):
    name: str  # blobs_missing | blobs_orphans | blobs_integrity
    status: Literal["ok", "warn", "fail"]
    count: int = 0
    detail: str = ""
    refs: tuple[str, ...] = Field(default_factory=tuple)


__all__ = [
    "AUDIO_ROLES",
    "IMAGE_ROLES",
    "MEDIA_KINDS",
    "MEDIA_ROLES",
    "MUTABLE_FIELDS",
    "FaceFocus",
    "StageFrame",
    "ImageView",
    "MediaAsset",
    "MediaKind",
    "MediaProvenance",
    "MediaProvenanceKind",
    "MediaRole",
    "MediaStatus",
    "References",
    "AvatarFile",
    "UploadResult",
    "ContentHandle",
    "GcReport",
    "IntegrityCheck",
]
