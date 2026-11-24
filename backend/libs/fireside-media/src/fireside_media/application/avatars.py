"""Read and install avatar files through the media service."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.ids import MediaAssetId
from fireside_world.domain.ports import AvatarFile

from fireside_media.domain.ports import MediaAssetRepository

if TYPE_CHECKING:
    from fireside_media.application.assets import MediaAssetService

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
        return AvatarFile(data=data, mime=asset.mime, name=asset.title)

    async def save(self, file: AvatarFile) -> str:
        result = await self.media_asset_service.upload_asset(
            world_id=None, data=file.data, filename=file.name, declared_mime=file.mime, role="portrait"
        )
        return result.asset.id


__all__ = ["MediaAvatarFiles"]
