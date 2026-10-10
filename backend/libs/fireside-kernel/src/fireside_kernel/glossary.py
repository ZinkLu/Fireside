"""界面禁用词表与纯文本扫描（06-glossary.md §7 的技术词部分；V-8a 共享词表）。

单一事实来源是 ``design/00-foundation/06-glossary.md`` §7；本表与文档的一致性由
``fireside-kernel/tests/test_glossary.py`` 守护，改词表必须两边同步改。
正式例外（模型 / 字符 / GM / 事件 / 上下文 / 素材库模型显示名）登记在 §7 的例外清单，
由各使用方按语境放行（``extra_allowed``），不在词表里删词。
「好 / 差」（作为对作品的判断）是语义级判定，无法机械扫描，由评审把关。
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
    "ref",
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


def find_forbidden_text(text: str, *, extra_allowed: tuple[str, ...] = ()) -> list[str]:
    """在纯文本里找禁用词，返回命中的词表项。

    英文词按词边界匹配并覆盖常见复数 / 变形（channels、facts、tokens、layers…）；
    中文词按子串匹配。``extra_allowed`` 按语境放行个别词条（§7 登记的例外）。
    """
    low = text.lower()
    hits: list[str] = []
    for term in FORBIDDEN_TERMS:
        if term in extra_allowed:
            continue
        if term.isascii():
            if re.search(r"(?<![a-z_])" + re.escape(term.lower()) + r"(?:es|s|ed|ing)?(?![a-z])", low):
                hits.append(term)
        elif term in text:
            hits.append(term)
    return hits
