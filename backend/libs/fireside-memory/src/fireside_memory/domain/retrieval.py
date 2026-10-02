"""已知设定的检索与排序（06-memory.md §4.3）。纯函数：接收向量或词法得分。

1. 自身设定（主语或宾语是自己）固定在前，按出生深度降序；
2. 其余按相关度降序（嵌入余弦，或词法回退）；
3. 平局按 fact id 字典序（确定性）。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence

from fireside_kernel.text import normalize_statement

from fireside_memory.domain.context import FactView

_LATIN_WORD = re.compile(r"[a-z0-9]+")


def is_own(f: FactView, entity_id: str) -> bool:
    t = f.structured
    return bool(t and (t.subject == entity_id or t.object_entity == entity_id))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _terms(text: str) -> set[str]:
    """CJK 用字二元组，拉丁用词；零依赖、确定性。"""
    t = normalize_statement(text)
    out = set(_LATIN_WORD.findall(t))
    cjk = [c for c in t if "㐀" <= c <= "鿿"]
    out |= {cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)}
    return out


def lexical_scores(query: str, facts: Sequence[FactView]) -> dict[str, float]:
    """词法回退：查询与语句的词项重叠数（归一化）。"""
    q = _terms(query)
    out: dict[str, float] = {}
    for f in facts:
        s = _terms(f.statement)
        out[f.id] = (len(q & s) / math.sqrt(len(s))) if q and s else 0.0
    return out


def rank_known_facts(facts: Sequence[FactView], entity_id: str, scores: Mapping[str, float]) -> list[FactView]:
    own = sorted((f for f in facts if is_own(f, entity_id)), key=lambda f: (-(f.born_depth or 0), f.id))
    rest = sorted((f for f in facts if not is_own(f, entity_id)), key=lambda f: (-scores.get(f.id, 0.0), f.id))
    return own + rest
