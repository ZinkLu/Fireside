"""Resolve explicit links against local folders and bound world editions."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from fireside_docs.document import DocumentLinkTarget, LinkCatalog
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.text import normalize_name

from fireside.store.repos.modules import SqlModuleRepository
from fireside.store.repos.world import SqlEntityRepository, SqlWorldRepository
from fireside_models.ids import EntityId, WorldId, new_entity_id
from fireside_models.world import DocumentDirectoryEntry, DocumentSource, Entity, LibraryEntry, TreeNode, document_paths


def build_link_catalog(entities: Sequence[Entity | DocumentDirectoryEntry], tree: Sequence[TreeNode]) -> LinkCatalog:
    """Build a folder-aware link catalog for resolving and disambiguating wiki references."""
    folders = document_paths(tree)
    return LinkCatalog(
        [
            DocumentLinkTarget(
                entity_id=entity.id,
                name=entity.name,
                folder=folders.get(entity.id, ()),
                aliases=entity.aliases,
            )
            for entity in entities
        ]
    )


def validate_names(
    entity: Entity,
    documents: Sequence[Entity],
    *,
    tree: Sequence[TreeNode] = (),
    parent_id: str | None = None,
) -> None:
    """Validate single-line names/aliases and enforce uniqueness within the document's folder."""
    surfaces = (entity.name, *entity.aliases)
    if any("\n" in n or "\r" in n for n in surfaces):
        raise ValidationError("Document names and aliases must fit on one line")
    names = {normalize_name(n) for n in surfaces}
    if len(names) != len(surfaces) or any(not name or any(c in name for c in "[]|/\\") for name in names):
        raise ValidationError("Each document name and alias must be a distinct valid link target")

    parent_of: dict[str, str | None] = {node.id: node.parent_id for node in tree if node.kind == "file"}
    target_parent = parent_id if parent_id is not None else parent_of.get(entity.id)
    target_name = normalize_name(entity.name)
    for other in documents:
        if (
            other.id != entity.id
            and parent_of.get(other.id) == target_parent
            and normalize_name(other.name) == target_name
        ):
            raise ValidationError("Document name is already in use in this folder", {"document_id": other.id})


class WorldReferenceService(BaseService):
    worlds: SqlWorldRepository
    entities: SqlEntityRepository
    modules: SqlModuleRepository

    async def bind(self, world_id: WorldId, snapshot_id: str, document_id: EntityId, name: str = "") -> Entity:
        module = await self.modules.by_world(world_id)
        source = next((s for s in module.sources if s.snapshot_id == snapshot_id), None) if module else None
        if not source:
            raise ValidationError("Choose a document from a bound world")
        original = await self.worlds.source_document(snapshot_id, document_id)
        if original is None:
            raise NotFound("world document", document_id)
        world = await self.worlds.get(world_id)
        if world is None:
            raise NotFound("world", world_id)
        documents = await self.entities.list(world_id)
        for existing in documents:
            if existing.source and (existing.source.snapshot_id, existing.source.document_id) == (
                snapshot_id,
                document_id,
            ):
                return existing
        parent_of = {node.id: node.parent_id for node in world.file_tree if node.kind == "file"}
        root_occupied = {normalize_name(d.name) for d in documents if parent_of.get(d.id) is None}
        label = name.strip() or original.name
        if not name and normalize_name(label) in root_occupied:
            stem = f"{original.name} ({source.name})"
            label = stem
            suffix = 2
            while normalize_name(label) in root_occupied:
                label = f"{stem} {suffix}"
                suffix += 1
        label_norm = normalize_name(label)
        seen_aliases: set[str] = {label_norm}
        aliases: list[str] = []
        for candidate in (original.name, *original.aliases):
            norm = normalize_name(candidate)
            if norm and norm not in seen_aliases:
                seen_aliases.add(norm)
                aliases.append(candidate)
        ref = original.model_copy(
            update={
                "id": new_entity_id(),
                "container_id": world_id,
                "name": label,
                "aliases": tuple(aliases),
                "source": DocumentSource(snapshot_id=snapshot_id, document_id=document_id),
            }
        )
        validate_names(ref, documents, tree=world.file_tree, parent_id=None)
        await self.entities.add(ref)
        await self.worlds.save(
            world.model_copy(update={"file_tree": (*world.file_tree, TreeNode(id=ref.id, kind="file"))})
        )
        return ref

    async def resolve(self, world_id: WorldId, names: Iterable[str]) -> None:
        targets = {normalize_name(n) for n in names if "/" not in n}
        if not targets:
            return
        module = await self.modules.by_world(world_id)
        if not module or not module.sources:
            return
        docs = await self.entities.list(world_id)
        targets.difference_update(normalize_name(n) for d in docs for n in (d.name, *d.aliases))
        if not targets:
            return
        rows = await self.worlds.search_sources([s.snapshot_id for s in module.sources], "")
        matches: dict[str, list[LibraryEntry]] = defaultdict(list)
        for row in rows:
            for name in targets.intersection(normalize_name(n) for n in (row.name, *row.aliases)):
                matches[name].append(row)
        for candidates in matches.values():
            if len(candidates) == 1:
                match = candidates[0]
                await self.bind(world_id, match.snapshot_id, match.document_id)


__all__ = ["WorldReferenceService", "build_link_catalog", "validate_names"]
