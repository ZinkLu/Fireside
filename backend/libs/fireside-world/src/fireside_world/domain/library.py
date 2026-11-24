"""Immutable editions of public world documents used by module overlays."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from functools import cached_property

from fireside_kernel.ids import EntityId, WorldId

from fireside_world.domain.model import Entity, TreeNode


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
