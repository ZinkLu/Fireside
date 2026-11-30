from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fireside.models.ids import EntityId, WorldId, new_entity_id
from fireside.models.module import ModuleCast
from fireside.models.world import Entity, TreeNode


@dataclass(frozen=True, kw_only=True)
class WorldCopy:
    entities: tuple[Entity, ...]
    mapping: Mapping[EntityId, EntityId]


def copy_world_content(entities: Sequence[Entity], world_id: WorldId) -> WorldCopy:
    mapping = {entity.id: new_entity_id() for entity in entities}
    return WorldCopy(
        entities=tuple(
            entity.model_copy(update={"id": mapping[entity.id], "container_id": world_id}) for entity in entities
        ),
        mapping=mapping,
    )


def remap_cast(cast: Sequence[ModuleCast], mapping: Mapping[EntityId, EntityId]) -> tuple[ModuleCast, ...]:
    return tuple(m.model_copy(update={"entity_id": mapping[m.entity_id]}) for m in cast if m.entity_id in mapping)


def remap_file_tree(tree: Sequence[TreeNode], mapping: Mapping[EntityId, EntityId]) -> tuple[TreeNode, ...]:
    str_map = {str(old): str(new) for old, new in mapping.items()}
    out: list[TreeNode] = []
    for node in tree:
        if node.kind == "folder":
            out.append(node)
        elif node.id in str_map:
            out.append(node.model_copy(update={"id": str_map[node.id]}))
    return tuple(out)
