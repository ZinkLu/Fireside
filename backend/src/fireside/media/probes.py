"""Storage and media processing ports."""

from __future__ import annotations

from typing import Protocol

from fireside_kernel.blobs import BlobStore


class ImageProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int, int]: ...  # (mime, w, h)
    def thumbnail(self, data: bytes, max_px: int) -> tuple[bytes, str]: ...
    def strip_metadata(self, data: bytes) -> bytes: ...


class AudioProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int | None]: ...  # (mime, duration_ms)


__all__ = [
    "AudioProbe",
    "BlobStore",
    "ImageProbe",
]
