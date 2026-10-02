"""用例共用：取实体、视图、可见集合。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import cast

from fireside_kernel.errors import NotFound, VisibilityDenied
from fireside_world.application.queries import facts_known_on_lineage
from fireside_world.domain.ports import WorldRepos

from fireside_media.domain.asset import MediaAsset
from fireside_media.domain.ports import MediaRepos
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


def world_view(repos: MediaRepos) -> WorldRepos:
    """调 world 的查询用例：运行时是同一个仓储容器，只是 Protocol 对 ``acts`` / ``channels`` 的声明不同
    （可写属性不变型，结构化子类型对不上），在这里转一下。"""
    return cast(WorldRepos, repos)


async def get_asset_or_404(repos: MediaRepos, asset_id: str) -> MediaAsset:
    a = await repos.media_assets.get(asset_id)
    if a is None:
        logger.info("media asset not found id=%s", asset_id)
        raise NotFound("media", asset_id, "素材不存在")
    return a


async def lineage_for(repos: MediaRepos, act_id: str | None) -> list[str]:
    return list(await repos.acts.lineage_ids(act_id)) if act_id else []


async def known_fact_ids(
    repos: MediaRepos, world_id: str, channel_id: str | None, lineage: list[str], entity_id: str | None
) -> set[str]:
    """``facts_known(effective_facts(world, channel, lineage), entity)`` 的 id 集合（与 fact 同一谓词，D-051）。"""
    # 无主体的角色视图（entity_id=None）只知道公共设定：用一个不存在的 id 求值
    facts = await facts_known_on_lineage(world_view(repos), world_id, channel_id, lineage, entity_id or "")
    return {f.id for f in facts}


async def visible_assets(repos: MediaRepos, world_id: str, view: MediaView) -> frozenset[str]:
    """角色视图的可见素材集合 V（§4.6）；每次现算，不缓存。"""
    lineage = await lineage_for(repos, view.act_id)
    avatars = [e.avatar_ref for e in await repos.entities.list(world_id)]
    bindings = list(await repos.media_bindings.for_world(world_id))
    known: set[str] = set()
    if any(b.target.kind == "fact" for b in bindings):
        known = await known_fact_ids(repos, world_id, view.channel_id, lineage, view.entity_id)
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


async def is_visible(repos: MediaRepos, asset: MediaAsset, view: MediaView) -> bool:
    if not view.restricted:
        return True
    if asset.world_id is None:  # 全局素材只用于主体头像，恒可见
        return True
    return asset.id in await visible_assets(repos, asset.world_id, view)


async def require_visible(repos: MediaRepos, asset: MediaAsset, view: MediaView) -> None:
    if not await is_visible(repos, asset, view):
        logger.info("media visibility denied asset=%s entity=%s", asset.id, view.entity_id)
        raise VisibilityDenied("这个视角看不到这份素材", {"asset_id": asset.id})


__all__ = [
    "AUTHOR_VIEW",
    "MediaView",
    "get_asset_or_404",
    "is_visible",
    "known_fact_ids",
    "lineage_for",
    "require_visible",
    "visible_assets",
    "world_view",
]
