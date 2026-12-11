"""Public API projections."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fireside_docs.body_images import extract_body_asset_ids
from pydantic import BaseModel, Field, JsonValue

from fireside_authoring.service.entities import entity_fingerprint
from fireside_media.variants import image_view
from fireside_models.ids import EntityId, MediaAssetId, WorldId
from fireside_models.media import ImageView
from fireside_models.world import DocumentMeta, DocumentSource, Entity
from fireside_store.codec import to_jsonable
from fireside_store.repos.media import MediaAssetRepository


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
    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)

    @classmethod
    def of(cls, entity: Entity, *, images: dict[MediaAssetId, ImageView] | None = None) -> EntityOut:
        return cls(**entity.model_dump(), fingerprint=entity_fingerprint(entity), images=images or {})


async def body_images(media_assets: MediaAssetRepository, *markdowns: str) -> dict[MediaAssetId, ImageView]:
    """Batch-resolve ImageViews for standalone body image asset IDs across one or more Markdown bodies."""
    ids: set[MediaAssetId] = set()
    for markdown in markdowns:
        if markdown:
            ids.update(MediaAssetId(aid) for aid in extract_body_asset_ids(markdown))
    if not ids:
        return {}
    assets = await media_assets.get_many(ids)
    return {asset.id: view for asset in assets if (view := image_view(asset)) is not None}


async def entity_out_list(media_assets: MediaAssetRepository, entities: Sequence[Entity]) -> list[EntityOut]:
    """Project a list of entities with viewer-scoped body image maps in one batch query."""
    views = await body_images(media_assets, *(entity.body_markdown for entity in entities))
    out: list[EntityOut] = []
    for entity in entities:
        refs = extract_body_asset_ids(entity.body_markdown)
        scoped = {MediaAssetId(aid): views[MediaAssetId(aid)] for aid in refs if MediaAssetId(aid) in views}
        out.append(EntityOut.of(entity, images=scoped))
    return out
