"""Validate and store media assets and their metadata."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, Immutable, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import EventCollector
from fireside_kernel.paging import Page
from pydantic import ValidationError as PydanticValidationError

from fireside.media.config import MediaConfig
from fireside.media.policy import IMAGE_MIMES, MediaPolicy, check_role_for_kind, default_role, kind_of_mime
from fireside.media.probes import AudioProbe, ImageProbe
from fireside.media.variants import check_focus, check_stage_frame
from fireside.models.events import MediaAssetArchived, MediaAssetCreated, MediaAssetUpdated
from fireside.models.ids import MediaAssetId, WorldId, new_media_asset_id
from fireside.models.media import (
    MUTABLE_FIELDS,
    ContentHandle,
    FaceFocus,
    MediaAsset,
    MediaKind,
    MediaProvenance,
    MediaProvenanceKind,
    References,
    StageFrame,
    UploadResult,
)
from fireside.store.repos.media import MediaAssetRepository
from fireside.store.repos.world import WorldRepository

logger = logging.getLogger(__name__)


def _title_from(filename: str | None) -> str:
    if filename:
        stem = Path(filename).name.rsplit(".", 1)[0].strip()
        if stem:
            return stem[:80]
    return "Untitled asset"


def _prepare_image(image_probe: ImageProbe, data: bytes) -> tuple[bytes, str, int, int]:
    """Validate an image and remove source metadata."""
    clean = image_probe.strip_metadata(data)
    mime, w, h = image_probe.probe(clean)
    return clean, mime, w, h


@dataclass(frozen=True, kw_only=True)
class _MetaChanges:
    """Allowed metadata changes to an asset."""

    title: str | None = None
    caption: str | None = None
    license_note: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    clear: list[str] = field(default_factory=list)


def _focus_change(value: object, asset: MediaAsset) -> FaceFocus | None:
    """Validate a face box against the image; None restores the default box."""
    if asset.kind != "image":
        raise ValidationError("Only images have a face box", {"kind": asset.kind})
    if value is None:
        return None
    try:
        box = FaceFocus.model_validate(value)
    except PydanticValidationError as exc:
        raise ValidationError("Invalid face box", {"focus": value if isinstance(value, dict) else None}) from exc
    check_focus(box, asset.width, asset.height)
    return box


def _meta_changes(patch: Mapping[str, object], kind: MediaKind) -> _MetaChanges:
    """Validate a partial media metadata update."""
    title: str | None = None
    texts: dict[str, str] = {}
    tags: list[str] | None = None
    role: str | None = None
    clear: list[str] = []
    if "title" in patch:
        title = str(patch["title"] or "").strip()
        if not title:
            raise ValidationError("Title cannot be blank")
        title = title[:200]
    for name in ("caption", "license_note"):
        if name not in patch:
            continue
        if patch[name] is None:
            clear.append(name)
        else:
            texts[name] = str(patch[name])
    if "tags" in patch:
        raw = patch["tags"] or ()
        if not isinstance(raw, (list, tuple)):
            raise ValidationError("Tags must be a list", {"tags": raw})
        tags = [str(t).strip() for t in raw if str(t).strip()]
    if "role" in patch:
        role = str(patch["role"])
        check_role_for_kind(role, kind)
    return _MetaChanges(
        title=title,
        caption=texts.get("caption"),
        license_note=texts.get("license_note"),
        tags=tags,
        role=role,
        clear=clear,
    )


def _check_upload_focus(focus: FaceFocus | None, kind: MediaKind, width: int | None, height: int | None) -> None:
    if focus is None:
        return
    if kind != "image":
        raise ValidationError("Only images have a face box", {"kind": kind})
    check_focus(focus, width, height)


class MediaAssetService(BaseService):
    """Validate and store media assets and their metadata."""

    clock: Clock
    collector: EventCollector
    media_assets: MediaAssetRepository
    worlds: WorldRepository
    blobs: BlobStore
    image_probe: ImageProbe
    audio_probe: AudioProbe
    config: MediaConfig

    async def _asset(self, asset_id: MediaAssetId) -> MediaAsset:
        asset = await self.media_assets.get(asset_id)
        if asset is None:
            raise NotFound("media", asset_id, "Media asset not found")
        return asset

    async def _check_world(self, world_id: WorldId | None) -> None:
        if world_id is not None and await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id, "World not found")

    async def _reuse_existing(
        self, existing: MediaAsset, *, world_id: WorldId | None, focus: FaceFocus | None, stage_frame: StageFrame | None
    ) -> UploadResult:
        reactivate = existing.status == "archived"
        apply_focus = focus if focus is not None and existing.focus is None else None
        apply_frame = stage_frame if existing.stage_frame is None else None
        if reactivate or apply_focus is not None or apply_frame is not None:
            existing = await self.media_assets.update_meta(
                existing.id,
                status="active" if reactivate else None,
                focus=apply_focus,
                stage_frame=apply_frame,
            )
            self.collector.collect(MediaAssetUpdated(world_id=world_id, asset_id=existing.id))
            logger.info("upload dedupe hit updated asset=%s reactivated=%s", existing.id, reactivate)
        else:
            logger.info("upload dedupe hit asset=%s ref=%s", existing.id, existing.blob_ref)
        return UploadResult(asset=existing, created=False)

    async def upload_asset(
        self,
        *,
        world_id: WorldId | None,
        data: bytes,
        filename: str | None = None,
        declared_mime: str | None = None,
        role: str | None = None,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] = (),
        license_note: str | None = None,
        focus: FaceFocus | None = None,
        stage_frame: StageFrame | None = None,
        provenance_kind: MediaProvenanceKind = "uploaded",
    ) -> UploadResult:
        """Validate and store an upload, reusing identical content."""
        logger.info(
            "upload_asset world=%s filename=%r size=%d declared=%s", world_id, filename, len(data), declared_mime
        )
        await self._check_world(world_id)
        policy = MediaPolicy(max_upload_bytes=self.config.max_upload_bytes)
        mime = policy.check(data, declared_mime=declared_mime)
        kind = kind_of_mime(mime)
        if role is not None:
            check_role_for_kind(role, kind)
        width = height = duration_ms = None
        if mime in IMAGE_MIMES:
            try:
                data, probed_mime, width, height = await asyncio.to_thread(_prepare_image, self.image_probe, data)
            except DomainError:
                raise
            except Exception as exc:  # Damaged image.
                logger.warning("image probe failed (%s): %s", mime, exc)
                raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "Could not read the image", {"mime": mime}) from exc
            if probed_mime != mime:
                logger.warning("image probe mime %s differs from magic %s", probed_mime, mime)
        else:
            try:
                _, duration_ms = await asyncio.to_thread(self.audio_probe.probe, data)
            except Exception as exc:  # noqa: BLE001 - Duration metadata is optional.
                logger.warning("audio probe failed (%s): %s", mime, exc)
        _check_upload_focus(focus, kind, width, height)
        if stage_frame is not None:
            check_stage_frame(stage_frame, width, height)
        info = await asyncio.to_thread(self.blobs.put, data, mime=mime)
        existing = await self.media_assets.find_by_blob(world_id, info.ref)
        if existing is not None and kind == "image" and provenance_kind == "imported":
            # Two archived references can share pixels while prescribing different compositions.
            # Reuse matching metadata or create a distinct asset over the same stored blob.
            copies = await self.media_assets.images_by_blob(info.ref)
            existing = next(
                (
                    asset
                    for asset in copies
                    if asset.world_id == world_id
                    and asset.stage_frame == stage_frame
                    and asset.focus == focus
                    and asset.role == (role or default_role(kind))
                ),
                None,
            )
        if existing is not None:
            return await self._reuse_existing(existing, world_id=world_id, focus=focus, stage_frame=stage_frame)
        now = self.clock.now()
        asset = MediaAsset(
            id=new_media_asset_id(),
            world_id=world_id,
            kind=kind,
            role=role or default_role(kind),  # type: ignore[arg-type]
            blob_ref=info.ref,
            mime=mime,
            size_bytes=info.size_bytes,
            width=width,
            height=height,
            duration_ms=duration_ms,
            title=(title or "").strip() or _title_from(filename),
            caption=caption,
            tags=tuple(t.strip() for t in tags if t and t.strip()),
            license_note=license_note,
            focus=focus,
            stage_frame=stage_frame,
            provenance=MediaProvenance(kind=provenance_kind, license_note=license_note),
            status="active",
            created_at=now,
            updated_at=now,
        )
        await self.media_assets.add(asset)
        self.collector.collect(MediaAssetCreated(world_id=world_id, asset_id=asset.id))
        logger.info(
            "media asset created id=%s world=%s kind=%s mime=%s ref=%s", asset.id, world_id, kind, mime, info.ref
        )
        return UploadResult(asset=asset, created=True)

    async def get_asset(self, asset_id: MediaAssetId, *, world_id: WorldId | None = None) -> MediaAsset:
        """Return the asset metadata or fail if absent."""
        asset = await self._asset(asset_id)
        if world_id is not None and asset.world_id != world_id:
            raise NotFound("media", asset_id, "Media asset not found")
        return asset

    async def list_assets(
        self,
        world_id: WorldId | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        q: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Page[MediaAsset]:
        limit = max(1, min(limit, 200))
        return await self.media_assets.list(
            world_id, kind=kind, role=role, status=status, q=q, cursor=cursor, limit=limit
        )

    async def open_content(self, asset_id: MediaAssetId) -> ContentHandle:
        """Resolve the stored original for reading; renditions are served by digest instead."""
        a = await self._asset(asset_id)
        ref = BlobRef(a.blob_ref)
        blobs = self.blobs
        if not await asyncio.to_thread(blobs.exists, ref):
            logger.warning("media content missing asset=%s ref=%s", a.id, a.blob_ref)
            raise DomainError(ErrorCode.E_MEDIA_CONTENT_MISSING, "Media file missing", {"asset_id": a.id})
        path = await asyncio.to_thread(blobs.local_path, ref)
        if path is not None:
            return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, path=path)
        data = await asyncio.to_thread(blobs.read, ref)
        return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, data=data)

    async def update_asset_meta(self, asset_id: MediaAssetId, patch: Mapping[str, object]) -> MediaAsset:
        """Update the editable asset metadata."""
        a = await self._asset(asset_id)
        bad = sorted(set(patch) - MUTABLE_FIELDS)
        if bad:
            logger.warning("update_asset_meta rejected immutable fields asset=%s fields=%s", asset_id, bad)
            raise Immutable("Media content and provenance are immutable", {"fields": bad, "asset_id": asset_id})
        c = _meta_changes(patch, a.kind)
        focus = _focus_change(patch["focus"], a) if "focus" in patch else None
        stage_frame = None
        if "stage_frame" in patch:
            if a.kind != "image":
                raise ValidationError("Only images have a stage frame")
            if patch["stage_frame"] is None:
                c.clear.append("stage_frame")
            else:
                try:
                    stage_frame = StageFrame.model_validate(patch["stage_frame"])
                except PydanticValidationError as exc:
                    raise ValidationError("Invalid stage frame") from exc
                check_stage_frame(stage_frame, a.width, a.height)
        out = await self.media_assets.update_meta(
            asset_id,
            title=c.title,
            caption=c.caption,
            tags=c.tags,
            role=c.role,
            license_note=c.license_note,
            focus=focus,
            stage_frame=stage_frame,
            clear=[*c.clear, "focus"] if "focus" in patch and focus is None else c.clear,
        )
        self.collector.collect(MediaAssetUpdated(world_id=a.world_id, asset_id=asset_id))
        logger.info("media meta updated id=%s fields=%s", asset_id, sorted(patch))
        return out

    async def archive_asset(self, asset_id: MediaAssetId) -> MediaAsset:
        a = await self._asset(asset_id)
        if a.status == "archived":
            logger.info("archive_asset idempotent id=%s", asset_id)
            return a
        out = await self.media_assets.update_meta(asset_id, status="archived")
        self.collector.collect(MediaAssetArchived(world_id=a.world_id, asset_id=asset_id))
        logger.info("media asset archived id=%s", asset_id)
        return out

    async def references(self, asset_id: MediaAssetId) -> References:
        await self._asset(asset_id)
        return await self.media_assets.references(asset_id)

    async def purge_asset(self, asset_id: MediaAssetId) -> None:
        """Delete an asset only after checking all live and frozen references."""
        a = await self._asset(asset_id)
        refs = await self.media_assets.references(asset_id)
        if not refs.empty:
            logger.warning("purge_asset blocked id=%s references=%s", asset_id, refs.to_dict())
            raise PreconditionFailed(ErrorCode.E_MEDIA_IN_USE, "This media asset is in use", refs.to_dict())
        await self.media_assets.delete(asset_id)
        self.collector.collect(MediaAssetArchived(world_id=a.world_id, asset_id=asset_id))
        logger.info("media asset purged id=%s ref=%s (blob left for gc)", asset_id, a.blob_ref)


__all__ = [
    "MediaAssetService",
]
