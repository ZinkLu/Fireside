"""Modules, their cast, content and versions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import EntityId, ModuleId, ModuleVersionId, RuleSnapshotId, WorldId

from fireside_models.world import Entity, TreeNode, World, WorldSource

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


@dataclass(frozen=True, kw_only=True)
class ModuleWorkspace:
    module: Module
    world: World
    missing: tuple[str, ...]
    latest_version: ModuleVersionSummary | None
