"""§7 禁用词表 ↔ 代码词表的同步守护（「文档即规范」：直接解析 06-glossary.md）。"""

import re
from pathlib import Path

from fireside_kernel.glossary import FORBIDDEN_TERMS, RETIRED_TERMS, find_retired_text

DESIGN = Path(__file__).resolve().parents[4] / "design" / "00-foundation" / "06-glossary.md"


def _documented_terms() -> set[str]:
    """取 §7 词表围栏块里的条目：去掉括注（如 ``event（作为术语；…）``）后按逗号切分。"""
    text = DESIGN.read_text(encoding="utf-8")
    block = re.search(r"## 7\. .*?```\n(.*?)```", text, re.S)
    assert block, "06-glossary.md §7 词表围栏块缺失"
    entries: set[str] = set()
    for raw in block.group(1).split(","):
        term = re.split(r"[（(]", raw.strip(), maxsplit=1)[0].strip()
        if term:
            entries.add(term)
    # 语义判定项无法机械扫描，不进代码词表（见 fireside_kernel.glossary 模块注释）。
    entries.discard("好/差")
    return entries


def test_forbidden_terms_match_glossary_doc():
    documented = _documented_terms()
    assert documented == set(FORBIDDEN_TERMS), (
        f"§7 与代码词表漂移：文档独有 {sorted(documented - set(FORBIDDEN_TERMS))}，"
        f"代码独有 {sorted(set(FORBIDDEN_TERMS) - documented)}"
    )


def _documented_retired() -> dict[str, str]:
    """取 §7.1 弃用说法表的前两列（弃用 → 改用）。"""
    text = DESIGN.read_text(encoding="utf-8")
    section = re.search(r"## 7\.1 .*?(?=\n## )", text, re.S)
    assert section, "06-glossary.md §7.1 弃用说法表缺失"
    rows: dict[str, str] = {}
    for line in section.group(0).splitlines():
        if not line.startswith("| ") or line.startswith("| 弃用 ") or re.fullmatch(r"\|[-| ]+\|", line):
            continue
        old, new = (cell.strip() for cell in line.split("|")[1:3])
        rows[old] = new
    return rows


def test_retired_terms_match_glossary_doc():
    assert _documented_retired() == RETIRED_TERMS, "§7.1 与 fireside_kernel.glossary.RETIRED_TERMS 漂移，两边要同步改"


def test_find_retired_text():
    assert find_retired_text("请在设置里填一把钥匙") == ["钥匙"]
    assert find_retired_text("这条平行线已经有一幕草稿") == ["平行线"]
    assert find_retired_text("打开世界 Wiki") == ["Wiki"]
    assert find_retired_text("EntityWiki 组件") == []
    assert find_retired_text("这条故事线已经有一幕草稿") == []
