"""预算装填与降级（06-memory.md §4.4，AC-MEM-05）。计数（同步、纯计算）与压缩（async，可能调模型）通过参数注入。

放入顺序：档案 → 已知设定（≤ facts_share）→ 信念 → 当前幕原文（不截断）→ 近段独白 → 远段。
每次判断按与 HydratedContext 相同的完整渲染计数，包含标题与分隔符；历史原文补充只使用装填后的余量。
超出时依次：
  a. 丢最旧的远段，被丢的连续区间压成一块再尝试放入（``far_compacted`` / ``far_dropped``）
  b. 近段由独白降级为蒸馏原文（``near_distilled``），再一起压缩（``near_compacted``）
  c. 截已知设定，保留自身设定（``facts_truncated``）
  d. 当前幕原文本身超预算：最早若干回合压成一块（``current_act_compacted``）
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace

from fireside_kernel.ids import FactId

from fireside_memory.domain.context import BLOCK_SEPARATOR, FactView, MemoryBlock, render_context_parts
from fireside_memory.domain.segment import EventView

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class Budget:
    model_id: str
    context_window: int
    reserve_for_output: int = 1024
    facts_share: float = 0.25
    near_segments: int = 3


@dataclass(frozen=True, kw_only=True)
class FillResult:
    known_facts: tuple[FactView, ...]
    beliefs: tuple[str, ...]
    blocks: tuple[MemoryBlock, ...]
    recent: tuple[EventView, ...]
    truncated: tuple[str, ...]
    inner_thoughts: tuple[str, ...] = ()
    tokens_by_block: dict[str, int] = field(default_factory=dict)

    @property
    def tokens_total(self) -> int:
        return sum(self.tokens_by_block.values())


def fact_line(f: FactView) -> str:
    return f"- {f.statement}"


def belief_line(b: str) -> str:
    return f"- {b}"


async def fill_budget(  # noqa: C901 - 逐步降级的算法，拆开反而难以对照设计 §4.4
    *,
    profile_text: str,
    facts: Sequence[FactView],
    own_fact_ids: frozenset[FactId],
    beliefs: Sequence[str],
    recent: Sequence[EventView],
    blocks: Sequence[MemoryBlock],
    budget: Budget,
    count: Callable[[str], int],
    compact: Callable[[Sequence[MemoryBlock]], Awaitable[MemoryBlock]],
    compact_current: Callable[[Sequence[EventView]], Awaitable[MemoryBlock]] | None = None,
    inner_thoughts: Sequence[str] = (),
) -> FillResult:
    truncated: list[str] = []

    def fcost(items: Sequence[FactView]) -> int:
        return sum(count(fact_line(f)) for f in items)

    def bcost(items: Sequence[MemoryBlock]) -> int:
        return sum(count(b.as_text()) for b in items)

    def ecost(items: Sequence[EventView]) -> int:
        return sum(count(e.line()) for e in items)

    profile_tokens = count(profile_text)
    avail = budget.context_window - budget.reserve_for_output - profile_tokens
    if avail < 0:
        logger.warning("profile alone exceeds budget window=%d profile=%d", budget.context_window, profile_tokens)
        avail = 0

    # 2. 已知设定：按排序取前缀，≤ avail × facts_share
    cap_f = int(avail * budget.facts_share)
    chosen: list[FactView] = []
    used_f = 0
    for f in facts:
        c = count(fact_line(f))
        if used_f + c > cap_f:
            break
        chosen.append(f)
        used_f += c

    # 3. 信念：全部；超出则截尾
    kept_beliefs: list[str] = []
    used_b = 0
    for b in beliefs:
        c = count(belief_line(b))
        if used_f + used_b + c > avail:
            truncated.append("beliefs_truncated")
            break
        kept_beliefs.append(b)
        used_b += c

    # 4. 当前幕原文：全部
    cur = list(recent)

    n = max(budget.near_segments, 0)
    near: list[MemoryBlock] = list(blocks[-n:]) if n else []
    far = list(blocks[: len(blocks) - len(near)])
    cur_block: list[MemoryBlock] = []
    inner = list(inner_thoughts)

    def icost() -> int:
        return count("【我心里想过】\n" + "\n".join(f"- {t}" for t in inner) + "\n\n") if inner else 0

    def serialized_tokens() -> int:
        return count(
            BLOCK_SEPARATOR.join(
                render_context_parts(
                    profile_text=profile_text,
                    facts=chosen,
                    beliefs=kept_beliefs,
                    blocks=far + near + cur_block,
                    recent=cur,
                    inner_thoughts=inner,
                )
            )
        )

    def fits() -> bool:
        return serialized_tokens() <= budget.context_window - budget.reserve_for_output

    # 独白与其他块共用预算；超出时先舍弃较旧的独白，保留原始事件和可重算记忆。
    if not fits() and inner:
        truncated.append("inner_thoughts_truncated")
        while not fits() and inner:
            inner.pop(0)

    # a. 远段：丢最旧的直到放得下，被丢区间压成一块再尝试放入
    if not fits() and far:
        truncated.append("far_compacted")
        dropped: list[MemoryBlock] = []
        placed = False
        while far:
            dropped.append(far.pop(0))
            c = await compact(list(dropped))
            far.insert(0, c)
            if fits():
                placed = True
                break
            far.pop(0)
        if not placed:
            truncated.append("far_dropped")
        logger.debug("budget step a: dropped=%d placed=%s", len(dropped), placed)

    # b. 近段：独白 → 蒸馏原文 → 一起压缩
    if not fits() and near:
        truncated.append("near_distilled")
        near = [
            replace(b, text=b.distilled, form="distilled") if b.distilled and b.form == "monologue" else b for b in near
        ]
        if not fits():
            truncated.append("near_compacted")
            near = [await compact(near)]
        logger.debug("budget step b: near=%d fits=%s", len(near), fits())

    # c. 截已知设定（保留自身设定）
    if not fits():
        before = len(chosen)
        i = len(chosen) - 1
        while not fits() and i >= 0:
            if chosen[i].id not in own_fact_ids:
                chosen.pop(i)
            i -= 1
        if len(chosen) != before:
            truncated.append("facts_truncated")
        logger.debug("budget step c: facts %d → %d", before, len(chosen))

    # 仍超出：记忆块从最旧开始舍弃（当前幕原文优先）
    if not fits() and (far or near):
        truncated.append("memory_dropped")
        while not fits() and (far or near):
            (far or near).pop(0)

    # d. 当前幕原文本身超预算
    if not fits() and compact_current is not None and len(cur) > 1:
        truncated.append("current_act_compacted")
        whole = list(cur)
        for k in range(1, len(whole)):
            cur_block = [await compact_current(whole[:k])]
            cur = whole[k:]
            if fits():
                break
        logger.warning("current act compacted: %d earliest turn(s) folded", len(whole) - len(cur))

    if not fits():
        truncated.append("over_budget")
        logger.warning("hydration still over budget after all degradations window=%d", budget.context_window)

    final_blocks = tuple(far + near + cur_block)
    tokens = {
        "profile": profile_tokens,
        "known_facts": fcost(chosen),
        "beliefs": used_b,
        "recent_raw_events": ecost(cur),
        "memory_segments": bcost(final_blocks),
        "inner_thoughts": icost(),
    }
    # 整体 tokenization 与分块计数不必可加；差额包含标题、分隔符及边界合并，可能为负。
    tokens["serialization_adjustment"] = serialized_tokens() - sum(tokens.values())
    if truncated:
        logger.info("budget degradations: %s (window=%d)", truncated, budget.context_window)
    return FillResult(
        known_facts=tuple(chosen),
        beliefs=tuple(kept_beliefs),
        blocks=final_blocks,
        recent=tuple(cur),
        truncated=tuple(truncated),
        inner_thoughts=tuple(inner),
        tokens_by_block=tokens,
    )
