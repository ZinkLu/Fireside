from __future__ import annotations

import builtins
import json
import logging
import re
from collections.abc import Sequence

from fireside_docs.collaboration import initial_body_state
from sqlalchemy import Select, and_, delete, func, insert, select, update

from fireside_models.document_index import SnapshotRef
from fireside_models.events import BodyReset, ContainerRemoved, DocumentRemoved
from fireside_models.ids import EntityId, WorldId
from fireside_models.world import (
    DocumentDirectoryEntry,
    DocumentSearchHit,
    DocumentSource,
    Entity,
    LibraryEntry,
    World,
    WorldKind,
    WorldSnapshot,
    WorldStats,
)
from fireside_store import document_fts
from fireside_store.entities.world import (
    DocumentBodyUpdateEntity,
    EntityEntity,
    SourceDocumentEntity,
    WorldEntity,
    WorldSnapshotEntity,
)
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import collect_event, in_transaction
from fireside_store.repos.document_index import DocumentIndexRepository

logger = logging.getLogger(__name__)


def _announce(event: BodyReset | DocumentRemoved | ContainerRemoved) -> None:
    """Report a destructive body change after commit; open collaboration rooms depend on hearing it."""
    if in_transaction():
        collect_event(event)


#: Above this many hits a search loads every document row of its snapshots instead of naming each one.
_NAMED_ROWS = 500


