"""抽取提示词资源（11-import.md §4.1 prompts/）。"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=16)
def load(name: str) -> str:
    """读包内提示词（小文件，进程内缓存，只在首次调用时读盘）。"""
    return (resources.files("fireside_import") / "prompts" / f"{name}.md").read_text(encoding="utf-8")
