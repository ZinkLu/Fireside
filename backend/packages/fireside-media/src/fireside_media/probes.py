"""Storage and media processing ports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from fireside_kernel.blobs import BlobStore

from fireside_models.media import FaceFocus, StageFrame


@dataclass(frozen=True, kw_only=True)
class BundledImage:
    """Read-only image shipped with bundled content, served before installation."""

    key: str
    data: bytes
    width: int
    height: int
    focus: FaceFocus | None = None
    stage_frame: StageFrame | None = None


class BundledImages(Protocol):
    """Read-only lookup of bundled images by their stripped-original SHA-256 digest."""

    def by_key(self, key: str) -> BundledImage | None: ...


class ImageProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int, int]: ...  # (mime, w, h)
    def thumbnail(
        self,
        data: bytes,
        max_px: int,
        *,
        box: tuple[int, int, int, int] | None = ...,
        quality: int = ...,
        method: int = ...,
    ) -> tuple[bytes, str]: ...  # WebP bytes and their MIME type; box is (left, top, right, bottom).
    def strip_metadata(self, data: bytes) -> bytes: ...


class AudioProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int | None]: ...  # (mime, duration_ms)


__all__ = [
    "AudioProbe",
    "BlobStore",
    "BundledImage",
    "BundledImages",
    "ImageProbe",
]
