"""Serve the fixed WebP renditions of image assets by content digest."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from dataclasses import field
from typing import Protocol, runtime_checkable

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.errors import NotFound, ValidationError

from fireside_media.probes import BundledImage, BundledImages, ImageProbe
from fireside_media.variants import (
    WEBP_METHOD,
    WEBP_QUALITY,
    VariantSpec,
    allows_variant,
    image_view,
    image_view_of,
    parse_variant,
)
from fireside_models.ids import MediaAssetId
from fireside_models.media import FaceFocus, ImageView, StageFrame
from fireside_store.repos.media import MediaAssetRepository

logger = logging.getLogger(__name__)

_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@runtime_checkable
class PublicRenditions(Protocol):
    """A blob store that can deliver renditions from a public bucket or CDN beside the backend route."""

    def public_url(self, ref: BlobRef, variant: str) -> str | None: ...


def _crop_box(spec: VariantSpec) -> tuple[int, int, int, int] | None:
    if spec.box is None:
        return None
    box = spec.box
    w, h = (box.s, box.s) if isinstance(box, FaceFocus) else (box.width, box.height)
    return (box.x, box.y, box.x + w, box.y + h)


def _render_bytes(image_probe: ImageProbe, data: bytes, spec: VariantSpec) -> bytes:
    out, _mime = image_probe.thumbnail(data, spec.max_px, box=_crop_box(spec), quality=WEBP_QUALITY, method=WEBP_METHOD)
    return out


def _render(blobs: BlobStore, image_probe: ImageProbe, ref: BlobRef, spec: VariantSpec) -> bytes:
    """Encode a rendition and store it next to the original; reuse the stored file when it exists."""
    stored = blobs.open_derived(ref, spec.name)
    if stored is not None:
        return stored
    out, mime = image_probe.thumbnail(
        blobs.read(ref), spec.max_px, box=_crop_box(spec), quality=WEBP_QUALITY, method=WEBP_METHOD
    )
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
    #: In-memory WebP renditions for bundled images served before installation without mutating workspace blobs.
    _bundled_rendered: dict[tuple[str, str], bytes] = field(default_factory=dict, init=False, repr=False)
    #: Renditions confirmed present in the store for public delivery; the digest makes them immutable.
    _public_ready: set[tuple[str, str]] = field(default_factory=set, init=False, repr=False)

    async def _bundled(self, key: str) -> BundledImage | None:
        if not self.container.is_bound(BundledImages):
            return None
        source = await self.container.resolve(BundledImages)
        return await asyncio.to_thread(source.by_key, key)

    async def resolve(self, key: str, variant: str) -> VariantSpec:
        """Resolve a fixed size or a frame advertised by an image with this digest."""
        if not _DIGEST.match(key):
            raise ValidationError("Invalid image key", {"key": key[:80]})
        spec = parse_variant(variant)
        assets = await self.media_assets.images_by_blob(key)
        if assets and spec.box is None:
            return spec
        for asset in assets:
            view = image_view(asset)
            if view and allows_variant(view, spec):
                return spec
        if (
            assets
            and isinstance(spec.box, StageFrame)
            and await self.media_assets.published_cover_frame([asset.id for asset in assets], spec.box)
        ):
            return spec
        if not assets:
            bundled = await self._bundled(key)
            if bundled is None:
                raise NotFound("media", None, "Image not found")
            view = image_view_of(key, bundled.width, bundled.height, bundled.focus, bundled.stage_frame)
            if allows_variant(view, spec):
                return spec
        raise NotFound("media", None, "Image variant not found")

    async def render(self, key: str, spec: VariantSpec) -> bytes:
        """Return the rendition bytes, encoding them at most once per process."""
        ref = BlobRef(key)
        stored = await asyncio.to_thread(self.blobs.open_derived, ref, spec.name)
        if stored is not None:
            return stored
        slot = (key, spec.name)
        cached = self._bundled_rendered.get(slot)
        if cached is not None:
            return cached
        task = self._rendering.get(slot)
        if task is None:

            async def _produce() -> bytes:
                if await asyncio.to_thread(self.blobs.exists, ref):
                    return await asyncio.to_thread(_render, self.blobs, self.image_probe, ref, spec)
                bundled = await self._bundled(key)
                if bundled is not None:
                    out = await asyncio.to_thread(_render_bytes, self.image_probe, bundled.data, spec)
                    self._bundled_rendered[slot] = out
                    return out
                return await asyncio.to_thread(_render, self.blobs, self.image_probe, ref, spec)

            task = asyncio.create_task(_produce())
            self._rendering[slot] = task

            def _forget(done: asyncio.Task[bytes]) -> None:
                if self._rendering.get(slot) is done:
                    del self._rendering[slot]

            task.add_done_callback(_forget)
        # A cancelled request must not cancel the encode that other requests are waiting for.
        return await asyncio.shield(task)

    async def public_redirect(self, key: str, spec: VariantSpec) -> str | None:
        """The public object URL to redirect a rendition request to, or None to serve bytes from the backend.

        Only a stored original can be delivered publicly: bundled images served before installation stay on the
        backend path. The rendition is built into the store once; later requests redirect without touching it.
        """
        store = self.blobs
        if not isinstance(store, PublicRenditions):
            return None
        url = store.public_url(BlobRef(key), spec.name)
        if url is None:
            return None
        slot = (key, spec.name)
        if slot not in self._public_ready:
            ref = BlobRef(key)
            if not await asyncio.to_thread(store.exists, ref):
                return None
            # Materialize the rendition into the bucket even when a local fallback answered the read, so the
            # public URL never points at an object only the backend can see. Identical bytes overwrite harmlessly.
            data = await self.render(key, spec)
            await asyncio.to_thread(store.put_derived, ref, spec.name, data, "image/webp")
            self._public_ready.add(slot)
        return url

    async def views(self, asset_ids: Iterable[str]) -> dict[str, ImageView]:
        """Describe the image assets among these ids, keyed by asset id."""
        assets = await self.media_assets.get_many([MediaAssetId(i) for i in set(asset_ids)])
        views = {asset.id: image_view(asset) for asset in assets}
        return {asset_id: view for asset_id, view in views.items() if view is not None}


__all__ = ["MediaImageService"]