class WorldRepository(BaseEntityRepository[WorldEntity]):
    def __init__(self, index: DocumentIndexRepository) -> None:
        self._index = index

    async def get(self, world_id: WorldId) -> World | None:
        row = (
            await self._execute(
                select(WorldEntity).where(WorldEntity.id == world_id).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def add(self, world: World) -> None:
        await self._add_entity(WorldEntity.from_domain(world))

    async def save(self, world: World) -> None:
        await self._execute(
            update(WorldEntity)
            .where(WorldEntity.id == world.id)
            .values(
                name=world.name,
                rules=world.rules,
                description=world.description,
                license_note=world.license_note,
                origin_kind=world.origin.kind,
                origin_source_ref=world.origin.source_ref,
                file_tree=tuple(world.file_tree),
                updated_at=world.updated_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def stats(self, world_id: WorldId) -> WorldStats:
        characters = (
            select(func.count())
            .select_from(EntityEntity)
            .where(EntityEntity.container_id == world_id, EntityEntity.doc_type == "character")
            .scalar_subquery()
        )
        entities = (
            select(func.count())
            .select_from(EntityEntity)
            .where(EntityEntity.container_id == world_id)
            .scalar_subquery()
        )
        row = (await self._execute(select(characters, entities))).one()
        return WorldStats(characters=row[0], entities=row[1])

    async def save_snapshot(self, snapshot: WorldSnapshot) -> None:
        """Store a snapshot once under its content key and index its documents in the same write."""
        key = snapshot.binding.snapshot_id
        if await self._session.get(WorldSnapshotEntity, key) is not None:
            return
        await self._execute(insert(WorldSnapshotEntity).values(id=key, edition=snapshot.edition))
        if snapshot.documents:
            await self._execute(
                insert(SourceDocumentEntity),
                [{"snapshot_id": key, "document_id": doc.id, "document": doc} for doc in snapshot.documents],
            )
        await self._index.index_snapshot(
            SnapshotRef(kind="world", id=key),
            document_fts.world_documents(key, snapshot.edition, snapshot.documents),
        )

    async def snapshot(self, snapshot_id: str) -> WorldSnapshot | None:
        row = await self._session.get(WorldSnapshotEntity, snapshot_id)
        if row is None:
            return None
        docs = await self._execute(
            select(SourceDocumentEntity.document)
            .where(SourceDocumentEntity.snapshot_id == snapshot_id)
            .order_by(SourceDocumentEntity.document_id)
        )
        return WorldSnapshot(edition=row.edition, documents=tuple(docs.scalars()))

    async def source_document(self, snapshot_id: str, document_id: EntityId) -> Entity | None:
        row = await self._session.get(SourceDocumentEntity, (snapshot_id, document_id))
        # Layouts may only be read through the projection cascade or a complete archive.
        return row.document if row and row.document.doc_type != "table_ui" else None

    async def table_uis(self, ids: Sequence[str]) -> dict[str, Entity]:
        if not ids:
            return {}
        source = SourceDocumentEntity
        rows = await self._execute(
            select(source.snapshot_id, source.document).where(
                source.snapshot_id.in_(ids), func.json_extract(source.document, "$.doc_type") == "table_ui"
            )
        )
        return dict(rows.all())

    async def source_doc_types(self, ids: Sequence[str]) -> builtins.list[str]:
        """The document types that occur in these world snapshots, in alphabetical order."""
        if not ids:
            return []
        doc_type = func.json_extract(SourceDocumentEntity.document, "$.doc_type")
        rows = await self._execute(
            select(doc_type)
            .where(SourceDocumentEntity.snapshot_id.in_(ids), doc_type != "table_ui")
            .distinct()
            .order_by(doc_type)
        )
        return list(rows.scalars())

    async def search_sources(
        self, ids: Sequence[str], query: str, limit: int | None = None
    ) -> builtins.list[LibraryEntry]:
        """The documents of these world snapshots: all of them by name, or those a query finds, best first."""
        if not ids:
            return []
        doc = SourceDocumentEntity.document
        name = func.json_extract(doc, "$.name")
        statement = (
            select(
                SourceDocumentEntity.snapshot_id,
                SourceDocumentEntity.document_id,
                name,
                func.json_extract(doc, "$.doc_type"),
                func.json_extract(doc, "$.aliases"),
                func.json_extract(WorldSnapshotEntity.edition, "$.name"),
            )
            .join(WorldSnapshotEntity, WorldSnapshotEntity.id == SourceDocumentEntity.snapshot_id)
            .where(SourceDocumentEntity.snapshot_id.in_(ids), func.json_extract(doc, "$.doc_type") != "table_ui")
        )
        if query.strip():
            found = await self._index.search(
                [SnapshotRef(kind="world", id=snapshot_id) for snapshot_id in ids], query, limit=limit
            )
            rank = {(hit.snapshot.id, hit.key): place for place, hit in enumerate(found.hits)}
            if not rank:
                return []
            if len(rank) <= _NAMED_ROWS:
                statement = statement.where(SourceDocumentEntity.document_id.in_({key for _, key in rank}))
            rows = [row for row in (await self._execute(statement)).all() if (row[0], row[1]) in rank]
            rows.sort(key=lambda row: rank[row[0], row[1]])
        else:
            rows = (await self._execute(statement.order_by(name, SourceDocumentEntity.snapshot_id).limit(limit))).all()
        return [
            LibraryEntry(
                snapshot_id=sid,
                document_id=eid,
                name=n,
                doc_type=t,
                aliases=tuple(json.loads(a)),
                world_name=world_name,
            )
            for sid, eid, n, t, a, world_name in rows
        ]

    async def delete(self, world_id: WorldId) -> None:
        await self._execute(delete(WorldEntity).where(WorldEntity.id == world_id))
        # The documents go with their container; open collaboration rooms must learn that.
        _announce(ContainerRemoved(world_id=world_id))
        logger.info("world %s deleted", world_id)

    async def list(self, kind: WorldKind = "world") -> Sequence[World]:
        rows = await self._execute(
            select(WorldEntity)
            .where(WorldEntity.kind == kind)
            .order_by(WorldEntity.created_at.desc(), WorldEntity.id.desc())
        )
        return tuple(e.to_domain() for e in rows.scalars())


class EntityRepository(BaseEntityRepository[EntityEntity]):
    def _documents(self) -> Select[EntityEntity, Entity]:
        return (
            select(EntityEntity, SourceDocumentEntity.document)
            .outerjoin(
                SourceDocumentEntity,
                and_(
                    EntityEntity.source_snapshot_id == SourceDocumentEntity.snapshot_id,
                    EntityEntity.source_document_id == SourceDocumentEntity.document_id,
                    EntityEntity.overridden.is_(False),
                ),
            )
            .execution_options(populate_existing=True)
        )

    async def get(self, entity_id: EntityId) -> Entity | None:
        row = (await self._execute(self._documents().where(EntityEntity.id == entity_id))).one_or_none()
        return row[0].to_domain(row[1]) if row else None

    async def add(self, entity: Entity) -> None:
        if entity.source and not entity.source.overridden:
            entity = entity.model_copy(
                update={"summary": "", "attributes": {}, "avatar_ref": None, "body_markdown": ""}
            )
        await self._add_entity(EntityEntity.from_domain(entity))

    async def add_public_documents(self, documents: Sequence[Entity]) -> None:
        if documents:
            await self._execute(
                insert(EntityEntity),
                [
                    {
                        "id": doc.id,
                        "container_id": doc.container_id,
                        "name": doc.name,
                        "doc_type": doc.doc_type,
                        "aliases": doc.aliases,
                        "summary": doc.summary,
                        "attributes": doc.attributes,
                        "meta": doc.meta or None,
                        "avatar_ref": doc.avatar_ref,
                        "body_markdown": doc.body_markdown,
                        "body_loro": initial_body_state(doc.body_markdown),
                    }
                    for doc in documents
                ],
            )

    async def save(self, entity: Entity) -> None:
        source = entity.source
        values: dict[str, object] = {
            "name": entity.name,
            "doc_type": entity.doc_type,
            "aliases": entity.aliases,
            "summary": entity.summary,
            "avatar_ref": entity.avatar_ref,
            "attributes": entity.attributes,
            # Metadata without a single set field carries nothing to store.
            "meta": entity.meta or None,
        }
        if source:
            previous = await self.get(entity.id)
            if source.overridden and previous and previous.source and not previous.source.overridden:
                values.update(
                    body_loro=initial_body_state(previous.body_markdown),
                    body_markdown=previous.body_markdown,
                )
            if not source.overridden:
                values.update(summary="", attributes={}, avatar_ref=None, body_markdown="", body_loro=b"")
                await self._execute(
                    delete(DocumentBodyUpdateEntity).where(DocumentBodyUpdateEntity.entity_id == entity.id)
                )
                if previous and previous.source and previous.source.overridden:
                    # The rewrite's history is gone: the body restarts from the world original's seed.
                    _announce(BodyReset(entity_id=entity.id))
            values.update(
                overridden=source.overridden,
                source_snapshot_id=source.snapshot_id,
                source_document_id=source.document_id,
            )
        else:
            values.update(overridden=False, source_snapshot_id=None, source_document_id=None)
        await self._execute(update(EntityEntity).where(EntityEntity.id == entity.id).values(**values))

    async def list(self, world_id: WorldId) -> Sequence[Entity]:
        rows = await self._execute(
            self._documents().where(EntityEntity.container_id == world_id).order_by(EntityEntity.name)
        )
        return tuple(row.to_domain(original) for row, original in rows)

    async def directory(self, world_id: WorldId, *, attributes_first: bool = False) -> Sequence[DocumentDirectoryEntry]:
        e = EntityEntity
        original = SourceDocumentEntity.document
        columns = (
            e.id,
            e.name,
            e.doc_type,
            e.aliases,
            e.source_snapshot_id,
            e.source_document_id,
            e.overridden,
            e.meta,
            # A pinned reference shows the avatar of its source until the author overrides the document.
            func.coalesce(func.json_extract(original, "$.avatar_ref"), e.avatar_ref, type_=e.avatar_ref.type),
        )
        statement = self._documents().with_only_columns(*columns)
        if attributes_first:
            # The rule sandbox starts with an example that has attributes, so that picker sorts them first.
            attributes = func.coalesce(
                func.json_extract(original, "$.attributes"), e.attributes, type_=e.attributes.type
            )
            statement = statement.order_by((attributes != {}).desc())
        rows = await self._execute(statement.where(e.container_id == world_id).order_by(e.name, e.id))
        return [
            DocumentDirectoryEntry(
                id=eid,
                name=name,
                doc_type=kind,
                aliases=aliases,
                source=DocumentSource(snapshot_id=sid, document_id=did, overridden=overridden) if sid and did else None,
                avatar_ref=avatar,
                meta=meta,
            )
            for eid, name, kind, aliases, sid, did, overridden, meta, avatar in rows
        ]

    async def search_text(self, world_id: WorldId, query: str) -> Sequence[DocumentSearchHit]:
        needle = query.strip().lower()
        if not needle:
            return []
        original = SourceDocumentEntity.document
        e = EntityEntity
        statement = (
            self._documents()
            .with_only_columns(
                e.id,
                e.name,
                func.coalesce(func.json_extract(original, "$.attributes"), e.attributes, type_=e.attributes.type),
                func.coalesce(func.json_extract(original, "$.body_markdown"), e.body_markdown),
            )
            .where(e.container_id == world_id)
            .order_by(e.name, e.id)
        )
        # The palette matches across Markdown emphasis and line breaks. Stream the effective
        # projections in batches and retain only the matching snippets.
        rows = await self._session.stream(statement.execution_options(yield_per=32))
        hits: list[DocumentSearchHit] = []
        try:
            async for eid, name, attrs, body in rows:
                if needle in name.lower():
                    continue  # Names are already in the directory.
                fields = [
                    f"{k} {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
                    for k, v in attrs.items()
                ]
                plain = " ".join(re.sub(r"[#*>`]", "", " ".join([*fields, body])).split())
                at = plain.lower().find(needle)
                if at >= 0:
                    start = max(0, at - 14)
                    end = at + min(100, len(needle)) + 26
                    excerpt = ("…" if start else "") + plain[start:end] + ("…" if end < len(plain) else "")
                    hits.append(DocumentSearchHit(id=eid, excerpt=excerpt))
        finally:
            await rows.close()
        return hits

    async def delete(self, entity_id: EntityId) -> None:
        if await self._delete_by_id(entity_id):
            _announce(DocumentRemoved(entity_id=entity_id))
