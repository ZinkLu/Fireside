from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import EntityId, WorldId
from pydantic import JsonValue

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
