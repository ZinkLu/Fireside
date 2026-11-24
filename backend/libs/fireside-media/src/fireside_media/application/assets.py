"""Validate and store assets and their derived variants."""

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
from fireside_kernel.events import EventCollector, MediaAssetArchived, MediaAssetCreated, MediaAssetUpdated
from fireside_kernel.ids import MediaAssetId, WorldId, new_media_asset_id
from fireside_kernel.paging import Page
from fireside_world.domain.ports import WorldRepository

from fireside_media.config import MediaConfig
from fireside_media.domain.asset import (
    MUTABLE_FIELDS,
    MediaAsset,
    MediaKind,
    MediaProvenance,
    References,
    check_role_for_kind,
    default_role,
    kind_of_mime,
)
from fireside_media.domain.policy import IMAGE_MIMES, MediaPolicy
from fireside_media.domain.ports import AudioProbe, ImageProbe, MediaAssetRepository

logger = logging.getLogger(__name__)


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


def _build_variant(blobs: BlobStore, image_probe: ImageProbe, ref: BlobRef, variant: str, px: int) -> tuple[bytes, str]:
    """Generate a requested image variant."""
    out, mime = image_probe.thumbnail(blobs.read(ref), px)
    blobs.put_derived(ref, variant, out, mime)
    return out, mime


@dataclass(frozen=True, kw_only=True)
class _MetaChanges:
    """Allowed metadata changes to an asset."""

    title: str | None = None
    caption: str | None = None
    license_note: str | None = None
    tags: list[str] | None = None
    role: str | None = None
    clear: list[str] = field(default_factory=list)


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


class MediaAssetService(BaseService):
    """Validate and store assets and their derived variants."""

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
        info = await asyncio.to_thread(self.blobs.put, data, mime=mime)
        existing = await self.media_assets.find_by_blob(world_id, info.ref)
        if existing is not None:
            if existing.status == "archived":
                existing = await self.media_assets.update_meta(existing.id, status="active")
                self.collector.collect(MediaAssetUpdated(world_id=world_id, asset_id=existing.id))
                logger.info("upload dedupe hit archived asset=%s → reactivated", existing.id)
            else:
                logger.info("upload dedupe hit asset=%s ref=%s", existing.id, info.ref)
            return UploadResult(asset=existing, created=False)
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
            provenance=MediaProvenance(kind="uploaded", license_note=license_note),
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

    async def open_content(self, asset_id: MediaAssetId, *, variant: str | None = None) -> ContentHandle:
        """Resolve original or derived content for reading."""
        a = await self._asset(asset_id)
        ref = BlobRef(a.blob_ref)
        blobs = self.blobs
        if not await asyncio.to_thread(blobs.exists, ref):
            logger.warning("media content missing asset=%s ref=%s", a.id, a.blob_ref)
            raise DomainError(ErrorCode.E_MEDIA_CONTENT_MISSING, "Media file missing", {"asset_id": a.id})
        if variant is None or variant == "original":
            path = await asyncio.to_thread(blobs.local_path, ref)
            if path is not None:
                return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, path=path)
            data = await asyncio.to_thread(blobs.read, ref)
            return ContentHandle(mime=a.mime, size_bytes=a.size_bytes, etag=a.blob_ref, data=data)
        sizes = self.config.variant_px()
        if variant not in sizes:
            raise ValidationError("Unsupported variant", {"variant": variant, "allowed": sorted(sizes)})
        if a.kind != "image":
            raise ValidationError("Audio assets have no variants", {"variant": variant, "kind": a.kind})
        cached = await asyncio.to_thread(blobs.open_derived, ref, variant)
        if cached is not None:
            logger.debug("derived cache hit asset=%s variant=%s", a.id, variant)
            return ContentHandle(
                mime="image/webp", size_bytes=len(cached), etag=f"{a.blob_ref}:{variant}", data=cached, variant=variant
            )
        out, mime = await asyncio.to_thread(_build_variant, blobs, self.image_probe, ref, variant, sizes[variant])
        logger.info("derived variant built asset=%s variant=%s bytes=%d", a.id, variant, len(out))
        return ContentHandle(mime=mime, size_bytes=len(out), etag=f"{a.blob_ref}:{variant}", data=out, variant=variant)

    async def update_asset_meta(self, asset_id: MediaAssetId, patch: Mapping[str, object]) -> MediaAsset:
        """Update the editable asset metadata."""
        a = await self._asset(asset_id)
        bad = sorted(set(patch) - MUTABLE_FIELDS)
        if bad:
            logger.warning("update_asset_meta rejected immutable fields asset=%s fields=%s", asset_id, bad)
            raise Immutable("Media content and provenance are immutable", {"fields": bad, "asset_id": asset_id})
        c = _meta_changes(patch, a.kind)
        out = await self.media_assets.update_meta(
            asset_id,
            title=c.title,
            caption=c.caption,
            tags=c.tags,
            role=c.role,
            license_note=c.license_note,
            clear=c.clear,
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


__all__ = ["ContentHandle", "MediaAssetService", "UploadResult"]
