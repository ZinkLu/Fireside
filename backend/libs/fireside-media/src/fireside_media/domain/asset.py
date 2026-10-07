"""MediaAsset 与 MediaProvenance（19-media.md §2.1）。

出处不可变：``provenance`` 与内容字段（blob_ref / mime / size_bytes / kind / world_id）在创建后由
store 触发器守护；可变元数据只有 title / caption / tags / role / status / license_note。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal, get_args  # Any：仅开放 JSON 载荷

from fireside_kernel.ids import (
    BindingId,
    EntityId,
    GenerationId,
    ImportId,
    MediaAssetId,
    PrincipalId,
    StylePresetId,
    WorldId,
)

logger = logging.getLogger(__name__)

MediaKind = Literal["image", "audio"]
MediaRole = Literal["portrait", "scene", "cover", "bgm", "ambience", "sfx", "voice", "reference", "other"]
MediaStatus = Literal["active", "archived"]
MediaProvenanceKind = Literal["uploaded", "generated", "imported", "sample"]

MEDIA_KINDS: frozenset[str] = frozenset(get_args(MediaKind))
MEDIA_ROLES: frozenset[str] = frozenset(get_args(MediaRole))
MEDIA_STATUSES: frozenset[str] = frozenset(get_args(MediaStatus))
PROVENANCE_KINDS: frozenset[str] = frozenset(get_args(MediaProvenanceKind))

IMAGE_ROLES: frozenset[str] = frozenset({"portrait", "scene", "cover", "reference", "other"})
AUDIO_ROLES: frozenset[str] = frozenset({"bgm", "ambience", "sfx", "voice", "other"})

# 可由 PATCH 修改的字段（REST §14）
MUTABLE_FIELDS: frozenset[str] = frozenset({"title", "caption", "tags", "role", "license_note"})


@dataclass(frozen=True, kw_only=True)
class PromptSnapshot:
    text: str
    negative: str | None = None
    seed: int | None = None
    style_preset_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "negative": self.negative,
            "seed": self.seed,
            "style_preset_name": self.style_preset_name,
        }

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> PromptSnapshot:
        seed = d.get("seed")
        return PromptSnapshot(
            text=str(d.get("text") or ""),
            negative=d.get("negative"),
            seed=int(seed) if seed is not None else None,
            style_preset_name=d.get("style_preset_name"),
        )


@dataclass(frozen=True, kw_only=True)
class MediaProvenance:
    """不可变出处。``imported`` 时 ``origin`` 携带来源文档中的原出处（不可洗白）。"""

    kind: MediaProvenanceKind
    generation_id: GenerationId | None = None
    model: str | None = None
    provider: str | None = None
    prompt_snapshot: PromptSnapshot | None = None
    import_job_id: ImportId | None = None
    origin: MediaProvenance | None = None
    license_note: str | None = None

    def root(self) -> MediaProvenance:
        """沿 origin 链走到最初的出处。"""
        p: MediaProvenance = self
        while p.origin is not None:
            p = p.origin
        return p

    def chain(self) -> list[MediaProvenanceKind]:
        out: list[MediaProvenanceKind] = []
        p: MediaProvenance | None = self
        while p is not None:
            out.append(p.kind)
            p = p.origin
        return out

    def redacted(self) -> MediaProvenance:
        """角色视图：去掉描述快照 / 生成 id / 模型（整条 origin 链都去）。"""
        return replace(
            self,
            generation_id=None,
            model=None,
            provider=None,
            prompt_snapshot=None,
            origin=self.origin.redacted() if self.origin else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "generation_id": self.generation_id,
            "model": self.model,
            "provider": self.provider,
            "prompt_snapshot": self.prompt_snapshot.to_dict() if self.prompt_snapshot else None,
            "import_job_id": self.import_job_id,
            "origin": self.origin.to_dict() if self.origin else None,
            "license_note": self.license_note,
        }

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> MediaProvenance:
        kind = d.get("kind")
        if kind not in PROVENANCE_KINDS:
            from fireside_kernel.errors import ValidationError

            raise ValidationError("素材出处类型不正确", {"kind": kind})
        snap = d.get("prompt_snapshot")
        origin = d.get("origin")
        return MediaProvenance(
            kind=kind,  # type: ignore[arg-type]
            generation_id=d.get("generation_id"),
            model=d.get("model"),
            provider=d.get("provider"),
            prompt_snapshot=PromptSnapshot.from_dict(snap) if isinstance(snap, Mapping) else None,
            import_job_id=d.get("import_job_id"),
            origin=MediaProvenance.from_dict(origin) if isinstance(origin, Mapping) else None,
            license_note=d.get("license_note"),
        )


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
    license_note: str | None = None  # 可改的授权说明；初值 = provenance.license_note
    provenance: MediaProvenance
    status: MediaStatus = "active"
    created_at: datetime
    updated_at: datetime

    def redacted(self) -> MediaAsset:
        """``MediaAssetRestricted``：角色视图下的形状（无 prompt_snapshot / generation_id / model）。"""
        return replace(self, provenance=self.provenance.redacted())


@dataclass(frozen=True, kw_only=True)
class References:
    """谁在用这个素材（``E_MEDIA_IN_USE`` 的 details）。"""

    entity_avatar_ids: tuple[EntityId, ...] = ()
    principal_ids: tuple[PrincipalId, ...] = ()
    binding_ids: tuple[BindingId, ...] = ()
    style_preset_ids: tuple[StylePresetId, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.entity_avatar_ids or self.principal_ids or self.binding_ids or self.style_preset_ids)

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "entity_avatar_ids": list(self.entity_avatar_ids),
            "principal_ids": list(self.principal_ids),
            "binding_ids": list(self.binding_ids),
            "style_preset_ids": list(self.style_preset_ids),
        }


def kind_of_mime(mime: str) -> MediaKind:
    return "image" if mime.startswith("image/") else "audio"


def default_role(kind: MediaKind) -> MediaRole:
    return "other"


def check_role_for_kind(role: str, kind: MediaKind) -> None:
    from fireside_kernel.errors import ValidationError

    if role not in MEDIA_ROLES:
        raise ValidationError("素材用途不正确", {"role": role, "allowed": sorted(MEDIA_ROLES)})
    allowed = IMAGE_ROLES if kind == "image" else AUDIO_ROLES
    if role not in allowed:
        raise ValidationError("这个用途与素材类型不符", {"role": role, "kind": kind, "allowed": sorted(allowed)})


def asset_to_dict(asset: MediaAsset, *, content_url_prefix: str | None = "/api/v1/media") -> dict[str, Any]:
    """REST 形状（01-rest-api.md §14 MediaAsset）。"""
    prov = asset.provenance.to_dict()
    if asset.license_note is not None:
        prov["license_note"] = asset.license_note
    out: dict[str, Any] = {
        "id": asset.id,
        "world_id": asset.world_id,
        "kind": asset.kind,
        "role": asset.role,
        "mime": asset.mime,
        "size_bytes": asset.size_bytes,
        "width": asset.width,
        "height": asset.height,
        "duration_ms": asset.duration_ms,
        "title": asset.title,
        "caption": asset.caption,
        "tags": list(asset.tags),
        "provenance": prov,
        "status": asset.status,
        "created_at": asset.created_at,
        "updated_at": asset.updated_at,
    }
    if content_url_prefix:
        out["content_url"] = f"{content_url_prefix}/{asset.id}/content"
        if asset.kind == "image":
            out["thumb_url"] = f"{content_url_prefix}/{asset.id}/content?variant=thumb"
    return out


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
    "PromptSnapshot",
    "References",
    "asset_to_dict",
    "check_role_for_kind",
    "default_role",
    "kind_of_mime",
]
