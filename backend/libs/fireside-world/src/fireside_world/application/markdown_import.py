"""Markdown preview, import and export with folder-scoped names and Obsidian path disambiguation."""

from __future__ import annotations

import asyncio
import io
import logging
import re
import zipfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Literal

from fireside_docs.domain.wiki_grammar import attribute_targets, targets
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import EntityId, WorldId
from fireside_kernel.text import normalize_name

from fireside_world.domain.entry_markdown import MAX_FILES, EntryFile, entry_file_text, parse_entry_file
from fireside_world.domain.model import Entity, TreeNode
from fireside_world.domain.module_markdown import add_folder
from fireside_world.domain.modules import document_paths
from fireside_world.domain.ports import EntityRepository, WorldRepository

if TYPE_CHECKING:
    from fireside_world.application.entities import EntityService
    from fireside_world.application.worlds import WorldService

logger = logging.getLogger(__name__)

EntryAction = Literal["create", "replace", "skip"]


@dataclass(frozen=True, kw_only=True)
class MarkdownFile:
    filename: str
    text: str


@dataclass(frozen=True, kw_only=True)
class EntryPlan:
    filename: str
    name: str
    #: Matching document ID when the imported path (or unique root name) already exists.
    existing_id: EntityId | None


@dataclass(frozen=True, kw_only=True)
class ImportPreview:
    entries: tuple[EntryPlan, ...]


@dataclass(frozen=True, kw_only=True)
class ImportResult:
    created: tuple[EntityId, ...] = ()
    replaced: tuple[EntityId, ...] = ()
    skipped: tuple[str, ...] = ()


def _entry_folder(filename: str) -> tuple[str, ...]:
    return PurePosixPath(filename).parts[:-1]


def _path_key(folder: Sequence[str], name: str) -> tuple[tuple[str, ...], str]:
    return (tuple(normalize_name(part) for part in folder), normalize_name(name))


def parse_files(files: Sequence[MarkdownFile]) -> tuple[EntryFile, ...]:
    if not files:
        raise ValidationError("Select Markdown files to import")
    if len(files) > MAX_FILES:
        raise ValidationError(f"At most {MAX_FILES} files per import")
    if any(PurePosixPath(item.filename).is_absolute() or ".." in PurePosixPath(item.filename).parts for item in files):
        raise ValidationError("Expected relative Markdown paths")
    parsed = tuple(parse_entry_file(item.filename, item.text) for item in files)
    keys = [_path_key(_entry_folder(entry.filename), entry.name) for entry in parsed]
    if len(set(keys)) != len(keys):
        raise ValidationError("Duplicate document name in the same folder in this import")
    return parsed


