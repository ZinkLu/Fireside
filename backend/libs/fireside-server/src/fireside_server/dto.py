"""Public API projections."""

from __future__ import annotations

from dataclasses import asdict, fields
from typing import Any

from fireside_kernel.ids import EntityId, WorldId
from fireside_store.codec import to_jsonable
from fireside_world.application.entities import entity_fingerprint
from fireside_world.domain.model import DocumentSource, Entity
from pydantic import BaseModel, JsonValue


def j(obj: object) -> Any:  # noqa: ANN401 - The projection may be any JSON value.
    """Convert domain values to a JSON representation."""
    if obj is None:
        return None
    if isinstance(obj, (list, tuple)):
        return [j(x) for x in obj]
    if isinstance(obj, dict):
        return {k: j(v) for k, v in obj.items()}
    if isinstance(obj, (str, int, float, bool)):
        return obj
    return to_jsonable(obj)


def extended[T](cls: type[T], base: object, **extra: object) -> T:
    """Extend a dataclass projection with additional fields."""
    values = {item.name: getattr(base, item.name) for item in fields(base)}  # type: ignore[arg-type] - The source is a dataclass instance.
    return cls(**values, **extra)


class EntityOut(BaseModel):
    id: EntityId
    container_id: WorldId
    name: str
    doc_type: str
    aliases: tuple[str, ...]
    summary: str
    avatar_ref: str | None
    attributes: dict[str, JsonValue]
    body_markdown: str
    source: DocumentSource | None = None
    fingerprint: str

    @classmethod
    def of(cls, entity: Entity) -> EntityOut:
        return cls(**asdict(entity), fingerprint=entity_fingerprint(entity))
