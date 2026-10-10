"""可读层禁用词扫描（06-glossary.md §7；测试 V-8a / T-EXP-12 用）。

词表与纯文本匹配在 ``fireside_kernel.glossary``（单一事实来源，kernel 测试守护与设计文档同步）；
本模块只补 HTML 可见文本的剥离。正式例外：GM notes 标题允许出现 "GM"。HTML 标签、属性、
样式、脚本与 Markdown 锚点注释不属于可读文本，扫描前剥离。
"""

from __future__ import annotations

import re

from fireside_kernel.glossary import FORBIDDEN_TERMS, find_forbidden_text

__all__ = ["FORBIDDEN_TERMS", "find_forbidden", "visible_text"]

_SCRIPT = re.compile(r"<script.*?</script>", re.S | re.I)
_STYLE = re.compile(r"<style.*?</style>", re.S | re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_TAG = re.compile(r"<[^>]+>")


def visible_text(rendered: str) -> str:
    """剥离脚本、样式、注释与标签，只留读者看得到的文字。"""
    t = _SCRIPT.sub(" ", rendered)
    t = _STYLE.sub(" ", t)
    t = _COMMENT.sub(" ", t)
    return _TAG.sub(" ", t)


def find_forbidden(rendered: str, *, extra_allowed: tuple[str, ...] = ()) -> list[str]:
    """渲染结果 → 命中的禁用词（先剥 HTML，再交给共享词表扫描）。"""
    return find_forbidden_text(visible_text(rendered), extra_allowed=extra_allowed)
