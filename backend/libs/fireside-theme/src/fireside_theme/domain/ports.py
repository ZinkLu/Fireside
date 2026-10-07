"""主题持久化端口与故事素材端口；领域不依赖 Web、ORM 或其他业务包。

``ThemeContextSource`` 不是仓储：它要跨剧本、世界与时间线取"所有席位都看得见的公共内容"，
可见性由 channel 包裁决，所以实现在组合层（``fireside_server``），由组合根绑定。
"""

import logging
from collections.abc import Sequence
from typing import Protocol

from fireside_kernel.ids import ChannelId, ThemeTemplateId
from fireside_kernel.repositories import Repositories

from fireside_theme.domain.model import StoryTheme, ThemeContext, ThemeTemplate

logger = logging.getLogger(__name__)


class ThemeTemplateRepository(Protocol):
    async def get(self, template_id: ThemeTemplateId) -> ThemeTemplate | None: ...
    async def list(self) -> Sequence[ThemeTemplate]: ...
    async def add(self, template: ThemeTemplate) -> None: ...
    async def add_if_absent(self, template: ThemeTemplate) -> None: ...


class StoryThemeRepository(Protocol):
    async def get(self, channel_id: ChannelId) -> StoryTheme | None: ...
    async def add_if_absent(self, theme: StoryTheme) -> None: ...
    async def replace(self, theme: StoryTheme, *, expected_revision: int) -> bool: ...


class ThemeContextSource(Protocol):
    async def get(self, channel_id: ChannelId) -> ThemeContext | None:
        """故事名、世界简介与近期公共叙事；故事不存在时返回 None。"""
        ...


class ThemeRepos(Repositories, Protocol):
    @property
    def theme_templates(self) -> ThemeTemplateRepository: ...
    @property
    def story_themes(self) -> StoryThemeRepository: ...
