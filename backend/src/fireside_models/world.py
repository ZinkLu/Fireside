"""Worlds, their document trees and entries, editions, body storage and Markdown import plans."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import cached_property
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from fireside_models.ids import EntityId, WorldId

OriginKind = Literal["blank", "sample", "imported", "forked"]
WorldKind = Literal["world", "module", "rule"]
TreeNodeKind = Literal["folder", "file"]


@dataclass(frozen=True, kw_only=True)
class TreeNode:
    id: str
    kind: TreeNodeKind
    name: str = ""
    parent_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class Origin:
    kind: OriginKind = "blank"
    source_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class World:
    id: WorldId
    name: str
    rules: str = ""
    description: str = ""
    kind: WorldKind = "world"
    origin: Origin = field(default_factory=Origin)
    license_note: str | None = None
    file_tree: tuple[TreeNode, ...] = ()
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class WorldStats:
    characters: int = 0
    entities: int = 0


@dataclass(frozen=True, kw_only=True)
class DocumentSource:
    snapshot_id: str
    document_id: EntityId
    overridden: bool = False


@dataclass(frozen=True, kw_only=True)
class DocumentDirectoryEntry:
    id: EntityId
    name: str
    doc_type: str
    aliases: tuple[str, ...]
    source: DocumentSource | None


@dataclass(frozen=True, kw_only=True)
class DocumentSearchHit:
    id: EntityId
    excerpt: str


@dataclass(frozen=True, kw_only=True)
class Entity:
    """A Markdown projection of a document in a rule, world or module container."""

    id: EntityId
    container_id: WorldId
    name: str
    doc_type: str = "text"
    aliases: tuple[str, ...] = ()
    summary: str = ""
    avatar_ref: str | None = None
    attributes: dict[str, JsonValue] = field(default_factory=dict)
    body_markdown: str = ""
    source: DocumentSource | None = None


@dataclass(frozen=True, kw_only=True)
class WorldSource:
    world_id: WorldId
    name: str
    snapshot_id: str


@dataclass(frozen=True, kw_only=True)
class WorldEdition:
    world_id: WorldId
    name: str
    rules: str = ""
    description: str = ""
    license_note: str | None = None
    file_tree: tuple[TreeNode, ...] = ()


@dataclass(frozen=True, kw_only=True)
class WorldSnapshot:
    edition: WorldEdition
    documents: tuple[Entity, ...]

    @cached_property
    def binding(self) -> WorldSource:
        content = asdict(self)
        content["documents"] = sorted(content["documents"], key=lambda doc: doc["id"])
        payload = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        key = hashlib.sha256(payload.encode()).hexdigest()
        return WorldSource(world_id=self.edition.world_id, name=self.edition.name, snapshot_id=key)


@dataclass(frozen=True, kw_only=True)
class LibraryEntry:
    snapshot_id: str
    document_id: EntityId
    name: str
    doc_type: str
    aliases: tuple[str, ...] = ()
    world_name: str = ""


class EntityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    doc_type: str = "text"
    aliases: tuple[str, ...] = ()
    summary: str = ""
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    avatar_ref: str | None = None
    parent_id: str | None = None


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


@dataclass(frozen=True, kw_only=True)
class StoredBody:
    """Persisted Loro snapshot plus any uncompacted incremental updates in arrival order."""

    snapshot: bytes
    updates: tuple[bytes, ...] = ()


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
