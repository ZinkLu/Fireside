"""用例共用：取实体、视图、可见集合。"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fireside_kernel.errors import NotFound, VisibilityDenied
from fireside_world.application.queries import facts_known_on_lineage

from fireside_media.domain.asset import MediaAsset
from fireside_media.domain.ports import MediaUow
from fireside_media.domain.visibility import visible_asset_ids

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class MediaView:
    """读取视角。``restricted=False`` = 作者视图（全知）；角色视图给出 ``entity_id`` 与所在剧本 / 幕。

    server 把 ``fireside_access.ViewContext`` 映射成它：``as_seat`` → 席位的 entity_id、channel、当前幕。
    """

    restricted: bool = False
    entity_id: str | None = None
    channel_id: str | None = None
    act_id: str | None = None

    @staticmethod
    def author() -> MediaView:
        return MediaView()

    @staticmethod
    def role(entity_id: str | None, *, channel_id: str | None = None, act_id: str | None = None) -> MediaView:
        return MediaView(restricted=True, entity_id=entity_id, channel_id=channel_id, act_id=act_id)


AUTHOR_VIEW = MediaView()


def get_asset_or_404(uow: MediaUow, asset_id: str) -> MediaAsset:
    a = uow.media_assets.get(asset_id)
    if a is None:
        raise NotFound("media", asset_id, "素材不存在")
    return a


def lineage_for(uow, act_id: str | None) -> list[str]:
    return list(uow.acts.lineage_ids(act_id)) if act_id else []


def visible_assets(uow: MediaUow, world_id: str, view: MediaView) -> frozenset[str]:
    """角色视图的可见素材集合 V（§4.6）；每次现算，不缓存。"""
    lineage = lineage_for(uow, view.act_id)
    avatars = [e.avatar_ref for e in uow.entities.list(world_id)]
    bindings = list(uow.media_bindings.for_world(world_id))
    known: set[str] = set()
    if any(b.target.kind == "fact" for b in bindings):
        known = {f.id for f in facts_known_on_lineage(uow, world_id, view.channel_id, lineage, view.entity_id)}  # type: ignore[arg-type]
    v = visible_asset_ids(
        avatar_refs=avatars,
        bindings=bindings,
        entity_id=view.entity_id,
        channel_id=view.channel_id,
        lineage=lineage,
        known_fact_ids=known,
    )
    logger.debug(
        "visible_assets world=%s entity=%s channel=%s act=%s → %d",
        world_id,
        view.entity_id,
        view.channel_id,
        view.act_id,
        len(v),
    )
    return v


def is_visible(uow: MediaUow, asset: MediaAsset, view: MediaView) -> bool:
    if not view.restricted:
        return True
    if asset.world_id is None:  # 全局素材只用于主体头像，恒可见
        return True
    return asset.id in visible_assets(uow, asset.world_id, view)


def require_visible(uow: MediaUow, asset: MediaAsset, view: MediaView) -> None:
    if not is_visible(uow, asset, view):
        logger.info("media visibility denied asset=%s entity=%s", asset.id, view.entity_id)
        raise VisibilityDenied("这个视角看不到这份素材", {"asset_id": asset.id})


__all__ = [
    "AUTHOR_VIEW",
    "MediaView",
    "get_asset_or_404",
    "is_visible",
    "lineage_for",
    "require_visible",
    "visible_assets",
]
