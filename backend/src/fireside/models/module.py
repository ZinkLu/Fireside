"""Modules, their content and versions."""

from __future__ import annotations

from datetime import datetime

from pydantic import model_validator

from fireside.models.base import FrozenModel
from fireside.models.ids import EntityId, ModuleId, ModuleVersionId, RuleSnapshotId, WorldId
from fireside.models.world import CharacterSeat, Entity, TreeNode, World, WorldSource


class Module(FrozenModel):
    id: ModuleId
    world_id: WorldId
    title: str
    seed: str = ""
    rules: str = ""
    source_world_id: WorldId | None = None
    sources: tuple[WorldSource, ...] = ()
    revision: int = 1
    created_at: datetime
    updated_at: datetime


class ModuleContent(FrozenModel):
    title: str
    seed: str = ""
    rules: str = ""
    rule_snapshot_id: RuleSnapshotId | None = None
    source_world_id: WorldId | None = None
    sources: tuple[WorldSource, ...] = ()
    world_name: str = ""
    world_description: str = ""
    license_note: str | None = None
    entities: tuple[Entity, ...] = ()
    file_tree: tuple[TreeNode, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _lift_retired_cast(cls, data: object) -> object:
        """Read frozen versions that stored the cast beside their documents."""
        if not isinstance(data, dict) or "cast" not in data:
            return data
        values = {key: value for key, value in data.items() if key != "cast"}
        roles = {
            member["entity_id"]: member.get("role") if member.get("role") in ("player", "npc") else "player"
            for member in data["cast"] or ()
            if isinstance(member, dict) and "entity_id" in member
        }
        values["entities"] = tuple(
            {**entity, "meta": {"seat": roles[entity["id"]]}}
            if isinstance(entity, dict) and entity.get("doc_type") == "character" and entity.get("id") in roles
            else entity
            for entity in values.get("entities", ())
        )
        return values

    def entity(self, entity_id: EntityId) -> Entity | None:
        return next((entry for entry in self.entities if entry.id == entity_id), None)

    @property
    def characters(self) -> tuple[Entity, ...]:
        return tuple(entry for entry in self.entities if entry.doc_type == "character")

    @property
    def seated(self) -> tuple[tuple[Entity, CharacterSeat], ...]:
        """Seated characters with their roles, in file tree order."""
        by_id = {entry.id: entry for entry in self.entities}
        seated: list[tuple[Entity, CharacterSeat]] = []
        for node in self.file_tree:
            entry = by_id.get(EntityId(node.id)) if node.kind == "file" else None
            seat = entry.seat if entry is not None and entry.doc_type == "character" else None
            if entry is not None and seat is not None:
                seated.append((entry, seat))
        return tuple(seated)


class ModuleVersion(FrozenModel):
    id: ModuleVersionId
    module_id: ModuleId
    number: int
    label: str
    fingerprint: str
    content: ModuleContent
    created_at: datetime


class ModuleVersionSummary(FrozenModel):
    id: ModuleVersionId
    module_id: ModuleId
    number: int
    label: str
    fingerprint: str
    created_at: datetime


class ModuleWorkspace(FrozenModel):
    module: Module
    world: World
    missing: tuple[str, ...]
    latest_version: ModuleVersionSummary | None
