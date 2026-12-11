"""Read and install avatar files through the media service."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore

from fireside_models.ids import MediaAssetId
from fireside_models.media import AvatarFile, MediaProvenanceKind
from fireside_store.repos.media import MediaAssetRepository

if TYPE_CHECKING:
    from fireside_media.service.assets import MediaAssetService

logger = logging.getLogger(__name__)


class MediaAvatarFiles(BaseService):
    media_assets: MediaAssetRepository
    blobs: BlobStore
    media_asset_service: MediaAssetService

    async def read(self, ref: str) -> AvatarFile | None:
        asset = await self.media_assets.get(MediaAssetId(ref))
        if asset is None:
            logger.warning("avatar asset missing ref=%s", ref)
            return None
        blob = BlobRef(asset.blob_ref)
        if not await asyncio.to_thread(self.blobs.exists, blob):
            logger.warning("avatar content missing ref=%s", ref)
            return None
        data = await asyncio.to_thread(self.blobs.read, blob)
        return AvatarFile(
            data=data,
            mime=asset.mime,
            name=asset.title,
            role=asset.role,
            focus=asset.focus,
            stage_frame=asset.stage_frame,
            license_note=asset.license_note,
        )

    async def save(self, file: AvatarFile, *, provenance: MediaProvenanceKind = "imported") -> str:
        result = await self.media_asset_service.upload_asset(
            world_id=None,
            data=file.data,
            filename=file.name,
            declared_mime=file.mime,
            role=file.role or "portrait",
            license_note=file.license_note,
            focus=file.focus,
            stage_frame=file.stage_frame,
            provenance_kind=provenance,
        )
        return result.asset.id


__all__ = ["MediaAvatarFiles"]
