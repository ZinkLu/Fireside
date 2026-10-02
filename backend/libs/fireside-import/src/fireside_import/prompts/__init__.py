"""抽取提示词资源（11-import.md §4.1 prompts/）。"""

from __future__ import annotations

from importlib import resources


def load(name: str) -> str:
    return (resources.files("fireside_import") / "prompts" / f"{name}.md").read_text(encoding="utf-8")
