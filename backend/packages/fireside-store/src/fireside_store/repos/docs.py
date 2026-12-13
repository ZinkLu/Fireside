"""SQLite storage for collaborative Loro document snapshots and incremental delta logs."""

from __future__ import annotations

from collections.abc import Sequence

from fireside_docs.collaboration import initial_body_state
from fireside_docs.table_ui import validate_xml
from fireside_kernel.errors import NotFound, ValidationError
from sqlalchemy import delete, func, insert, select, update

from fireside_models.ids import EntityId
from fireside_models.world import Entity, StoredBody, TableUiMeta
from fireside_store.entities.world import DocumentBodyUpdateEntity, EntityEntity
from fireside_store.orm.repository import BaseRepository
from fireside_store.repos.world import EntityRepository


class DocumentBodyRepository(BaseRepository):
    """The `documents.body_loro` snapshot, the `document_body_updates` log and the `body_markdown` projection.

    Update rows take AUTOINCREMENT ids, so a row committed later always has a higher id than every row an earlier
    read could see. Compaction relies on that: it deletes only the rows up to the watermark its snapshot covers.
    """

    def __init__(self, entities: EntityRepository) -> None:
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
        rows = (
            await self._execute(
                select(DocumentBodyUpdateEntity.id, DocumentBodyUpdateEntity.update_blob)
                .where(DocumentBodyUpdateEntity.entity_id == entity_id)
                .order_by(DocumentBodyUpdateEntity.id.asc())
            )
        ).all()
        return StoredBody(
            snapshot=snapshot,
            updates=tuple(blob for _, blob in rows),
            through_id=max((row_id for row_id, _ in rows), default=0),
        )

    async def _mark_overridden_if_changed(self, doc: Entity, markdown: str) -> bool:
        """A pristine module reference becomes a module rewrite once its text changes.

        Return False when the reference is pristine and the text is unchanged, so nothing needs storing.
        """
        if doc.doc_type == "table_ui":
            validate_xml(markdown, doc.meta.assets if isinstance(doc.meta, TableUiMeta) else {})
        if not doc.source or doc.source.overridden:
            return True
        if doc.body_markdown == markdown:
            return False
        await self._entities.save(doc.model_copy(update={"source": doc.source.model_copy(update={"overridden": True})}))
        return True

    async def append_update(self, entity_id: EntityId, update_blob: bytes, markdown: str) -> None:
        """Append a server-side edit together with its projection, inside the caller's transaction."""
        doc = await self._entities.get(entity_id)
        if doc is None:
            raise ValidationError("Unknown document")
        if not await self._mark_overridden_if_changed(doc, markdown):
            return
        await self._execute(insert(DocumentBodyUpdateEntity).values(entity_id=entity_id, update_blob=update_blob))
        await self._execute(update(EntityEntity).where(EntityEntity.id == entity_id).values(body_markdown=markdown))

    async def insert_update(
        self, entity_id: EntityId, update_blob: bytes, *, markdown: str | None = None
    ) -> int | None:
        """Append one collaborative update and return its row id.

        The projection is not touched, except for a pristine module reference: `markdown` is then its projected
        text, which decides whether the reference becomes a rewrite (`None` is returned when the text is unchanged
        and nothing is stored). Raise NotFound when the document no longer exists.
        """
        if markdown is not None:
            doc = await self._entities.get(entity_id)
            if doc is None:
                raise NotFound("document", entity_id)
            if not await self._mark_overridden_if_changed(doc, markdown):
                return None
            await self._execute(update(EntityEntity).where(EntityEntity.id == entity_id).values(body_markdown=markdown))
        elif (await self._execute(select(EntityEntity.id).where(EntityEntity.id == entity_id))).first() is None:
            raise NotFound("document", entity_id)
        result = await self._execute(
            insert(DocumentBodyUpdateEntity)
            .values(entity_id=entity_id, update_blob=update_blob)
            .returning(DocumentBodyUpdateEntity.id)
        )
        return result.scalar_one()

    async def updates_after(self, entity_id: EntityId, after_id: int) -> Sequence[tuple[int, bytes]]:
        rows = await self._execute(
            select(DocumentBodyUpdateEntity.id, DocumentBodyUpdateEntity.update_blob)
            .where(DocumentBodyUpdateEntity.entity_id == entity_id, DocumentBodyUpdateEntity.id > after_id)
            .order_by(DocumentBodyUpdateEntity.id.asc())
        )
        return tuple((row_id, blob) for row_id, blob in rows.all())

    async def save_snapshot(self, entity_id: EntityId, snapshot: bytes, markdown: str) -> None:
        """Seed or replace a body inside the caller's transaction, which has read every update row it replaces."""
        doc = await self._entities.get(entity_id)
        if doc is None:
            raise ValidationError("Unknown document")
        if doc.doc_type == "table_ui":
            validate_xml(markdown, doc.meta.assets if isinstance(doc.meta, TableUiMeta) else {})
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

    async def compact(self, entity_id: EntityId, snapshot: bytes, markdown: str, *, through_id: int) -> bool:
        """Store a snapshot covering every update row up to `through_id` and delete exactly those rows.

        Rows above the watermark, committed after the snapshot was taken, survive. Return False if the document
        no longer exists.
        """
        doc = await self._entities.get(entity_id)
        if doc is None:
            return False
        if doc.doc_type == "table_ui":
            validate_xml(markdown, doc.meta.assets if isinstance(doc.meta, TableUiMeta) else {})
        if doc.source and not doc.source.overridden:
            # A pristine reference keeps no body of its own; its text is the world original's.
            return True
        await self._execute(
            update(EntityEntity).where(EntityEntity.id == entity_id).values(body_loro=snapshot, body_markdown=markdown)
        )
        await self._execute(
            delete(DocumentBodyUpdateEntity).where(
                DocumentBodyUpdateEntity.entity_id == entity_id, DocumentBodyUpdateEntity.id <= through_id
            )
        )
        return True

    async def project(self, entity_id: EntityId, markdown: str) -> bool:
        """Store the Markdown projection of a body. Return False if the document no longer exists."""
        doc = await self._entities.get(entity_id)
        if doc is None:
            return False
        if doc.doc_type == "table_ui":
            validate_xml(markdown, doc.meta.assets if isinstance(doc.meta, TableUiMeta) else {})
        if doc.source and not doc.source.overridden:
            return True
        await self._execute(update(EntityEntity).where(EntityEntity.id == entity_id).values(body_markdown=markdown))
        return True

    async def residual_entities(self) -> Sequence[EntityId]:
        """Documents with uncompacted update rows, such as those left mid-debounce by an unclean shutdown."""
        rows = await self._execute(
            select(DocumentBodyUpdateEntity.entity_id).distinct().order_by(DocumentBodyUpdateEntity.entity_id)
        )
        return tuple(EntityId(entity_id) for entity_id in rows.scalars())

    async def backlog(self, *, min_updates: int, min_bytes: int) -> Sequence[EntityId]:
        """Documents whose update log reached a compaction threshold."""
        count = func.count(DocumentBodyUpdateEntity.id)
        size = func.sum(func.length(DocumentBodyUpdateEntity.update_blob))
        rows = await self._execute(
            select(DocumentBodyUpdateEntity.entity_id)
            .group_by(DocumentBodyUpdateEntity.entity_id)
            .having((count >= min_updates) | (size >= min_bytes))
            .order_by(DocumentBodyUpdateEntity.entity_id)
        )
        return tuple(EntityId(entity_id) for entity_id in rows.scalars())


__all__ = ["DocumentBodyRepository"]
