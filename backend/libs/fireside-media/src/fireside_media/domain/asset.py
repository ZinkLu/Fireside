"""Asset metadata, provenance and references."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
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


def kind_of_mime(mime: str) -> MediaKind:
    return "image" if mime.startswith("image/") else "audio"


def default_role(kind: MediaKind) -> MediaRole:
    return "other"


def check_role_for_kind(role: str, kind: MediaKind) -> None:
    from fireside_kernel.errors import ValidationError

    if role not in MEDIA_ROLES:
        raise ValidationError("Unknown media role", {"role": role, "allowed": sorted(MEDIA_ROLES)})
    allowed = IMAGE_ROLES if kind == "image" else AUDIO_ROLES
    if role not in allowed:
        raise ValidationError(
            "Role is invalid for this media kind", {"role": role, "kind": kind, "allowed": sorted(allowed)}
        )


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
    "check_role_for_kind",
    "default_role",
    "kind_of_mime",
]
