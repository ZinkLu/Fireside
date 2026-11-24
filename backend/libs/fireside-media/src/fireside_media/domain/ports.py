"""Storage and media processing ports."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Protocol

from fireside_kernel.blobs import BlobReferenceRepository, BlobStore
from fireside_kernel.ids import MediaAssetId, WorldId
from fireside_kernel.paging import Page
from fireside_kernel.repositories import Repositories

from fireside_media.domain.asset import MediaAsset, References


class MediaAssetRepository(Protocol):
    async def add(self, a: MediaAsset) -> None: ...
    async def get(self, asset_id: MediaAssetId) -> MediaAsset | None: ...
    async def find_by_blob(self, world_id: WorldId | None, ref: str) -> MediaAsset | None: ...
    async def update_meta(
        self,
        asset_id: MediaAssetId,
        *,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] | None = None,
        role: str | None = None,
        status: str | None = None,
        license_note: str | None = None,
        clear: Sequence[str] = (),
    ) -> MediaAsset: ...
    async def delete(self, asset_id: MediaAssetId) -> None: ...
    async def references(self, asset_id: MediaAssetId) -> References: ...

    # Keep this method last so its name does not shadow list in type annotations.
    async def list(
        self,
        world_id: WorldId | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        q: str | None = None,
        ids: Iterable[MediaAssetId] | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Page[MediaAsset]: ...


class MediaRepos(Repositories, Protocol):
    """Repositories used by the media service."""

    @property
    def blob_references(self) -> BlobReferenceRepository: ...
    @property
    def media_assets(self) -> MediaAssetRepository: ...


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
    "MediaAssetRepository",
    "MediaRepos",
]
