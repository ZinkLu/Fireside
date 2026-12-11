"""A portable folder of Markdown documents with a module.md manifest."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import normalize_newlines, split_front_matter
from fireside_kernel.text import normalize_name
from pydantic import TypeAdapter
from pydantic import ValidationError as InputError

from fireside_authoring.markdown.entry import entry_front_matter, file_text, parse_entry_file
from fireside_models.ids import EntityId, MediaAssetId, RuleSnapshotId, WorldId, stable_id
from fireside_models.module import ModuleContent
from fireside_models.rule import RuleDocumentSchema, check_rule_id
from fireside_models.world import Entity, TreeNode, WorldSource, document_paths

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
            meta=entry.meta,
        )
        entities.append(entity)
        paths[entity.id] = path
        parent = add_folder(folder_parts, tree, folders)
        tree.append(TreeNode(id=entity.id, kind="file", parent_id=parent))
    _apply_tree_order(sources, tree, folders, paths)
    # Documents follow the tree order, so a folder exported from a module reads back exactly as it was written.
    rank = {node.id: index for index, node in enumerate(tree)}
    entities.sort(key=lambda entity: rank.get(entity.id, len(tree)))
    f = sources.front
    raw_cover = f.get("cover_ref")
    if raw_cover is not None and not isinstance(raw_cover, str):
        raise ValidationError("Invalid module cover reference")
    cover_ref = MediaAssetId(raw_cover.strip()) if isinstance(raw_cover, str) and raw_cover.strip() else None
    front_page_id = None
    if "front_page" in f:
        page = next((doc for doc in entities if paths[doc.id] == f["front_page"]), None)
        if page is None or page.doc_type != "text" or page.source:
            raise ValidationError("front_page must name a local text document", {"path": f["front_page"]})
        front_page_id = page.id
        if cover_ref and cover_ref != page.avatar_ref:
            raise ValidationError("The legacy cover_ref must match the title page image")
        cover_ref = MediaAssetId(page.avatar_ref) if page.avatar_ref else None

    return ModuleFolder(
        ModuleContent(
            title=str(f["title"]),
            sources=_world_sources(f, entities),
            source_world_id=WorldId(f["source_world_id"]) if f.get("source_world_id") else None,
            seed=sources.seed,
            rules=sources.rules,
            rule_snapshot_id=RuleSnapshotId(f["rule_snapshot_id"]) if f.get("rule_snapshot_id") else None,
            world_name=str(f.get("world_name") or f["title"]),
            world_description=str(f.get("description", "")),
            license_note=f.get("license"),
            cover_ref=cover_ref,
            front_page_id=front_page_id,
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
        entity = entity.model_copy(update={"attributes": {}, "summary": "", "body_markdown": "", "avatar_ref": None})
    meta = entry_front_matter(entity)
    if entity.source:
        meta["source"] = entity.source.model_dump()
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
        front["world_sources"] = [s.model_dump() for s in content.sources]
    if content.source_world_id:
        front["source_world_id"] = content.source_world_id
    if content.rule_snapshot_id:
        front["rule_snapshot_id"] = content.rule_snapshot_id
    if content.cover_ref:
        front["cover_ref"] = content.cover_ref
    if rule_folder:
        front["rule_folder"] = rule_folder
    files = []
    layout = {
        node_id: "/".join(parts) + "/" for node_id, parts in document_paths(content.file_tree, kind="folder").items()
    }
    paths = document_paths(content.file_tree)
    by_id = {e.id: e for e in content.entities}
    ids = [n.id for n in content.file_tree if n.kind == "file"]
    used = {MODULE_FILE}
    for entity_id in dict.fromkeys((*ids, *by_id)):
        entity, meta = _export_entry(by_id[EntityId(entity_id)])
        stem = re.sub(r'[\\/:*?"<>|]', "_", entity.name)
        path = "/".join((*paths.get(entity.id, ()), stem + ".md"))
        if path in used:
            path = path[:-3] + "-" + entity.id[-6:] + ".md"
        used.add(path)
        layout[entity_id] = path
        if entity.id == content.front_page_id:
            front["front_page"] = path
        files.append((path, file_text(meta, entity.body_markdown)))
    if content.file_tree:
        front["tree_order"] = [layout[n.id] for n in content.file_tree]
    return [(MODULE_FILE, file_text(front, content.seed)), *files]
