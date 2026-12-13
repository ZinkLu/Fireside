"""World editing and forking."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.text import normalize_name

from fireside_authoring.copy import WorldCopy, copy_world_content, remap_file_tree
from fireside_authoring.service.references import build_link_catalog
from fireside_authoring.table_ui import validate_cards
from fireside_models.ids import WorldId, new_world_id
from fireside_models.rule import check_rule_id
from fireside_models.world import (
    Entity,
    Origin,
    TableUiMeta,
    TreeNode,
    World,
    WorldEdition,
    WorldKind,
    WorldSnapshot,
    WorldSource,
)
from fireside_store.repos.media import MediaAssetRepository
from fireside_store.repos.rules import RuleRepository
from fireside_store.repos.world import EntityRepository, WorldRepository

if TYPE_CHECKING:
    from fireside_authoring.service.bodies import WorldBodyService

logger = logging.getLogger(__name__)


class WorldService(BaseService):
    rule_snapshots: RuleRepository
    bodies: WorldBodyService
    media_references: MediaAssetRepository
    clock: Clock
    entities: EntityRepository
    worlds: WorldRepository

    async def get_world(self, world_id: WorldId) -> World:
        world = await self.worlds.get(world_id)
        if world is None:
            raise NotFound("world", world_id)
        return world

    async def create_world(
        self,
        *,
        name: str,
        description: str = "",
        kind: WorldKind = "world",
        rules: str = "",
        origin: Origin | None = None,
        license_note: str | None = None,
    ) -> World:
        if not name.strip():
            raise ValidationError("World name is required")
        if rules:
            check_rule_id(rules)
            if kind == "rule" or await self.rule_snapshots.rule(rules) is None:
                raise ValidationError("Invalid binding to a rule")
        now = self.clock.now()
        world = World(
            id=new_world_id(),
            name=name.strip(),
            description=description,
            kind=kind,
            rules=rules,
            origin=origin or Origin(),
            license_note=license_note,
            created_at=now,
            updated_at=now,
        )
        await self.worlds.add(world)
        logger.info("world created id=%s name=%r kind=%s origin=%s", world.id, world.name, kind, world.origin.kind)
        return world

    async def update_world(
        self,
        world_id: WorldId,
        *,
        name: str | None = None,
        description: str | None = None,
        rules: str | None = None,
        license_note: str | None = None,
        file_tree: tuple[TreeNode, ...] | None = None,
    ) -> World:
        world = await self.get_world(world_id)
        if name is not None and not name.strip():
            raise ValidationError("World name is required")
        if rules:
            check_rule_id(rules)
            if world.kind != "world" or await self.rule_snapshots.rule(rules) is None:
                raise ValidationError("Invalid binding to a rule")
        if file_tree is not None:
            docs = await self.entities.list(world_id)
            validate_tree(file_tree, {e.id for e in docs}, entities=docs)
        updated = world.model_copy(
            update={
                "rules": world.rules if rules is None else rules,
                "name": name.strip() if name is not None else world.name,
                "description": description if description is not None else world.description,
                "license_note": license_note if license_note is not None else world.license_note,
                "file_tree": tuple(file_tree) if file_tree is not None else world.file_tree,
                "updated_at": self.clock.now(),
            }
        )
        await self.worlds.save(updated)
        if file_tree is not None and tuple(file_tree) != world.file_tree:
            await self.bodies.sync_container_links(world_id)
        await self.rule_snapshots.refresh(world_id)
        logger.info("world updated id=%s", world_id)
        return updated

    async def delete_world(self, world_id: WorldId) -> None:
        world = await self.get_world(world_id)
        if world.kind != "world":
            raise ValidationError("Delete the owning container")
        await self.media_references.check_container_deletion(world_id)
        await self.worlds.delete(world_id)
        logger.info("world deleted id=%s", world_id)

    async def pin(self, world_id: WorldId) -> WorldSource:
        world = await self.get_world(world_id)
        if world.kind != "world":
            raise ValidationError("Only public worlds can be module sources")
        docs = await self.entities.list(world_id)
        snapshot = WorldSnapshot(
            edition=WorldEdition(
                world_id=world.id,
                name=world.name,
                rules=world.rules,
                description=world.description,
                license_note=world.license_note,
                file_tree=world.file_tree,
            ),
            documents=tuple(sorted(docs, key=lambda doc: doc.id)),
        )
        await self.worlds.save_snapshot(snapshot)
        return snapshot.binding

    async def validate_layouts(self, documents: Sequence[Entity]) -> None:
        validate_cards(documents)
        for doc in documents:
            if isinstance(doc.meta, TableUiMeta):
                await self.media_references.require_card_images(doc.meta)

    async def install_edition(
        self, snapshot: WorldSnapshot, origin: Origin, *, previous_snapshot_id: str | None = None
    ) -> None:
        await self.validate_layouts(snapshot.documents)
        edition = snapshot.edition
        world = await self.worlds.get(edition.world_id)
        if world is None:
            now = self.clock.now()
            world = World(
                id=edition.world_id,
                kind="world",
                name=edition.name,
                rules=edition.rules,
                description=edition.description,
                license_note=edition.license_note,
                file_tree=edition.file_tree,
                created_at=now,
                updated_at=now,
                origin=origin,
            )
            await self.worlds.add(world)
            await self.entities.add_public_documents(snapshot.documents)
        elif previous_snapshot_id and world.origin == origin:
            previous = await self.worlds.snapshot(previous_snapshot_id)
            if previous and previous.edition.world_id == world.id:
                await self._refresh_catalog_metadata(world, previous, snapshot)
        await self.worlds.save_snapshot(snapshot)

    async def _refresh_catalog_metadata(self, world: World, previous: WorldSnapshot, updated: WorldSnapshot) -> None:
        old = {doc.id: doc for doc in previous.documents}
        live = {doc.id: doc for doc in await self.entities.list(world.id)}
        for doc in updated.documents:
            original = old.get(doc.id)
            if original and original != doc and live.get(doc.id) == original:
                await self.entities.save(doc)
                if doc.body_markdown != original.body_markdown:
                    await self.bodies.replace(doc, doc.body_markdown)
        if world.license_note == previous.edition.license_note and world.license_note != updated.edition.license_note:
            await self.worlds.save(
                world.model_copy(update={"license_note": updated.edition.license_note, "updated_at": self.clock.now()})
            )

    async def copy_document(self, entity: Entity) -> None:
        if entity.doc_type == "table_ui":
            await self.validate_layouts([entity, *await self.entities.list(entity.container_id)])
        await self.entities.add(entity)
        if not entity.source or entity.source.overridden:
            await self.bodies.replace(entity, entity.body_markdown)

    async def copy_into(self, source_id: WorldId, target: World) -> WorldCopy:
        source = await self.get_world(source_id)
        source_entities = tuple(await self.entities.list(source_id))
        copied = copy_world_content(
            tuple(e.model_copy(update={"source": None}) for e in source_entities),
            target.id,
        )
        for entity in copied.entities:
            await self.entities.add(entity)
        remapped = remap_file_tree(source.file_tree, copied.mapping) if source.file_tree else ()
        if remapped:
            await self.worlds.save(target.model_copy(update={"file_tree": remapped, "updated_at": self.clock.now()}))
        catalog = build_link_catalog(copied.entities, remapped)
        id_map = {str(old): str(new) for old, new in copied.mapping.items()}
        for original in source_entities:
            await self.bodies.copy(original.id, copied.mapping[original.id], remap_ids=id_map, catalog=catalog)
        return copied

    async def fork_world(self, world_id: WorldId, *, name: str) -> World:
        source = await self.get_world(world_id)
        forked = await self.create_world(
            name=name or f"{source.name} (copy)",
            description=source.description,
            rules=source.rules,
            origin=Origin(kind="forked", source_ref=source.id),
            license_note=source.license_note,
        )
        copied = await self.copy_into(world_id, forked)
        logger.info("world forked src=%s new=%s entities=%d", world_id, forked.id, len(copied.entities))
        return forked


__all__ = ["WorldService"]


def validate_tree(nodes: tuple[TreeNode, ...], files: set[str], *, entities: Sequence[Entity] | None = None) -> None:
    folders = {n.id: n for n in nodes if n.kind == "folder"}
    if len({n.id for n in nodes}) != len(nodes) or {n.id for n in nodes if n.kind == "file"} != files:
        raise ValidationError("Tree must contain each document exactly once")
    folder_names: set[tuple[str | None, str]] = set()
    file_names: set[tuple[str | None, str]] = set()
    by_id: dict[str, Entity] = {str(e.id): e for e in entities} if entities is not None else {}
    for node in nodes:
        if node.kind == "folder":
            key = (node.parent_id, node.name.casefold())
            if (
                not node.name.strip()
                or node.name in (".", "..")
                or "/" in node.name
                or "\\" in node.name
                or key in folder_names
            ):
                raise ValidationError("Folder name must be unique within its parent")
            folder_names.add(key)
        elif node.id in by_id:
            fkey = (node.parent_id, normalize_name(by_id[node.id].name))
            if fkey in file_names:
                raise ValidationError("Document name must be unique within its folder")
            file_names.add(fkey)
        seen = {node.id}
        parent = node.parent_id
        while parent is not None:
            if parent in seen or parent not in folders:
                raise ValidationError("Invalid tree parent")
            seen.add(parent)
            parent = folders[parent].parent_id
