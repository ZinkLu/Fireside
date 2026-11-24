"""A portable folder of Markdown documents with a module.md manifest."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import PurePosixPath
from typing import Any

from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import normalize_newlines, split_front_matter
from fireside_kernel.ids import EntityId, RuleSnapshotId, WorldId
from fireside_kernel.text import normalize_name
from pydantic import TypeAdapter
from pydantic import ValidationError as InputError

from fireside_world.domain.doc_schemas import RuleDocumentSchema
from fireside_world.domain.entry_markdown import entry_front_matter, file_text, parse_entry_file
from fireside_world.domain.library import WorldSource
from fireside_world.domain.model import Entity, TreeNode
from fireside_world.domain.modules import ModuleCast, ModuleContent, document_paths
from fireside_world.domain.rules import check_rule_id

MAX_MODULE_FILES = 500
MODULE_FILE = "module.md"
_WORLD = WorldId("wld_" + "0" * 26)


@dataclass(frozen=True)
class ModuleFolder:
    content: ModuleContent
    rule_folder: str = ""


@dataclass(frozen=True)
class ModuleSources:
    files: tuple[tuple[str, str], ...]
    front: dict[str, Any]
    seed: str
    rules: str
    directories: tuple[str, ...] = ()


def module_sources(files: Sequence[tuple[str, str]], *, default_title: str = "") -> ModuleSources:
    if len(files) > MAX_MODULE_FILES:
        raise ValidationError("Too many Markdown files")
    names = [p for p, _ in files]
    if (
        len(set(names)) != len(names)
        or MODULE_FILE not in names
        or any(not p or "\\" in p or PurePosixPath(p).is_absolute() or ".." in PurePosixPath(p).parts for p in names)
    ):
        raise ValidationError("Expected a module.md manifest and unique relative paths")
    front, seed = split_front_matter(MODULE_FILE, normalize_newlines(dict(files)[MODULE_FILE]))
    front.setdefault("title", default_title)
    rules = str(front.get("rules", ""))
    if rules:
        check_rule_id(rules)
    return ModuleSources(tuple((p, t) for p, t in files if p != MODULE_FILE), front, seed, rules)


def stable_id(prefix: str, key: str) -> str:
    value = int.from_bytes(hashlib.sha256(key.encode()).digest()[:16])
    charset = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    return prefix + "_" + "".join(charset[(value >> (5 * i)) & 31] for i in reversed(range(26)))


def add_folder(parts: tuple[str, ...], tree: list[TreeNode], folders: dict[tuple[str, ...], str]) -> str | None:
    parent = None
    for i, name in enumerate(parts, 1):
        path = parts[:i]
        if path not in folders:
            folders[path] = stable_id("dir", "/".join(path))
            tree.append(TreeNode(id=folders[path], kind="folder", name=name, parent_id=parent))
        parent = folders[path]
    return parent


def _world_sources(f: dict[str, Any], entities: Sequence[Entity]) -> tuple[WorldSource, ...]:
    try:
        bindings = TypeAdapter(tuple[WorldSource, ...]).validate_python(f.get("world_sources", ()))
    except InputError as exc:
        raise ValidationError("Invalid module world sources") from exc
    if len({s.world_id for s in bindings}) != len(bindings):
        raise ValidationError("World sources must be unique")
    if bindings and f.get("source_world_id") and f["source_world_id"] not in {s.world_id for s in bindings}:
        raise ValidationError("The story world must be a bound source")
    refs = [(e.source.snapshot_id, e.source.document_id) for e in entities if e.source]
    if len(set(refs)) != len(refs):
        raise ValidationError("A world document can only be referenced once per module")
    pins = {s.snapshot_id for s in bindings}
    if any(e.source and e.source.snapshot_id not in pins for e in entities):
        raise ValidationError("Document reference is outside the module world sources")
    return bindings


def _apply_tree_order(
    sources: ModuleSources,
    tree: list[TreeNode],
    folders: dict[tuple[str, ...], str],
    paths: dict[str, str],
) -> None:
    order = sources.front.get("tree_order", [])
    if not isinstance(order, list) or any(not isinstance(path, str) for path in order):
        raise ValidationError("tree_order must list relative document and folder paths")
    for path in (*sources.directories, *(name for name in order if name.endswith("/"))):
        folder_path = PurePosixPath(path)
        if folder_path.is_absolute() or ".." in folder_path.parts or "\\" in path:
            raise ValidationError("Invalid module folder path")
        add_folder(folder_path.parts, tree, folders)
    if order:
        paths.update({folder_id: "/".join(parts) + "/" for parts, folder_id in folders.items()})
        ranks = {path: i for i, path in enumerate(order)}
        tree.sort(key=lambda n: ranks.get(paths[n.id], len(order)))


def parse_module_sources(sources: ModuleSources, schema: RuleDocumentSchema | None = None) -> ModuleFolder:
    folders: dict[tuple[str, ...], str] = {}
    tree: list[TreeNode] = []
    entities: list[Entity] = []
    seats: list[tuple[int, ModuleCast]] = []
    seen_paths: set[tuple[tuple[str, ...], str]] = set()
    paths: dict[str, str] = {}
    parsed_entries = [(path, parse_entry_file(path, source)) for path, source in sources.files]
    name_counts: dict[str, int] = {}
    for _, entry in parsed_entries:
        norm = normalize_name(entry.name)
        name_counts[norm] = name_counts.get(norm, 0) + 1
    for path, entry in parsed_entries:
        folder_parts = PurePosixPath(path).parts[:-1]
        surfaces = [normalize_name(n) for n in (entry.name, *entry.aliases)]
        folder_key = (tuple(normalize_name(part) for part in folder_parts), normalize_name(entry.name))
        if len(set(surfaces)) != len(surfaces) or folder_key in seen_paths:
            raise ValidationError("Document name is already in use in this folder", {"path": path})
        if schema and not entry.source and not schema.doc_type(entry.doc_type):
            raise ValidationError("Unknown document type", {"path": path, "type": entry.doc_type})
        seen_paths.add(folder_key)
        id_key = entry.name if name_counts[normalize_name(entry.name)] == 1 else path
        entity = Entity(
            id=EntityId(stable_id("ent", id_key)),
            container_id=_WORLD,
            name=entry.name,
            doc_type=entry.doc_type,
            summary=entry.summary,
            aliases=entry.aliases,
            attributes=entry.attributes,
            avatar_ref=entry.avatar_ref,
            body_markdown=entry.body,
            source=entry.source,
        )
        entities.append(entity)
        paths[entity.id] = path
        parent = add_folder(folder_parts, tree, folders)
        tree.append(TreeNode(id=entity.id, kind="file", parent_id=parent))
        if entry.seat:
            if entry.doc_type != "character":
                raise ValidationError("Only characters can be seated", {"path": path})
            seats.append((entry.seat_order, ModuleCast(entity_id=entity.id, role=entry.seat, goal=entry.goal)))
    _apply_tree_order(sources, tree, folders, paths)
    f = sources.front

    return ModuleFolder(
        ModuleContent(
            title=str(f["title"]),
            sources=_world_sources(f, entities),
            source_world_id=WorldId(f["source_world_id"]) if f.get("source_world_id") else None,
            seed=sources.seed,
            rules=sources.rules,
            rule_snapshot_id=RuleSnapshotId(f["rule_snapshot_id"]) if f.get("rule_snapshot_id") else None,
            cast=tuple(s for _, s in sorted(seats, key=lambda pair: pair[0])),
            world_name=str(f.get("world_name") or f["title"]),
            world_description=str(f.get("description", "")),
            license_note=f.get("license"),
            entities=tuple(entities),
            file_tree=tuple(tree),
        ),
        str(f.get("rule_folder", "")),
    )


def parse_module_files(
    files: Sequence[tuple[str, str]], *, default_title: str = "", schema: RuleDocumentSchema | None = None
) -> ModuleFolder:
    return parse_module_sources(module_sources(files, default_title=default_title), schema)


def _export_entry(entity: Entity) -> tuple[Entity, dict[str, Any]]:
    if entity.source and not entity.source.overridden:
        entity = replace(entity, attributes={}, summary="", body_markdown="", avatar_ref=None)
    meta = entry_front_matter(entity)
    if entity.source:
        meta["source"] = asdict(entity.source)
    return entity, meta


def module_files(content: ModuleContent, *, rule_folder: str = "") -> list[tuple[str, str]]:
    front: dict[str, Any] = {
        "title": content.title,
        "rules": content.rules,
        "world_name": content.world_name,
        "description": content.world_description,
        "license": content.license_note,
    }
    if content.sources:
        front["world_sources"] = [asdict(s) for s in content.sources]
    if content.source_world_id:
        front["source_world_id"] = content.source_world_id
    if content.rule_snapshot_id:
        front["rule_snapshot_id"] = content.rule_snapshot_id
    if rule_folder:
        front["rule_folder"] = rule_folder
    files = []
    layout = {
        node_id: "/".join(parts) + "/" for node_id, parts in document_paths(content.file_tree, kind="folder").items()
    }
    paths = document_paths(content.file_tree)
    by_id = {e.id: e for e in content.entities}
    seats = {s.entity_id: (i, s) for i, s in enumerate(content.cast)}
    ids = [n.id for n in content.file_tree if n.kind == "file"]
    used = {MODULE_FILE}
    for entity_id in dict.fromkeys((*ids, *by_id)):
        entity = by_id[EntityId(entity_id)]
        entity, meta = _export_entry(entity)
        if entity.id in seats:
            i, seat = seats[entity.id]
            meta.update(seat=seat.role, seat_order=i, goal=seat.goal)
        stem = re.sub(r'[\\/:*?"<>|]', "_", entity.name)
        path = "/".join((*paths.get(entity.id, ()), stem + ".md"))
        if path in used:
            path = path[:-3] + "-" + entity.id[-6:] + ".md"
        used.add(path)
        layout[entity_id] = path
        files.append((path, file_text(meta, entity.body_markdown)))
    if content.file_tree:
        front["tree_order"] = [layout[n.id] for n in content.file_tree]
    return [(MODULE_FILE, file_text(front, content.seed)), *files]
