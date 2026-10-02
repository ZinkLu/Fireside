"""可读层禁用词（06-glossary.md §7 的技术词部分；测试 V-8a / T-EXP-12 用）。

正式例外：GM notes 标题允许出现 "GM"。HTML 标签、属性、样式与 Markdown 锚点注释不属于可读文本，扫描前剥离。
"""

from __future__ import annotations

import re

FORBIDDEN_TERMS: tuple[str, ...] = (
    "commit",
    "branch",
    "HEAD",
    "merge",
    "cherry-pick",
    "diff",
    "checkout",
    "channel",
    "sub-channel",
    "子channel",
    "instance",
    "实例",
    "hydrate",
    "hydration",
    "权限矩阵",
    "permission matrix",
    "fact",
    "event",
    "归属层",
    "layer",
    "prompt",
    "token",
    "context",
    "LLM",
    "模型",
    "分数",
    "评分",
    "评级",
    "星级",
    "百分比质量",
    "score",
    "rating",
    "grade",
)

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_STYLE = re.compile(r"<style.*?</style>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")


def visible_text(rendered: str) -> str:
    """剥离注释、样式与标签，只留读者看得到的文字。"""
    t = _STYLE.sub(" ", rendered)
    t = _COMMENT.sub(" ", t)
    return _TAG.sub(" ", t)


def find_forbidden(rendered: str, *, extra_allowed: tuple[str, ...] = ()) -> list[str]:
    text = visible_text(rendered)
    low = text.lower()
    hits: list[str] = []
    for term in FORBIDDEN_TERMS:
        if term in extra_allowed:
            continue
        if term.isascii():
            if re.search(r"(?<![a-z])" + re.escape(term.lower()) + r"(?![a-z])", low):
                hits.append(term)
        elif term in text:
            hits.append(term)
    return hits
