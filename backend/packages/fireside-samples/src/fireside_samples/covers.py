"""Read-only projection and digest lookup for bundled sample cover images."""

from __future__ import annotations

import hashlib
import logging
import threading

from fireside_media.policy import IMAGE_MIMES
from fireside_media.probes import BundledImage, ImageProbe
from fireside_media.variants import check_focus, check_stage_frame, image_view_of
from fireside_models.media import FaceFocus, ImageView, StageFrame
from fireside_samples.play import list_play_samples, load_sample_cover

logger = logging.getLogger(__name__)


class SampleCoverCatalog:
    """Prepare bundled sample cover images without mutating workspace blobs before installation."""

    def __init__(self, image_probe: ImageProbe) -> None:
        self._image_probe = image_probe
        self._lock = threading.Lock()
        self._by_raw: dict[tuple[str, str, FaceFocus | None, StageFrame | None], BundledImage] = {}
        self._by_key: dict[str, BundledImage] = {}

    def _prepare(self, name: str) -> BundledImage | None:
        try:
            cover = load_sample_cover(name)
        except Exception as exc:  # noqa: BLE001 - Skip malformed optional sample cover during read-only listing.
            logger.warning("bundled sample cover unavailable sample=%s: %s", name, exc)
            return None
        if cover is None:
            return None
        raw_digest = hashlib.sha256(cover.data).hexdigest()
        cache_key = (name, raw_digest, cover.focus, cover.stage_frame)
        with self._lock:
            cached = self._by_raw.get(cache_key)
            if cached is not None:
                return cached
        try:
            clean = self._image_probe.strip_metadata(cover.data)
            mime, width, height = self._image_probe.probe(clean)
            if mime not in IMAGE_MIMES:
                logger.warning("bundled sample cover unsupported mime sample=%s mime=%s", name, mime)
                return None
            if cover.focus is not None:
                check_focus(cover.focus, width, height)
            if cover.stage_frame is not None:
                check_stage_frame(cover.stage_frame, width, height)
        except Exception as exc:  # noqa: BLE001 - Skip unreadable sample cover rather than failing lobby load.
            logger.warning("bundled sample cover probe failed sample=%s: %s", name, exc)
            return None
        key = hashlib.sha256(clean).hexdigest()
        prepared = BundledImage(
            key=key, data=clean, width=width, height=height, focus=cover.focus, stage_frame=cover.stage_frame
        )
        with self._lock:
            self._by_raw[cache_key] = prepared
            self._by_key[key] = prepared
        return prepared

    def view_for_sample(self, name: str) -> ImageView | None:
        """Return an ImageView for a bundled sample's declared cover, or None when absent/invalid."""
        prepared = self._prepare(name)
        if prepared is None:
            return None
        return image_view_of(prepared.key, prepared.width, prepared.height, prepared.focus, prepared.stage_frame)

    def by_key(self, key: str) -> BundledImage | None:
        """Find a bundled sample cover by its stripped-original SHA-256 digest."""
        with self._lock:
            cached = self._by_key.get(key)
        if cached is not None:
            return cached
        for spec in list_play_samples():
            if not spec.cover_ref:
                continue
            prepared = self._prepare(spec.name)
            if prepared is not None and prepared.key == key:
                return prepared
        return None


__all__ = ["SampleCoverCatalog"]
