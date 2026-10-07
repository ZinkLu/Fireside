"""用例共用：取实体、视图、可见集合。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, VisibilityDenied
from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId, MediaAssetId, WorldId
from fireside_world.domain.ports import EntityRepository

from fireside_media.domain.asset import MediaAsset
from fireside_media.domain.ports import MediaActReader, MediaAssetRepository, MediaBindingRepository
from fireside_media.domain.visibility import visible_asset_ids

if TYPE_CHECKING:
    from fireside_world.application.queries import WorldQueryService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class MediaView:
    """读取视角。``restricted=False`` = 作者视图（全知）；角色视图给出 ``entity_id`` 与所在剧本 / 幕。

    server 把 ``fireside_access.ViewContext`` 映射成它：``as_seat`` → 席位的 entity_id、channel、当前幕。
    """

    restricted: bool = False
    entity_id: EntityId | None = None
    channel_id: ChannelId | None = None
    act_id: ActId | None = None

    @staticmethod
    def author() -> MediaView:
        return MediaView()

    @staticmethod
    def role(
        entity_id: EntityId | None, *, channel_id: ChannelId | None = None, act_id: ActId | None = None
    ) -> MediaView:
        return MediaView(restricted=True, entity_id=entity_id, channel_id=channel_id, act_id=act_id)


AUTHOR_VIEW = MediaView()


class MediaCommonService(BaseService):
    """用例共用：取素材、所在谱系、可见集合（与 fact 同一谓词，D-051）。"""

    acts: MediaActReader
    entities: EntityRepository
    media_assets: MediaAssetRepository
    media_bindings: MediaBindingRepository
    world_query_service: WorldQueryService

    async def get_asset_or_404(self, asset_id: MediaAssetId) -> MediaAsset:
        a = await self.media_assets.get(asset_id)
        if a is None:
            logger.info("media asset not found id=%s", asset_id)
            raise NotFound("media", asset_id, "素材不存在")
        return a

    async def lineage_for(self, act_id: ActId | None) -> list[ActId]:
        return list(await self.acts.lineage_ids(act_id)) if act_id else []

    async def known_fact_ids(
        self, world_id: WorldId, channel_id: ChannelId | None, lineage: list[ActId], entity_id: EntityId | None
    ) -> set[FactId]:
        """``facts_known(effective_facts(world, channel, lineage), entity)`` 的 id 集合（与 fact 同一谓词，D-051）。"""
        if entity_id is None:
            facts = await self.world_query_service.effective_on_lineage(world_id, channel_id, lineage)
            return {f.id for f in facts if f.knowledge.scope == "common"}
        facts = await self.world_query_service.facts_known_on_lineage(world_id, channel_id, lineage, entity_id)
        return {f.id for f in facts}

    async def visible_assets(self, world_id: WorldId, view: MediaView) -> frozenset[MediaAssetId]:
        """角色视图的可见素材集合 V（§4.6）；每次现算，不缓存。"""
        lineage = await self.lineage_for(view.act_id)
        avatars = [e.avatar_ref for e in await self.entities.list(world_id)]
        bindings = list(await self.media_bindings.for_world(world_id))
        known: set[FactId] = set()
        if any(b.target.kind == "fact" for b in bindings):
            known = await self.known_fact_ids(world_id, view.channel_id, lineage, view.entity_id)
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

    async def is_visible(self, asset: MediaAsset, view: MediaView) -> bool:
        if not view.restricted:
            return True
        if asset.world_id is None:  # 全局素材只用于主体头像，恒可见
            return True
        return asset.id in await self.visible_assets(asset.world_id, view)

    async def require_visible(self, asset: MediaAsset, view: MediaView) -> None:
        if not await self.is_visible(asset, view):
            logger.info("media visibility denied asset=%s entity=%s", asset.id, view.entity_id)
            raise VisibilityDenied("这个视角看不到这份素材", {"asset_id": asset.id})


__all__ = ["AUTHOR_VIEW", "MediaCommonService", "MediaView"]
