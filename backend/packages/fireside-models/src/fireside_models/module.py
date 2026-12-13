"""Modules, their content and versions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Self

from pydantic import Field, ModelWrapValidatorHandler, PrivateAttr, model_validator

from fireside_models.base import FrozenModel
from fireside_models.ids import EntityId, MediaAssetId, ModuleId, ModuleVersionId, RuleSnapshotId, WorldId
from fireside_models.media import StageFrame
from fireside_models.world import CharacterSeat, Entity, TreeNode, World, WorldSource


class Module(FrozenModel):
    id: ModuleId
    world_id: WorldId
    title: str
    seed: str = ""
    rules: str = ""
    source_world_id: WorldId | None = None
    sources: tuple[WorldSource, ...] = ()
    front_page_id: EntityId
    cover_ref: MediaAssetId | None = None
    revision: int = 1
    created_at: datetime
    updated_at: datetime


class FrontPageCard(FrozenModel):
    """The small public projection saved alongside a version's documents."""

    description: str
    cover_ref: MediaAssetId | None
    stage_frame: StageFrame | None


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
    #: Unset cover_ref is omitted from `model_dump()` so existing content hashes and frozen rows stay byte-identical.
    cover_ref: MediaAssetId | None = Field(default=None, exclude_if=lambda v: v is None)
    front_page_id: EntityId | None = Field(default=None, exclude_if=lambda v: v is None)
    front_page_card: FrontPageCard | None = Field(default=None, exclude_if=lambda v: v is None)
    entities: tuple[Entity, ...] = ()
    file_tree: tuple[TreeNode, ...] = ()
    #: Seat order of a frozen version that stored a cast; it is not serialized, so content hashes stay unchanged.
    _cast_order: tuple[EntityId, ...] = PrivateAttr(default=())

    @model_validator(mode="wrap")
    @classmethod
    def _lift_retired_cast(cls, data: Any, handler: ModelWrapValidatorHandler[Self]) -> Self:  # noqa: ANN401
        """Read frozen versions that stored the cast beside their documents, keeping the cast's seat order."""
        if not isinstance(data, dict) or "cast" not in data:
            return handler(data)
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
        content = handler(values)
        content._cast_order = tuple(EntityId(entity_id) for entity_id in roles)
        return content

    @property
    def play_entities(self) -> tuple[Entity, ...]:
        return tuple(entry for entry in self.entities if entry.doc_type != "table_ui")

    def play_entity(self, entity_id: EntityId) -> Entity | None:
        doc = self.entity(entity_id)
        return doc if doc and doc.doc_type != "table_ui" else None

    def entity(self, entity_id: EntityId) -> Entity | None:
        return next((entry for entry in self.entities if entry.id == entity_id), None)

    @property
    def introduction(self) -> str:
        if self.front_page_id is None:
            return self.seed  # Versions predating title pages displayed this field in the lobby.
        page = self.play_entity(self.front_page_id)
        return page.body_markdown if page else ""

    @property
    def characters(self) -> tuple[Entity, ...]:
        return tuple(entry for entry in self.entities if entry.doc_type == "character")

    @property
    def seated(self) -> tuple[tuple[Entity, CharacterSeat], ...]:
        """Seated characters with their roles.

        A frozen version that stored a cast keeps the cast's order; other content follows the file tree. A character
        missing from the tree still keeps its seat after the ordered ones, as Markdown export keeps such documents.
        """
        by_id = {entry.id: entry for entry in self.entities}
        tree = [EntityId(node.id) for node in self.file_tree if node.kind == "file"]
        order = dict.fromkeys((*self._cast_order, *tree, *by_id))
        seated: list[tuple[Entity, CharacterSeat]] = []
        for entity_id in order:
            entry = by_id.get(entity_id)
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
