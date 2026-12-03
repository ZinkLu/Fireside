"""Serve the fixed WebP renditions of image assets by content digest."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from dataclasses import field

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.errors import NotFound, ValidationError

from fireside.media.probes import ImageProbe
from fireside.media.variants import WEBP_METHOD, WEBP_QUALITY, VariantSpec, face_boxes, image_view, parse_variant
from fireside.models.ids import MediaAssetId
from fireside.models.media import ImageView
from fireside.store.repos.media import MediaAssetRepository

logger = logging.getLogger(__name__)

_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _render(blobs: BlobStore, image_probe: ImageProbe, ref: BlobRef, spec: VariantSpec) -> bytes:
    """Encode a rendition and store it next to the original; reuse the stored file when it exists."""
    stored = blobs.open_derived(ref, spec.name)
    if stored is not None:
        return stored
    box = None if spec.box is None else (spec.box.x, spec.box.y, spec.box.x + spec.box.s, spec.box.y + spec.box.s)
    out, mime = image_probe.thumbnail(blobs.read(ref), spec.max_px, box=box, quality=WEBP_QUALITY, method=WEBP_METHOD)
    blobs.put_derived(ref, spec.name, out, mime)
    logger.info("rendition built ref=%s variant=%s bytes=%d", ref, spec.name, len(out))
    return out


class MediaImageService(BaseService):
    """Resolve image addresses against the stored assets and render their renditions once per process."""

    media_assets: MediaAssetRepository
    blobs: BlobStore
    image_probe: ImageProbe
    #: Renditions being encoded, keyed by (digest, variant); later requests wait for the first encode.
    _rendering: dict[tuple[str, str], asyncio.Task[bytes]] = field(default_factory=dict, init=False, repr=False)

    async def resolve(self, key: str, variant: str) -> VariantSpec:
        """Check that the digest belongs to an image asset and that a face box is its current or default box."""
        if not _DIGEST.match(key):
            raise ValidationError("Invalid image key", {"key": key[:80]})
        spec = parse_variant(variant)
        assets = await self.media_assets.images_by_blob(key)
        if not assets:
            raise NotFound("media", None, "Image not found")
        if spec.box is not None:
            allowed = {box for asset in assets for box in face_boxes(asset)}
            if spec.box not in allowed:
                logger.info("face variant refused ref=%s variant=%s", key, variant)
                raise NotFound("media", None, "Image variant not found")
        return spec

    async def resolve_asset(self, asset_id: MediaAssetId, variant: str) -> tuple[str, VariantSpec]:
        """Resolve a whole-image rendition of one asset, named by id, to its digest and specification.

        Only the authenticated content route uses this, for Story Table seat portraits, until #91.
        """
        asset = await self.media_assets.get(asset_id)
        if asset is None:
            raise NotFound("media", asset_id, "Media asset not found")
        spec = parse_variant(variant)
        if spec.box is not None:
            raise ValidationError("Face renditions are addressed by digest", {"variant": variant[:40]})
        if asset.kind != "image":
            raise ValidationError("Audio assets have no variants", {"variant": variant, "kind": asset.kind})
        return asset.blob_ref, spec

    async def render(self, key: str, spec: VariantSpec) -> bytes:
        """Return the rendition bytes, encoding them at most once per process."""
        ref = BlobRef(key)
        stored = await asyncio.to_thread(self.blobs.open_derived, ref, spec.name)
        if stored is not None:
            return stored
        slot = (key, spec.name)
        task = self._rendering.get(slot)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(_render, self.blobs, self.image_probe, ref, spec))
            self._rendering[slot] = task

            def _forget(done: asyncio.Task[bytes]) -> None:
                if self._rendering.get(slot) is done:
                    del self._rendering[slot]

            task.add_done_callback(_forget)
        # A cancelled request must not cancel the encode that other requests are waiting for.
        return await asyncio.shield(task)

    async def views(self, asset_ids: Iterable[str]) -> dict[str, ImageView]:
        """Describe the image assets among these ids, keyed by asset id."""
        assets = await self.media_assets.get_many([MediaAssetId(i) for i in set(asset_ids)])
        views = {asset.id: image_view(asset) for asset in assets}
        return {asset_id: view for asset_id, view in views.items() if view is not None}


__all__ = ["MediaImageService"]
