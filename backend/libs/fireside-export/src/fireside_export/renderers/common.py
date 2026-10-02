"""渲染器共用的小工具（纯函数，无 IO）。"""

from __future__ import annotations

import re
from collections.abc import Mapping

from fireside_export.domain.tree import SceneHeader

_UNSAFE = re.compile(r"[\\/:*?\"<>|\s]+")


def slug(text: str, default: str = "export") -> str:
    """文件名用：保留中文，去掉路径与空白字符。"""
    s = _UNSAFE.sub("-", (text or "").strip()).strip("-.")
    return s[:80] or default


def ascii_slug(text: str, default: str = "fireside-module") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:60] or default


def scene_line(h: SceneHeader, s: Mapping[str, str]) -> str:
    """场次页头：``夜 · 内 · 城南酒馆``。"""
    setting = s.get(f"setting.{h.setting}", h.setting) if h.setting else None
    parts = [p for p in (h.time, setting, h.place) if p]
    return " · ".join(parts)
