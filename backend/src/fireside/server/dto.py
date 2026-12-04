"""Public API projections."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, JsonValue

from fireside.models.ids import EntityId, WorldId
from fireside.models.world import DocumentMeta, DocumentSource, Entity
from fireside.store.codec import to_jsonable
from fireside.world.service.entities import entity_fingerprint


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


def extended[T](cls: type[T], base: BaseModel, **extra: object) -> T:
    """Extend a model projection with additional fields."""
    values = {name: getattr(base, name) for name in type(base).model_fields}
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
    meta: DocumentMeta | None = None
    fingerprint: str

    @classmethod
    def of(cls, entity: Entity) -> EntityOut:
        return cls(**entity.model_dump(), fingerprint=entity_fingerprint(entity))
