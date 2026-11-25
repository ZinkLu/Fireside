"""World-aware coordinator around fireside-docs body collaboration."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from fireside_docs.application import BodyEdit, DocumentBodyService
from fireside_docs.domain.document import DocumentNode, LinkCatalog, bind_document_links, document_from_markdown
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import EntityId, WorldId

from fireside_world.application.references import WorldReferenceService, build_link_catalog
from fireside_world.domain.model import Entity
from fireside_world.domain.modules import document_paths
from fireside_world.domain.ports import EntityRepository, WorldRepository
from fireside_world.domain.rules import RuleSnapshotRepository


class WorldBodyService(BaseService):
    docs: DocumentBodyService
    worlds: WorldRepository
    entities: EntityRepository
    references: WorldReferenceService
    rule_snapshots: RuleSnapshotRepository

    async def catalog_for(self, world_id: WorldId) -> LinkCatalog:
        world = await self.worlds.get(world_id)
        entities = await self.entities.directory(world_id)
        return build_link_catalog(entities, world.file_tree if world else ())

    async def state(self, entity_id: EntityId) -> bytes:
        return await self.docs.state(entity_id)

    async def apply(
        self,
        entity_id: EntityId,
        update: bytes,
        *,
        markdown_fallback: str | None = None,
        expected_frontiers: bytes | None = None,
    ) -> None:
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFound("document", entity_id)
        catalog = await self.catalog_for(entity.container_id)
        edit = await self.docs.apply(
            entity_id,
            update,
            catalog=catalog,
            markdown_fallback=entity.body_markdown if markdown_fallback is None else markdown_fallback,
            expected_frontiers=expected_frontiers,
        )
        if edit.added_targets:
            await self.references.resolve(entity.container_id, edit.added_targets)
        await self.rule_snapshots.refresh(entity.container_id)

    async def replace(
        self, entity: Entity, markdown: str, *, resolve_links: bool = True, bind_links: bool = False
    ) -> BodyEdit:
        catalog = await self.catalog_for(entity.container_id)
        if bind_links:
            world = await self.worlds.get(entity.container_id)
            folder = document_paths(world.file_tree).get(entity.id, ()) if world else ()
            tree = bind_document_links(document_from_markdown(markdown), catalog, current_folder=folder)
            edit = await self.docs.replace_document(entity.id, tree, catalog=catalog)
        else:
            edit = await self.docs.replace(entity.id, markdown, catalog=catalog)
        if resolve_links and edit.added_targets:
            await self.references.resolve(entity.container_id, edit.added_targets)
        return edit

    async def transform(
        self,
        entity_id: EntityId,
        fn: Callable[[DocumentNode], DocumentNode],
        *,
        catalog: LinkCatalog | None = None,
    ) -> BodyEdit:
        return await self.docs.transform(entity_id, fn, catalog=catalog)

    async def copy(
        self,
        source_id: EntityId,
        target_id: EntityId,
        *,
        remap_ids: Mapping[str, str] | None = None,
        catalog: LinkCatalog | None = None,
    ) -> BodyEdit:
        return await self.docs.copy(source_id, target_id, remap_ids=remap_ids, catalog=catalog)

    async def sync_container_links(self, world_id: WorldId) -> None:
        """Bind unresolved wikiReference nodes to entityIds and refresh disambiguated targets."""
        world = await self.worlds.get(world_id)
        if world is None:
            return
        entities = await self.entities.list(world_id)
        catalog = build_link_catalog(entities, world.file_tree)
        folders = document_paths(world.file_tree)
        for doc in entities:
            if doc.source and not doc.source.overridden:
                continue
            folder = folders.get(doc.id, ())
            await self.docs.transform(
                doc.id,
                lambda tree, f=folder: bind_document_links(tree, catalog, current_folder=f),
                catalog=catalog,
            )


__all__ = ["WorldBodyService"]
