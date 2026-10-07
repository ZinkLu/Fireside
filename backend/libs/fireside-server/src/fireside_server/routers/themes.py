"""共享主题模板和故事主题；作者可编辑，席位只能读取自己的故事主题。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends
from fireside_kernel.errors import VisibilityDenied
from fireside_kernel.ids import ChannelId, ThemeTemplateId
from fireside_theme import StoryTheme, ThemeSpec, ThemeTemplate
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from fireside_server.container import Container
from fireside_server.deps import View, author_view, ensure_view_channel, get_container, theme_service, view_dep, write

if TYPE_CHECKING:
    from fireside_theme.application import ThemeService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["themes"])
ThemeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class ThemeTemplateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: ThemeName
    description: str = Field(default="", max_length=500)
    spec: ThemeSpec


class ThemeUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: ThemeName
    spec: ThemeSpec
    expected_revision: int = Field(ge=1)


class ThemeApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    template_id: ThemeTemplateId = Field(min_length=1, max_length=100)
    expected_revision: int = Field(ge=1)


class ThemeGenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int | None = Field(default=None, ge=1)


@router.get("/themes/templates", operation_id="themes_templates_list")
async def list_templates(
    svc: ThemeService = Depends(theme_service),
    _: View = Depends(author_view),
) -> tuple[ThemeTemplate, ...]:
    return await svc.list_templates()


@router.post("/themes/templates", status_code=201, operation_id="themes_templates_create")
async def create_template(
    body: ThemeTemplateIn,
    c: Container = Depends(get_container),
    svc: ThemeService = Depends(theme_service),
    _: View = Depends(author_view),
) -> ThemeTemplate:
    async with write(c):
        return await svc.create_template(name=body.name, description=body.description, spec=body.spec)


@router.get("/channels/{channel_id}/theme", operation_id="themes_story_get")
async def get_story_theme(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    svc: ThemeService = Depends(theme_service),
    view: View = Depends(view_dep),
) -> StoryTheme:
    ensure_view_channel(view, channel_id)
    if not view.is_author and view.channel_id != channel_id:
        raise VisibilityDenied("这部剧本不在你的视角里")
    theme = await svc.get(channel_id)
    if theme is not None:
        return theme
    # 旧故事懒初始化；短事务内再次读取并 INSERT ON CONFLICT，不覆盖同时到达的作者编辑。
    async with write(c):
        return await svc.ensure(channel_id)


@router.put("/channels/{channel_id}/theme", operation_id="themes_story_update")
async def update_story_theme(
    channel_id: ChannelId,
    body: ThemeUpdateIn,
    c: Container = Depends(get_container),
    svc: ThemeService = Depends(theme_service),
    _: View = Depends(author_view),
) -> StoryTheme:
    async with write(c):
        return await svc.update(channel_id, name=body.name, spec=body.spec, expected_revision=body.expected_revision)


@router.post("/channels/{channel_id}/theme/generate", operation_id="themes_story_generate")
async def generate_story_theme(
    channel_id: ChannelId,
    body: ThemeGenerateIn,
    c: Container = Depends(get_container),
    svc: ThemeService = Depends(theme_service),
    _: View = Depends(author_view),
) -> StoryTheme:
    async with write(c):
        return await svc.generate(channel_id, expected_revision=body.expected_revision)


@router.post("/channels/{channel_id}/theme/apply", operation_id="themes_story_apply")
async def apply_story_theme(
    channel_id: ChannelId,
    body: ThemeApplyIn,
    c: Container = Depends(get_container),
    svc: ThemeService = Depends(theme_service),
    _: View = Depends(author_view),
) -> StoryTheme:
    async with write(c):
        return await svc.apply(channel_id, template_id=body.template_id, expected_revision=body.expected_revision)
