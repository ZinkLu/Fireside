"""故事配色的素材来源（``fireside_theme.ThemeContextSource`` 的实现，组合根绑定）。

主题包与剧本 / 世界 / 时间线同层、互不依赖，所以在组合层把三者拼起来：故事名、世界简介，
以及正传上最近几幕里所有席位都看得见的公共叙事。可见性由 channel 的 ``shared_events`` 裁决（INV-1），
私聊、内心独白、导演备注、受限受众、弃稿与其它平行线都不进入配色。
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from fireside_channel.domain.model import EventKind
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import ActId, ChannelId
from fireside_theme import ThemeContext

if TYPE_CHECKING:
    from fireside_channel.application import ChannelQueryService, ChannelService
    from fireside_timeline.application import TimelineService
    from fireside_world.application import WorldService

logger = logging.getLogger(__name__)

#: 算作故事正文的事件类型；裁定过程、请求与系统消息不参与配色。
STORY_KINDS: Final[frozenset[EventKind]] = frozenset({"narration", "speech", "action", "degraded_summary"})
RECENT_ACTS: Final = 8
RECENT_EVENTS: Final = 40


class StoryThemeContextSource(BaseService):
    channel_service: ChannelService
    world_service: WorldService
    timeline_service: TimelineService
    channel_query_service: ChannelQueryService

    async def get(self, channel_id: ChannelId) -> ThemeContext | None:
        try:
            channel = await self.channel_service.get_channel(channel_id)
        except NotFound:
            return None
        world = await self.world_service.get_world(channel.world_id)
        events = await self.channel_query_service.shared_events(
            channel_id, await self._recent_canon_acts(channel_id), kinds=STORY_KINDS
        )
        texts = [e.content.text[:1000] for e in events[-RECENT_EVENTS:]]
        logger.debug("theme context channel=%s public_events=%d", channel_id, len(texts))
        return ThemeContext(
            channel_id=channel_id,
            title=channel.title,
            world_description=world.description[:4000],
            public_story="\n".join(texts)[:12000],
        )

    async def _recent_canon_acts(self, channel_id: ChannelId) -> list[ActId]:
        """正传上最近几幕（含当前草稿）；还没有版本线的旧故事没有正文。"""
        try:
            timeline = await self.timeline_service.get_timeline(channel_id)
        except NotFound:
            return []
        if timeline.canon_branch_id is None:
            return []
        lineage = await self.timeline_service.branch_lineage(timeline.canon_branch_id)
        return [act.id for act in lineage[-RECENT_ACTS:]]
