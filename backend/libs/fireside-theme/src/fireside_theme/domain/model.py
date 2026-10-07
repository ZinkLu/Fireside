"""版本化主题令牌：只接受受限值，不接受任意 CSS、HTML 或外部资源 URL。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fireside_kernel.ids import ChannelId, ThemeTemplateId
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

logger = logging.getLogger(__name__)
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
ThemeSource = Literal["generated", "template", "custom"]


class ThemeValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ThemePalette(ThemeValue):
    background: HexColor
    surface: HexColor
    panel: HexColor
    text: HexColor
    muted: HexColor
    border: HexColor
    accent: HexColor
    accent_text: HexColor
    danger: HexColor
    success: HexColor
    warning: HexColor
    info: HexColor


class ThemeBackground(ThemeValue):
    kind: Literal["solid", "gradient", "pattern"]
    color: HexColor
    secondary: HexColor
    angle: float = Field(ge=0, le=360)
    pattern: Literal["none", "grain", "grid"]
    opacity: float = Field(ge=0, le=1)


class ThemeSpec(ThemeValue):
    version: Literal[1] = 1
    light: ThemePalette
    dark: ThemePalette
    background: ThemeBackground
    typography: Literal["sans", "serif"] = "sans"
    density: Literal["comfortable", "compact"] = "comfortable"
    radius: Literal["soft", "square", "round"] = "soft"


@dataclass(frozen=True, kw_only=True)
class ThemeTemplate:
    id: ThemeTemplateId
    name: str
    description: str
    spec: ThemeSpec
    builtin: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class StoryTheme:
    channel_id: ChannelId
    template_id: ThemeTemplateId | None
    name: str
    spec: ThemeSpec
    source: ThemeSource
    revision: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class ThemeContext:
    """供生成使用的公开故事素材；从不写入主题、模板或返回给客户端。"""

    channel_id: ChannelId
    title: str
    world_description: str = ""
    public_story: str = ""
