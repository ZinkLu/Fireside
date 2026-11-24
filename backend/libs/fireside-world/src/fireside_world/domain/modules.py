from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import EntityId, ModuleId, ModuleVersionId, RuleSnapshotId, WorldId
from pydantic import TypeAdapter

from fireside_world.domain.library import WorldSource
from fireside_world.domain.model import DocumentDirectoryEntry, Entity, TreeNode, TreeNodeKind

CastRole = Literal["player", "npc"]


@dataclass(frozen=True, kw_only=True)
class ModuleCast:
    entity_id: EntityId
    role: CastRole = "player"
    goal: str = ""


@dataclass(frozen=True, kw_only=True)
class Module:
    id: ModuleId
    world_id: WorldId
    title: str
    seed: str = ""
    rules: str = ""
    cast: tuple[ModuleCast, ...] = ()
    source_world_id: WorldId | None = None
    sources: tuple[WorldSource, ...] = ()
    revision: int = 1
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class ModuleContent:
    title: str
    seed: str = ""
    rules: str = ""
    rule_snapshot_id: RuleSnapshotId | None = None
    source_world_id: WorldId | None = None
    sources: tuple[WorldSource, ...] = ()
    cast: tuple[ModuleCast, ...] = ()
    world_name: str = ""
    world_description: str = ""
    license_note: str | None = None
    entities: tuple[Entity, ...] = ()
    file_tree: tuple[TreeNode, ...] = ()

    def entity(self, entity_id: EntityId) -> Entity | None:
        return next((entry for entry in self.entities if entry.id == entity_id), None)

    @property
    def characters(self) -> tuple[Entity, ...]:
        return tuple(entry for entry in self.entities if entry.doc_type == "character")


@dataclass(frozen=True, kw_only=True)
class ModuleVersion:
    id: ModuleVersionId
    module_id: ModuleId
    number: int
    label: str
    fingerprint: str
    content: ModuleContent
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class ModuleVersionSummary:
    id: ModuleVersionId
    module_id: ModuleId
    number: int
    label: str
    fingerprint: str
    created_at: datetime


_CONTENT = TypeAdapter(ModuleContent)


def content_fingerprint(content: ModuleContent) -> str:
    data = _CONTENT.dump_python(content, mode="json")
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def module_missing(module: Module, entities: Sequence[DocumentDirectoryEntry]) -> tuple[str, ...]:
    missing: list[str] = []
    active = {entity.id for entity in entities if entity.doc_type == "character"}
    if not active:
        missing.append("Create a character")
    elif not any(member.entity_id in active for member in module.cast):
        missing.append("Choose a character for the cast")
    return tuple(missing)


def document_paths(tree: Sequence[TreeNode], *, kind: TreeNodeKind = "file") -> dict[str, tuple[str, ...]]:
    folders = {node.id: node for node in tree if node.kind == "folder"}
    paths: dict[str, tuple[str, ...]] = {}
    for node in tree:
        if node.kind != kind:
            continue
        parent = node.parent_id
        seen: set[str] = set()
        names = [node.name] if kind == "folder" else []
        while parent in folders and parent not in seen:
            seen.add(parent)
            folder = folders[parent]
            if folder.name:
                names.append(folder.name)
            parent = folder.parent_id
        paths[node.id] = tuple(reversed(names))
    return paths
