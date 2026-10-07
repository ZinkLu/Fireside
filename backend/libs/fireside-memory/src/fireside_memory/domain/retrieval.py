"""已知设定排序与可见历史原文检索（06-memory.md §4.3）。纯函数。

1. 自身设定（主语或宾语是自己）固定在前，按出生深度降序；
2. 其余按相关度降序（嵌入余弦，或词法回退）；
3. 平局按 fact id 字典序（确定性）。
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from fireside_kernel.ids import ActId, EntityId, EventId, FactId
from fireside_kernel.text import normalize_statement

from fireside_memory.domain.context import FactView, HistoryExcerpt, HistoryRecall, HydratedContext
from fireside_memory.domain.segment import EventView

_LATIN_WORD = re.compile(r"[a-z0-9]+")


def is_own(f: FactView, entity_id: EntityId) -> bool:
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


def lexical_scores(query: str, facts: Sequence[FactView]) -> dict[FactId, float]:
    """词法回退：查询与语句的词项重叠数（归一化）。"""
    q = _terms(query)
    out: dict[FactId, float] = {}
    for f in facts:
        s = _terms(f.statement)
        out[f.id] = (len(q & s) / math.sqrt(len(s))) if q and s else 0.0
    return out


def rank_known_facts(facts: Sequence[FactView], entity_id: EntityId, scores: Mapping[FactId, float]) -> list[FactView]:
    own = sorted((f for f in facts if is_own(f, entity_id)), key=lambda f: (-(f.born_depth or 0), f.id))
    rest = sorted((f for f in facts if not is_own(f, entity_id)), key=lambda f: (-scores.get(f.id, 0.0), f.id))
    return own + rest


@dataclass(frozen=True, kw_only=True)
class HistoryCandidates:
    eligible_count: int = 0
    ranked: tuple[HistoryExcerpt, ...] = ()


def rank_history_events(
    query: str, events: Sequence[EventView], *, current_act_id: ActId, depth: Mapping[ActId, int]
) -> HistoryCandidates:
    """只接受已通过可见性查询的事件；按原文词项检索，不依赖摘要或已采纳事实。"""
    query_terms = _terms(query)
    seen: set[EventId] = set()
    eligible = 0
    scored: list[tuple[float, int, HistoryExcerpt]] = []
    for index, event in enumerate(events):
        if event.act_id == current_act_id or event.kind not in {"speech", "action", "narration", "adjudication_result"}:
            continue
        if event.id in seen:
            continue
        seen.add(event.id)
        eligible += 1
        terms = _terms(f"{event.speaker or ''}：{event.text}")
        overlap = query_terms & terms
        if overlap:
            scored.append(
                (
                    len(overlap) / math.sqrt(len(terms)),
                    index,
                    HistoryExcerpt(event=event, act_depth=depth[event.act_id]),
                )
            )
    scored.sort(key=lambda item: (-item[0], item[1]))
    return HistoryCandidates(eligible_count=eligible, ranked=tuple(excerpt for _, _, excerpt in scored))


def select_history_recall(
    candidates: HistoryCandidates,
    *,
    base: HydratedContext,
    token_limit: int,
    event_limit: int,
    context_limit: int,
    count: Callable[[str], int],
) -> HistoryRecall | None:
    """只占既有上下文的余量；逐条保留原文，不为补充重新压缩或调用模型。"""
    if token_limit <= 0 or event_limit <= 0 or candidates.eligible_count == 0:
        return None
    result = HistoryRecall(candidate_count=candidates.eligible_count, matched_count=len(candidates.ranked))

    def fits(recall: HistoryRecall) -> bool:
        return (
            count(recall.as_text()) <= token_limit
            and count(replace(base, history_recall=recall).as_text()) <= context_limit
        )

    if not fits(result):
        return None
    for excerpt in candidates.ranked:
        proposed = replace(
            result,
            excerpts=tuple(sorted((*result.excerpts, excerpt), key=lambda e: (e.act_depth, e.event.seq, e.event.id))),
        )
        if fits(proposed):
            result = proposed
            if len(result.excerpts) == event_limit:
                break
    return result