class MarkdownImportService(BaseService):
    worlds: WorldRepository
    entities: EntityRepository
    entity_service: EntityService
    world_service: WorldService

    async def _existing_lookup(
        self, world_id: WorldId
    ) -> tuple[dict[tuple[tuple[str, ...], str], EntityId], dict[str, EntityId]]:
        world = await self.worlds.get(world_id)
        if world is None:
            raise NotFound("world", world_id)
        docs = await self.entities.list(world_id)
        folders = document_paths(world.file_tree)
        by_path: dict[tuple[tuple[str, ...], str], EntityId] = {}
        by_name: dict[str, list[EntityId]] = defaultdict(list)
        for entity in docs:
            by_path[_path_key(folders.get(entity.id, ()), entity.name)] = entity.id
            by_name[normalize_name(entity.name)].append(entity.id)
        unique_name = {k: v[0] for k, v in by_name.items() if len(v) == 1}
        return by_path, unique_name

    async def preview(self, world_id: WorldId, files: Sequence[MarkdownFile]) -> ImportPreview:
        by_path, unique_name = await self._existing_lookup(world_id)
        parsed = parse_files(files)
        plans: list[EntryPlan] = []
        for entry in parsed:
            folder = _entry_folder(entry.filename)
            existing_id = by_path.get(_path_key(folder, entry.name))
            if existing_id is None and not folder:
                existing_id = unique_name.get(normalize_name(entry.name))
            plans.append(EntryPlan(filename=entry.filename, name=entry.name, existing_id=existing_id))
        return ImportPreview(entries=tuple(plans))

    async def _ensure_folders(
        self, world_id: WorldId, folder_paths: Sequence[tuple[str, ...]]
    ) -> dict[tuple[str, ...], str]:
        world = await self.world_service.get_world(world_id)
        tree = list(world.file_tree)
        folders = {parts: node_id for node_id, parts in document_paths(tree, kind="folder").items()}
        changed = False
        for parts in folder_paths:
            if parts and parts not in folders:
                add_folder(parts, tree, folders)
                changed = True
        if changed:
            await self.worlds.save(replace(world, file_tree=tuple(tree)))
        return folders

    async def commit(
        self, world_id: WorldId, files: Sequence[MarkdownFile], actions: Mapping[str, EntryAction]
    ) -> ImportResult:
        preview = await self.preview(world_id, files)
        parsed = {entry.filename: entry for entry in parse_files(files)}
        folder_map = await self._ensure_folders(
            world_id,
            [_entry_folder(plan.filename) for plan in preview.entries if actions.get(plan.filename) != "skip"],
        )

        created: list[EntityId] = []
        replaced: list[EntityId] = []
        skipped: list[str] = []
        destinations: dict[str, tuple[str, ...]] = {}

        for plan in preview.entries:
            entry = parsed[plan.filename]
            action = actions.get(plan.filename, "skip" if plan.existing_id else "create")
            folder = _entry_folder(plan.filename)
            if action == "skip":
                skipped.append(plan.filename)
            elif action == "replace" and plan.existing_id is not None:
                await self.entity_service.update_entity(
                    plan.existing_id,
                    doc_type=entry.doc_type,
                    summary=entry.summary,
                    aliases=entry.aliases,
                    attributes=entry.attributes,
                    avatar_ref=entry.avatar_ref,
                    clear_avatar=entry.avatar_ref is None,
                    body_markdown=entry.body,
                    resolve_links=False,
                )
                replaced.append(plan.existing_id)
                if folder:
                    destinations[plan.existing_id] = folder
            elif action == "replace":
                raise ValidationError(f"No matching document for {plan.filename}", {"file": plan.filename})
            else:
                parent_id = folder_map.get(folder) if folder else None
                entity = await self.entity_service.create_entity(
                    world_id,
                    name=entry.name,
                    summary=entry.summary or "",
                    doc_type=entry.doc_type,
                    aliases=entry.aliases,
                    attributes=entry.attributes,
                    avatar_ref=entry.avatar_ref,
                    body_markdown=entry.body,
                    parent_id=parent_id,
                    resolve_links=False,
                )
                created.append(entity.id)

        if destinations:
            world = await self.world_service.get_world(world_id)
            tree = list(world.file_tree)
            folders = {parts: node_id for node_id, parts in document_paths(tree, kind="folder").items()}
            parents = {eid: add_folder(parts, tree, folders) for eid, parts in destinations.items()}
            updated = tuple(replace(n, parent_id=parents[n.id]) if n.id in parents else n for n in tree)
            await self.world_service.update_world(world_id, file_tree=updated)

        if created or replaced:
            await self.world_service.bodies.sync_container_links(world_id)
        for entry_id in (*created, *replaced):
            entry = await self.entity_service.get_entity(entry_id)
            await self.entity_service.references.resolve(
                world_id, (*targets(entry.body_markdown), *attribute_targets(entry.attributes))
            )
        logger.info("markdown import world=%s created=%d replaced=%d", world_id, len(created), len(replaced))
        return ImportResult(
            created=tuple(created),
            replaced=tuple(replaced),
            skipped=tuple(skipped),
        )

    async def export_zip(self, world_id: WorldId) -> bytes:
        world = await self.world_service.get_world(world_id)
        entities = await self.entities.list(world_id)
        return await asyncio.to_thread(_zip_entries, entities, world.file_tree)


_UNSAFE_FILENAME = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]")


def _zip_entries(entities: Sequence[Entity], tree: Sequence[TreeNode]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        paths = document_paths(tree)
        for parts in document_paths(tree, kind="folder").values():
            archive.writestr("/".join(parts) + "/", b"")
        used: set[str] = set()
        for entity in entities:
            folder = paths.get(entity.id, ())
            stem = _UNSAFE_FILENAME.sub("_", entity.name).strip() or entity.id
            candidate = "/".join((*folder, f"{stem}.md"))
            if candidate.casefold() in used:
                candidate = "/".join((*folder, f"{stem}-{entity.id[-6:]}.md"))
            used.add(candidate.casefold())
            archive.writestr(candidate, entry_file_text(entity))
    return buffer.getvalue()


__all__ = [
    "EntryAction",
    "EntryPlan",
    "ImportPreview",
    "ImportResult",
    "MarkdownFile",
    "MarkdownImportService",
    "parse_files",
]
