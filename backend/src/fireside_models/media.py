"""Asset metadata, provenance and references."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, get_args

from fireside_kernel.ids import EntityId, MediaAssetId, ModuleVersionId, PrincipalId, SeatId, WorldId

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
MUTABLE_FIELDS: frozenset[str] = frozenset({"title", "caption", "tags", "role", "license_note"})


@dataclass(frozen=True, kw_only=True)
class MediaProvenance:
    """Immutable information about the origin of a media asset."""

    kind: MediaProvenanceKind
    license_note: str | None = None


@dataclass(frozen=True, kw_only=True)
class MediaAsset:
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
    provenance: MediaProvenance
    status: MediaStatus = "active"
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class References:
    """All persistent uses of a media asset."""

    entity_avatar_ids: tuple[EntityId, ...] = ()
    principal_ids: tuple[PrincipalId, ...] = ()
    #: Frozen modules and game seats retain their avatar references until they are removed.
    seat_ids: tuple[SeatId, ...] = ()
    module_version_ids: tuple[ModuleVersionId, ...] = ()

    world_snapshot_ids: tuple[str, ...] = ()
    rule_snapshot_ids: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not (
            self.entity_avatar_ids
            or self.principal_ids
            or self.seat_ids
            or self.module_version_ids
            or self.world_snapshot_ids
            or self.rule_snapshot_ids
        )

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "entity_avatar_ids": list(self.entity_avatar_ids),
            "principal_ids": list(self.principal_ids),
            "seat_ids": list(self.seat_ids),
            "module_version_ids": list(self.module_version_ids),
            "world_snapshot_ids": list(self.world_snapshot_ids),
            "rule_snapshot_ids": list(self.rule_snapshot_ids),
        }


@dataclass(frozen=True, kw_only=True)
class AvatarFile:
    data: bytes
    mime: str
    name: str = ""


@dataclass(frozen=True, kw_only=True)
class UploadResult:
    asset: MediaAsset
    created: bool  # False indicates an existing asset with the same content.


@dataclass(frozen=True, kw_only=True)
class ContentHandle:
    """Resolved asset content returned to a reader."""

    mime: str
    size_bytes: int
    etag: str  # Original SHA-256 digest, optionally followed by a variant suffix.
    path: Path | None = None
    data: bytes | None = None
    variant: str | None = None


@dataclass(frozen=True, kw_only=True)
class GcReport:
    scanned: int
    orphans: int
    freed_bytes: int
    dry_run: bool
    orphan_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, int]:
        return {"scanned": self.scanned, "orphans": self.orphans, "freed_bytes": self.freed_bytes}


@dataclass(frozen=True, kw_only=True)
class IntegrityCheck:
    name: str  # blobs_missing | blobs_orphans | blobs_integrity
    status: Literal["ok", "warn", "fail"]
    count: int = 0
    detail: str = ""
    refs: tuple[str, ...] = field(default_factory=tuple)


__all__ = [
    "AUDIO_ROLES",
    "IMAGE_ROLES",
    "MEDIA_KINDS",
    "MEDIA_ROLES",
    "MUTABLE_FIELDS",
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
