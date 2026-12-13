"""Worlds, their document trees and entries, editions, body storage and Markdown import plans."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from functools import cached_property
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ModelWrapValidatorHandler,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic import ValidationError as InputError

from fireside_models.base import FrozenModel
from fireside_models.ids import EntityId, WorldId

OriginKind = Literal["blank", "sample", "imported", "forked"]
WorldKind = Literal["world", "module", "rule"]
TreeNodeKind = Literal["folder", "file"]
CharacterSeat = Literal["player", "npc"]


class CharacterMeta(FrozenModel):
    """Structured fields of the system-special `character` document type."""

    model_config = ConfigDict(extra="forbid")
    seat: CharacterSeat | None = None

    def __bool__(self) -> bool:
        """Metadata without a single set field is empty and stays out of serialized documents."""
        return self.seat is not None


AssetAlias = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
ImageId = Annotated[str, Field(pattern=r"^med_[a-zA-Z0-9_-]+$")]
PackedPath = Annotated[str, Field(pattern=r"^assets/[^/\\]+(?:/[^/\\]+)*$")]


class TableUiMeta(FrozenModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    assets: dict[AssetAlias, ImageId | PackedPath] = Field(default_factory=dict, max_length=16)

    @field_validator("version", mode="before")
    @classmethod
    def _integer_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("Expected an integer layout version")
        return value

    @field_validator("assets")
    @classmethod
    def _asset_paths(cls, assets: dict[str, str]) -> dict[str, str]:
        if any(part in {".", ".."} for ref in assets.values() for part in ref.split("/")):
            raise ValueError("Expected relative asset paths without dot segments")
        return assets


#: System-special document types and the typed metadata each one carries. Plain text and rule-defined types
#: have no metadata; a new special type joins this allowlist with its own model and no schema migration.
SPECIAL_DOC_TYPES: Mapping[str, type[FrozenModel]] = MappingProxyType(
    {"character": CharacterMeta, "table_ui": TableUiMeta}
)
#: The typed union of the allowlist's metadata models, keyed by `doc_type` when a document is built.
DocumentMeta = CharacterMeta | TableUiMeta


class TreeNode(FrozenModel):
    id: str
    kind: TreeNodeKind
    name: str = ""
    parent_id: str | None = None


class Origin(FrozenModel):
    kind: OriginKind = "blank"
    source_ref: str | None = None


class World(FrozenModel):
    id: WorldId
    name: str
    rules: str = ""
    description: str = ""
    kind: WorldKind = "world"
    origin: Origin = Field(default_factory=Origin)
    license_note: str | None = None
    file_tree: tuple[TreeNode, ...] = ()
    created_at: datetime
    updated_at: datetime


class WorldStats(FrozenModel):
    characters: int = 0
    entities: int = 0


class DocumentSource(FrozenModel):
    snapshot_id: str
    document_id: EntityId
    overridden: bool = False


class DocumentDirectoryEntry(FrozenModel):
    id: EntityId
    name: str
    doc_type: str
    aliases: tuple[str, ...]
    source: DocumentSource | None
    avatar_ref: str | None = None
    meta: DocumentMeta | None = None

    @property
    def seat(self) -> CharacterSeat | None:
        return self.meta.seat if isinstance(self.meta, CharacterMeta) else None


class DocumentSearchHit(FrozenModel):
    id: EntityId
    excerpt: str


class Entity(FrozenModel):
    """A Markdown projection of a document in a rule, world or module container."""

    id: EntityId
    container_id: WorldId
    name: str
    doc_type: str = "text"
    aliases: tuple[str, ...] = ()
    summary: str = ""
    avatar_ref: str | None = None
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    body_markdown: str = ""
    source: DocumentSource | None = None
    #: Typed metadata of system-special document types; empty metadata is omitted from `model_dump()`.
    meta: DocumentMeta | None = Field(default=None, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def _meta_belongs_to_doc_type(self) -> Self:
        expected = SPECIAL_DOC_TYPES.get(self.doc_type)
        if self.meta is not None and type(self.meta) is not expected:
            raise ValueError(f"{type(self.meta).__name__} is not metadata of document type {self.doc_type!r}")
        return self

    @model_validator(mode="wrap")
    @classmethod
    def _read_layout(cls, value: object, handler: ModelWrapValidatorHandler[Self], info: ValidationInfo) -> Self:
        if not isinstance(value, dict) or value.get("doc_type") != "table_ui":
            return handler(value)
        if value.get("meta") == {}:
            value = {**value, "meta": TableUiMeta()}
        try:
            return handler(value)
        except InputError:
            if not (info.context and info.context.get("stored")):
                raise
            # A persisted layout from another version can have an unknown metadata or
            # body format. Keep its identity in the tree but skip it in the cascade.
            identity = {k: value[k] for k in ("id", "container_id", "name", "doc_type", "path") if k in value}
            return handler(identity)

    @property
    def seat(self) -> CharacterSeat | None:
        return self.meta.seat if isinstance(self.meta, CharacterMeta) else None


class WorldSource(FrozenModel):
    world_id: WorldId
    name: str
    snapshot_id: str


class WorldEdition(FrozenModel):
    world_id: WorldId
    name: str
    rules: str = ""
    description: str = ""
    license_note: str | None = None
    file_tree: tuple[TreeNode, ...] = ()


class WorldSnapshot(FrozenModel):
    edition: WorldEdition
    documents: tuple[Entity, ...]

    @cached_property
    def binding(self) -> WorldSource:
        content = self.model_dump()
        content["documents"] = sorted(content["documents"], key=lambda doc: doc["id"])
        payload = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        key = hashlib.sha256(payload.encode()).hexdigest()
        return WorldSource(world_id=self.edition.world_id, name=self.edition.name, snapshot_id=key)


class LibraryEntry(FrozenModel):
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
    meta: DocumentMeta | None = None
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


class StoredBody(FrozenModel):
    """Persisted Loro snapshot plus any uncompacted incremental updates in arrival order.

    `through_id` is the highest update row the body includes, the watermark below which compaction may delete rows.
    """

    snapshot: bytes
    updates: tuple[bytes, ...] = ()
    through_id: int = 0


EntryAction = Literal["create", "replace", "skip"]


class MarkdownFile(FrozenModel):
    filename: str
    text: str


class EntryPlan(FrozenModel):
    filename: str
    name: str
    #: Matching document ID when the imported path (or unique root name) already exists.
    existing_id: EntityId | None


class ImportPreview(FrozenModel):
    entries: tuple[EntryPlan, ...]


class ImportResult(FrozenModel):
    created: tuple[EntityId, ...] = ()
    replaced: tuple[EntityId, ...] = ()
    skipped: tuple[str, ...] = ()
