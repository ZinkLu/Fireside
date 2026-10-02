"""fireside-world：世界、实体、角色档案、设定、终止记录、图派生（design/10-backend/03-world.md）。

依赖：fireside-kernel。守护：INV-4 / INV-6 / INV-7 / INV-8。
"""

from fireside_world.domain.model import (
    CharacterProfile,
    Entity,
    Fact,
    FactDraft,
    FactTermination,
    Knowledge,
    Origin,
    Provenance,
    World,
)
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry, PredicateSpec

__all__ = [
    "DEFAULT_REGISTRY",
    "CharacterProfile",
    "Entity",
    "Fact",
    "FactDraft",
    "FactTermination",
    "Knowledge",
    "Origin",
    "PredicateRegistry",
    "PredicateSpec",
    "Provenance",
    "World",
]
