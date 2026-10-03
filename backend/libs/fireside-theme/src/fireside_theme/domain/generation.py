"""离线、可复现的故事主题生成；只从公开内容提取色调，不调用模型。"""

import colorsys
import hashlib
import logging
from dataclasses import dataclass
from typing import Literal

from fireside_theme.domain.model import ThemeBackground, ThemeContext, ThemePalette, ThemeSpec

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class ThemeFamily:
    id: str
    name: str
    description: str
    hue: float
    keywords: tuple[str, ...]
    serif: bool = False


FAMILIES: tuple[ThemeFamily, ...] = (
    ThemeFamily(
        id="harbor",
        name="海港",
        description="蓝灰色与柔和渐变",
        hue=210,
        keywords=("海", "港", "雨", "雾", "冰", "雪", "ocean", "sea", "rain", "harbor"),
    ),
    ThemeFamily(
        id="forest",
        name="森林",
        description="绿色与细纹背景",
        hue=150,
        keywords=("森", "林", "树", "山", "自然", "forest", "wood", "garden"),
    ),
    ThemeFamily(
        id="ember",
        name="炉火",
        description="暖铜色与纸面质感",
        hue=28,
        keywords=("火", "沙", "沙漠", "古", "城", "desert", "fire", "kingdom"),
        serif=True,
    ),
    ThemeFamily(
        id="nebula",
        name="星云",
        description="紫色与网格背景",
        hue=270,
        keywords=("星", "宇宙", "梦", "魔", "space", "star", "magic", "dream"),
    ),
    ThemeFamily(
        id="rose",
        name="花园",
        description="玫瑰色与柔和渐变",
        hue=340,
        keywords=("花", "恋", "爱", "浪漫", "rose", "love", "romance"),
        serif=True,
    ),
)


def _hex(hue: float, saturation: float, lightness: float) -> str:
    rgb = colorsys.hls_to_rgb((hue % 360) / 360, lightness, saturation)
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)


def _palette(hue: float, *, dark: bool) -> ThemePalette:
    if dark:
        return ThemePalette(
            background=_hex(hue, 0.16, 0.095),
            surface=_hex(hue, 0.15, 0.135),
            panel=_hex(hue, 0.16, 0.18),
            text=_hex(hue, 0.12, 0.93),
            muted=_hex(hue, 0.10, 0.69),
            border=_hex(hue, 0.12, 0.30),
            accent=_hex(hue, 0.55, 0.72),
            accent_text=_hex(hue, 0.30, 0.12),
            danger="#f39595",
            success="#88cfa2",
            warning="#e5c477",
            info="#89b9ee",
        )
    return ThemePalette(
        background=_hex(hue, 0.22, 0.965),
        surface=_hex(hue, 0.20, 0.99),
        panel=_hex(hue, 0.23, 0.935),
        text=_hex(hue, 0.23, 0.15),
        muted=_hex(hue, 0.13, 0.39),
        border=_hex(hue, 0.13, 0.79),
        accent=_hex(hue, 0.48, 0.34),
        accent_text="#ffffff",
        danger="#a33030",
        success="#23683c",
        warning="#825b0b",
        info="#285f9e",
    )


def family_spec(family: ThemeFamily, *, hue_offset: float = 0, angle: float = 135) -> ThemeSpec:
    hue = family.hue + hue_offset
    pattern: Literal["none", "grain", "grid"] = "none"
    if family.id in ("forest", "ember"):
        pattern = "grain"
    elif family.id == "nebula":
        pattern = "grid"
    return ThemeSpec(
        light=_palette(hue, dark=False),
        dark=_palette(hue, dark=True),
        background=ThemeBackground(
            kind="pattern" if pattern != "none" else "gradient",
            color=_hex(hue, 0.44, 0.55),
            secondary=_hex(hue + 35, 0.37, 0.50),
            angle=angle,
            pattern=pattern,
            opacity=0.10,
        ),
        typography="serif" if family.serif else "sans",
    )


def generate_spec(context: ThemeContext) -> tuple[str, ThemeSpec]:
    content = f"{context.title}\n{context.world_description}\n{context.public_story}".lower()
    digest = hashlib.sha256(content.encode("utf-8")).digest()
    scores = [sum(content.count(keyword) for keyword in family.keywords) for family in FAMILIES]
    family = (
        FAMILIES[max(range(len(scores)), key=lambda i: scores[i])]
        if any(scores)
        else FAMILIES[digest[0] % len(FAMILIES)]
    )
    # 相同素材总是相同结果；标题变化也会产生独立但克制的颜色变化。
    spec = family_spec(family, hue_offset=(digest[1] / 255 - 0.5) * 16, angle=float(100 + digest[2] % 81))
    return f"{family.name}主题", spec
