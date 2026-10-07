"""主题用例；事务由调用方管理。故事保存完整快照，模板分享不会联动改写故事。"""

import logging
from dataclasses import replace

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import ChannelId, ThemeTemplateId, new_theme_template_id

from fireside_theme.domain.generation import FAMILIES, family_spec, generate_spec
from fireside_theme.domain.model import StoryTheme, ThemeSpec, ThemeTemplate
from fireside_theme.domain.ports import StoryThemeRepository, ThemeContextSource, ThemeTemplateRepository

logger = logging.getLogger(__name__)


def _name(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 80:
        raise ValidationError("主题名称需要 1–80 个字符")
    return value


def _conflict(channel_id: ChannelId, revision: int) -> PreconditionFailed:
    return PreconditionFailed(
        ErrorCode.E_THEME_CONFLICT, "主题已更新，请重新载入后再保存", {"channel_id": channel_id, "revision": revision}
    )


class ThemeService(BaseService):
    theme_templates: ThemeTemplateRepository
    story_themes: StoryThemeRepository
    contexts: ThemeContextSource
    clock: Clock

    async def seed_templates(self) -> None:
        now = self.clock.now()
        for family in FAMILIES:
            await self.theme_templates.add_if_absent(
                ThemeTemplate(
                    id=ThemeTemplateId(f"theme_builtin_{family.id}"),
                    name=family.name,
                    description=family.description,
                    spec=family_spec(family),
                    builtin=True,
                    created_at=now,
                    updated_at=now,
                )
            )
        logger.info("builtin theme templates ensured count=%d", len(FAMILIES))

    async def list_templates(self) -> tuple[ThemeTemplate, ...]:
        return tuple(await self.theme_templates.list())

    async def create_template(self, *, name: str, description: str, spec: ThemeSpec) -> ThemeTemplate:
        if len(description) > 500:
            raise ValidationError("主题说明不能超过 500 个字符")
        now = self.clock.now()
        template = ThemeTemplate(
            id=new_theme_template_id(),
            name=_name(name),
            description=description.strip(),
            spec=spec,
            builtin=False,
            created_at=now,
            updated_at=now,
        )
        await self.theme_templates.add(template)
        logger.info("theme template created template=%s", template.id)
        return template

    async def get(self, channel_id: ChannelId) -> StoryTheme | None:
        return await self.story_themes.get(channel_id)

    async def ensure(self, channel_id: ChannelId) -> StoryTheme:
        current = await self.story_themes.get(channel_id)
        if current is not None:
            return current
        context = await self.contexts.get(channel_id)
        if context is None:
            raise NotFound("channel", channel_id)
        name, spec = generate_spec(context)
        now = self.clock.now()
        theme = StoryTheme(
            channel_id=channel_id,
            template_id=None,
            name=name,
            spec=spec,
            source="generated",
            revision=1,
            created_at=now,
            updated_at=now,
        )
        await self.story_themes.add_if_absent(theme)
        logger.info("story theme ensured channel=%s", channel_id)
        return await self.story_themes.get(channel_id) or theme

    async def _replace(self, current: StoryTheme, updated: StoryTheme, expected_revision: int) -> StoryTheme:
        if current.revision != expected_revision:
            raise _conflict(current.channel_id, current.revision)
        updated = replace(updated, revision=current.revision + 1, updated_at=self.clock.now())
        if not await self.story_themes.replace(updated, expected_revision=expected_revision):
            raise _conflict(current.channel_id, current.revision)
        logger.info(
            "story theme updated channel=%s revision=%d source=%s", updated.channel_id, updated.revision, updated.source
        )
        return updated

    async def update(self, channel_id: ChannelId, *, name: str, spec: ThemeSpec, expected_revision: int) -> StoryTheme:
        current = await self.ensure(channel_id)
        return await self._replace(
            current, replace(current, name=_name(name), spec=spec, source="custom"), expected_revision
        )

    async def generate(self, channel_id: ChannelId, *, expected_revision: int | None = None) -> StoryTheme:
        current = await self.get(channel_id)
        if current is None:
            if expected_revision is not None:
                raise _conflict(channel_id, 0)
            return await self.ensure(channel_id)
        if expected_revision is None:
            raise ValidationError("重新生成主题需要当前版本号")
        context = await self.contexts.get(channel_id)
        if context is None:
            raise NotFound("channel", channel_id)
        name, spec = generate_spec(context)
        return await self._replace(
            current, replace(current, template_id=None, name=name, spec=spec, source="generated"), expected_revision
        )

    async def apply(self, channel_id: ChannelId, *, template_id: ThemeTemplateId, expected_revision: int) -> StoryTheme:
        template = await self.theme_templates.get(template_id)
        if template is None:
            raise NotFound("theme_template", template_id)
        current = await self.ensure(channel_id)
        return await self._replace(
            current,
            replace(current, template_id=template.id, name=template.name, spec=template.spec, source="template"),
            expected_revision,
        )
