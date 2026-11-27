"""Collaborative document body reads, incremental updates, compaction and replacements."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fireside_docs.collaboration import (
    apply_update,
    export_snapshot,
    export_updates,
    initial_body_state,
    open_body,
    project,
    read_document,
    write_document,
)
from fireside_docs.document import (
    DocumentNode,
    LinkCatalog,
    document_from_markdown,
    document_markdown,
    remap_document_entity_ids,
)
from fireside_docs.wiki_grammar import targets
from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed
from fireside_kernel.events import EventCollector

from fireside.store.repos.docs import SqlDocumentBodyRepository
from fireside_models.events import BodyChanged
from fireside_models.ids import EntityId

COMPACT_THRESHOLD = 64


@dataclass(frozen=True, kw_only=True)
class BodyEdit:
    previous: str
    markdown: str
    added_targets: frozenset[str]


class DocumentBodyService(BaseService):
    document_bodies: SqlDocumentBodyRepository
    events: EventCollector

    async def state(self, entity_id: EntityId) -> bytes:
        stored = await self.document_bodies.load_body(entity_id)
        if stored is None:
            raise NotFound("document", entity_id)
        if stored.snapshot and not stored.updates:
            return stored.snapshot
        if not stored.snapshot and not stored.updates:
            return initial_body_state("")
        return export_snapshot(open_body(stored.snapshot, stored.updates))

    async def read(self, entity_id: EntityId) -> DocumentNode:
        stored = await self.document_bodies.load_body(entity_id)
        if stored is None:
            raise NotFound("document", entity_id)
        return read_document(open_body(stored.snapshot, stored.updates))

    async def apply(
        self,
        entity_id: EntityId,
        update: bytes,
        *,
        catalog: LinkCatalog | None = None,
        markdown_fallback: str | None = None,
        expected_frontiers: bytes | None = None,
    ) -> BodyEdit:
        stored = await self.document_bodies.load_body(entity_id)
        if stored is None:
            raise NotFound("document", entity_id)
        if not stored.snapshot and not stored.updates:
            doc = open_body()
            if markdown_fallback:
                doc.peer_id = 1
                write_document(doc, document_from_markdown(markdown_fallback))
            if expected_frontiers is not None and doc.oplog_frontiers.encode() != expected_frontiers:
                raise PreconditionFailed(
                    ErrorCode.E_AUTHORING_CONFLICT, "The document changed while merging. Retry applying the proposal."
                )
            previous = document_markdown(read_document(doc), catalog=catalog) if catalog else project(doc)
            apply_update(doc, update)
            markdown = document_markdown(read_document(doc), catalog=catalog) if catalog else project(doc)
            full_snapshot = export_snapshot(doc)
            await self.document_bodies.save_snapshot(entity_id, full_snapshot, markdown)
            self.events.collect(BodyChanged(entity_id=entity_id, update=full_snapshot))
            return BodyEdit(
                previous=previous,
                markdown=markdown,
                added_targets=frozenset(targets(markdown)) - frozenset(targets(previous)),
            )
        doc = open_body(stored.snapshot, stored.updates)
        if expected_frontiers is not None and doc.oplog_frontiers.encode() != expected_frontiers:
            raise PreconditionFailed(
                ErrorCode.E_AUTHORING_CONFLICT, "The document changed while merging. Retry applying the proposal."
            )
        previous = document_markdown(read_document(doc), catalog=catalog) if catalog else project(doc)
        apply_update(doc, update)
        markdown = document_markdown(read_document(doc), catalog=catalog) if catalog else project(doc)
        pending = await self.document_bodies.append_update(entity_id, update, markdown)
        if pending >= COMPACT_THRESHOLD:
            await self.document_bodies.save_snapshot(entity_id, export_snapshot(doc), markdown)
        self.events.collect(BodyChanged(entity_id=entity_id, update=update))
        return BodyEdit(
            previous=previous,
            markdown=markdown,
            added_targets=frozenset(targets(markdown)) - frozenset(targets(previous)),
        )

    async def replace(self, entity_id: EntityId, markdown: str, *, catalog: LinkCatalog | None = None) -> BodyEdit:
        return await self.replace_document(entity_id, document_from_markdown(markdown), catalog=catalog)

    async def replace_document(
        self, entity_id: EntityId, target_tree: DocumentNode, *, catalog: LinkCatalog | None = None
    ) -> BodyEdit:
        stored = await self.document_bodies.load_body(entity_id)
        if stored is None:
            raise NotFound("document", entity_id)
        canonical = document_markdown(target_tree, catalog=catalog)

        if not stored.snapshot and not stored.updates:
            seed_doc = open_body()
            seed_doc.peer_id = 1
            write_document(seed_doc, target_tree)
            await self.document_bodies.save_snapshot(entity_id, export_snapshot(seed_doc), canonical)
            return BodyEdit(previous="", markdown=canonical, added_targets=frozenset(targets(canonical)))

        doc = open_body(stored.snapshot, stored.updates)
        previous_tree = read_document(doc)
        previous = document_markdown(previous_tree, catalog=catalog)
        if previous == canonical and previous_tree == target_tree:
            return BodyEdit(previous=previous, markdown=canonical, added_targets=frozenset())

        before = doc.oplog_vv
        write_document(doc, target_tree)
        projected = document_markdown(read_document(doc), catalog=catalog)
        delta = export_updates(doc, before)
        pending = await self.document_bodies.append_update(entity_id, delta, projected)
        if pending >= COMPACT_THRESHOLD:
            await self.document_bodies.save_snapshot(entity_id, export_snapshot(doc), projected)
        self.events.collect(BodyChanged(entity_id=entity_id, update=delta))
        return BodyEdit(
            previous=previous,
            markdown=projected,
            added_targets=frozenset(targets(projected)) - frozenset(targets(previous)),
        )

    async def transform(
        self,
        entity_id: EntityId,
        fn: Callable[[DocumentNode], DocumentNode],
        *,
        catalog: LinkCatalog | None = None,
    ) -> BodyEdit:
        stored = await self.document_bodies.load_body(entity_id)
        if stored is None:
            raise NotFound("document", entity_id)
        doc = open_body(stored.snapshot, stored.updates)
        current_tree = read_document(doc)
        next_tree = fn(current_tree)
        if next_tree == current_tree:
            projected = document_markdown(current_tree, catalog=catalog)
            return BodyEdit(previous=projected, markdown=projected, added_targets=frozenset())
        return await self.replace_document(entity_id, next_tree, catalog=catalog)

    async def copy(
        self,
        source_id: EntityId,
        target_id: EntityId,
        *,
        remap_ids: Mapping[str, str] | None = None,
        catalog: LinkCatalog | None = None,
    ) -> BodyEdit:
        tree = await self.read(source_id)
        if remap_ids:
            tree = remap_document_entity_ids(tree, remap_ids)
        return await self.replace_document(target_id, tree, catalog=catalog)


__all__ = ["COMPACT_THRESHOLD", "BodyEdit", "DocumentBodyService"]
