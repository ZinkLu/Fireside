"""Read all blob digests referenced by persistent media records."""

from sqlalchemy import select

from fireside_store.entities.media import MediaAssetEntity
from fireside_store.orm.repository import BaseRepository


class SqlBlobReferenceRepository(BaseRepository):
    async def live_refs(self) -> tuple[str, ...]:
        rows = await self._execute(select(MediaAssetEntity.blob_ref).distinct())
        return tuple(rows.scalars())
