"""SQLite storage for collaborative Loro document snapshots and incremental delta logs."""

from __future__ import annotations

from fireside_docs.collaboration import initial_body_state
from fireside_kernel.errors import ValidationError
from sqlalchemy import delete, func, insert, select, update

from fireside.store.entities.world import DocumentBodyUpdateEntity, EntityEntity
from fireside.store.orm.repository import BaseRepository
from fireside.store.repos.world import SqlEntityRepository
from fireside_models.ids import EntityId
from fireside_models.world import StoredBody


class SqlDocumentBodyRepository(BaseRepository):
    def __init__(self, entities: SqlEntityRepository) -> None:
        self._entities = entities

    async def load_body(self, entity_id: EntityId) -> StoredBody | None:
        row = (
            await self._execute(
                select(EntityEntity.body_loro, EntityEntity.source_snapshot_id, EntityEntity.overridden).where(
                    EntityEntity.id == entity_id
                )
            )
        ).one_or_none()
        if row is None:
            return None
        snapshot, source, overridden = row
        if source and not overridden and not snapshot:
            entity = await self._entities.get(entity_id)
            return StoredBody(snapshot=initial_body_state(entity.body_markdown) if entity else b"")
        updates = (
            await self._execute(
                select(DocumentBodyUpdateEntity.update_blob)
                .where(DocumentBodyUpdateEntity.entity_id == entity_id)
                .order_by(DocumentBodyUpdateEntity.id.asc())
            )
        ).scalars()
        return StoredBody(snapshot=snapshot, updates=tuple(updates))

    async def append_update(self, entity_id: EntityId, update_blob: bytes, markdown: str) -> int:
        doc = await self._entities.get(entity_id)
        if doc is None:
            raise ValidationError("Unknown document")
        if doc.source and not doc.source.overridden:
            if doc.body_markdown != markdown:
                await self._entities.save(
                    doc.model_copy(update={"source": doc.source.model_copy(update={"overridden": True})})
                )
            else:
                return 0
        await self._execute(insert(DocumentBodyUpdateEntity).values(entity_id=entity_id, update_blob=update_blob))
        await self._execute(update(EntityEntity).where(EntityEntity.id == entity_id).values(body_markdown=markdown))
        count = (
            await self._execute(
                select(func.count())
                .select_from(DocumentBodyUpdateEntity)
                .where(DocumentBodyUpdateEntity.entity_id == entity_id)
            )
        ).scalar_one()
        return count

    async def save_snapshot(self, entity_id: EntityId, snapshot: bytes, markdown: str) -> None:
        doc = await self._entities.get(entity_id)
        if doc is None:
            raise ValidationError("Unknown document")
        if doc.source and not doc.source.overridden:
            if doc.body_markdown != markdown:
                await self._entities.save(
                    doc.model_copy(update={"source": doc.source.model_copy(update={"overridden": True})})
                )
            else:
                markdown = ""
        await self._execute(
            update(EntityEntity).where(EntityEntity.id == entity_id).values(body_loro=snapshot, body_markdown=markdown)
        )
        await self._execute(delete(DocumentBodyUpdateEntity).where(DocumentBodyUpdateEntity.entity_id == entity_id))


__all__ = ["SqlDocumentBodyRepository"]
