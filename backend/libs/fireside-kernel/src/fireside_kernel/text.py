"""零 LLM 文本工具（10-backend/01-kernel.md §4.6）。"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from fireside_kernel.ids import EntityId

_SENTENCE_END = "。．.！!？?"
_WS = re.compile(r"\s+")


def normalize_statement(s: str) -> str:
    """NFKC → 去首尾空白、折叠空白 → 去句末终止符 → 拉丁小写（CJK 不变）。幂等。"""
    t = unicodedata.normalize("NFKC", s or "")
    t = _WS.sub(" ", t).strip()
    while t and t[-1] in _SENTENCE_END:
        t = t[:-1].rstrip()
    return t.lower()


def statement_hash(s: str) -> str:
    return hashlib.sha256(normalize_statement(s).encode("utf-8")).hexdigest()[:32]


def normalize_name(s: str) -> str:
    """名字唯一性比较用：NFKC + casefold + 去空白。"""
    return _WS.sub("", unicodedata.normalize("NFKC", s or "")).casefold()


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Mention:
    entity_id: EntityId
    start: int
    end: int
    surface: str


def _is_latin_word(s: str) -> bool:
    return all(c.isascii() and (c.isalnum() or c in " -'_") for c in s)


def find_mentions(text: str, lexicon: Mapping[str, EntityId], *, min_len: int = 1) -> list[Mention]:
    """在 ``text`` 中找词表表面形式（name / alias → entity_id）。

    - 长度降序做最长匹配，重叠时取最长、同长取先出现；
    - CJK 不要求词边界；纯拉丁 / 数字表面形式要求两侧非字母数字；
    - 拉丁按 casefold 比较。
    """
    if not text or not lexicon:
        return []
    folded = text.casefold()
    surfaces = sorted(
        ((s, eid) for s, eid in lexicon.items() if s and len(s) >= min_len),
        key=lambda x: (-len(x[0]), x[0]),
    )
    taken = [False] * len(text)
    out: list[Mention] = []
    for surface, eid in surfaces:
        needle = surface.casefold()
        latin = _is_latin_word(surface)
        start = 0
        while True:
            i = folded.find(needle, start)
            if i < 0:
                break
            j = i + len(needle)
            start = i + 1
            if any(taken[i:j]):
                continue
            if latin:
                before = folded[i - 1] if i > 0 else " "
                after = folded[j] if j < len(folded) else " "
                if before.isalnum() or after.isalnum():
                    continue
            for k in range(i, j):
                taken[k] = True
            out.append(Mention(eid, i, j, text[i:j]))
    out.sort(key=lambda m: m.start)
    return out


_CN_DIGITS = "零一二三四五六七八九"


def cn_number(n: int) -> str:
    """1 → 一，10 → 十，12 → 十二，21 → 二十一，105 → 一百零五。"""
    if n < 0:
        return "负" + cn_number(-n)
    if n < 10:
        return _CN_DIGITS[n]
    if n < 20:
        return "十" + (_CN_DIGITS[n % 10] if n % 10 else "")
    if n < 100:
        return _CN_DIGITS[n // 10] + "十" + (_CN_DIGITS[n % 10] if n % 10 else "")
    if n < 1000:
        rest = n % 100
        head = _CN_DIGITS[n // 100] + "百"
        if rest == 0:
            return head
        if rest < 10:
            return head + "零" + _CN_DIGITS[rest]
        if rest < 20:
            return head + "一" + cn_number(rest)
        return head + cn_number(rest)
    return str(n)


def act_no_zh(depth: int) -> str:
    """幕号：``第十二幕``。"""
    return f"第{cn_number(depth)}幕"
