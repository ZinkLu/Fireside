"""主题持久化与公开故事投影端口；领域不依赖 Web、ORM 或其他业务包。"""

import logging
from collections.abc import Sequence
from typing import Protocol

from fireside_kernel.repositories import Repositories

from fireside_theme.domain.model import StoryTheme, ThemeContext, ThemeTemplate

logger = logging.getLogger(__name__)


class ThemeTemplateRepository(Protocol):
    async def get(self, template_id: str) -> ThemeTemplate | None: ...
    async def list(self) -> Sequence[ThemeTemplate]: ...
    async def add(self, template: ThemeTemplate) -> None: ...
    async def add_if_absent(self, template: ThemeTemplate) -> None: ...


class StoryThemeRepository(Protocol):
    async def get(self, channel_id: str) -> StoryTheme | None: ...
    async def add_if_absent(self, theme: StoryTheme) -> None: ...
    async def replace(self, theme: StoryTheme, *, expected_revision: int) -> bool: ...


class ThemeContextRepository(Protocol):
    async def get(self, channel_id: str) -> ThemeContext | None: ...


class ThemeRepos(Repositories, Protocol):
    @property
    def theme_templates(self) -> ThemeTemplateRepository: ...
    @property
    def story_themes(self) -> StoryThemeRepository: ...
    @property
    def theme_contexts(self) -> ThemeContextRepository: ...
