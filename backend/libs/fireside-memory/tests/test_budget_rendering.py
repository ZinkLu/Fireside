"""装填边界必须以最终上下文文本为准，包括空块标题与块间分隔符。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace

import pytest
from fireside_kernel.ids import ActId, EntityId, EventId, FactId, SeatId

from fireside_memory.domain.budget import Budget, FillResult, fill_budget
from fireside_memory.domain.context import FactView, HydratedContext, MemoryBlock, ProfileBlock
from fireside_memory.domain.segment import EventView


def _context(*, populated: bool = False) -> HydratedContext:
    return HydratedContext(
        seat_id=SeatId("seat_reader"),
        entity_id=EntityId("ent_reader"),
        act_id=ActId("act_current"),
        upto_seq=1,
        profile_block=ProfileBlock(entity_id=EntityId("ent_reader"), name="读者"),
        known_facts=(FactView(id=FactId("fct_key"), statement="钥匙属于王明"),) if populated else (),
        beliefs=("门可能还锁着",) if populated else (),
        memory_segments=(_memory(1, "我看见他把钥匙收进衣袋。"),) if populated else (),
        recent_raw_events=(_event(1, "王明走到门边。"),) if populated else (),
        inner_thoughts=("我先等他开门。",) if populated else (),
    )


def _memory(depth: int, text: str) -> MemoryBlock:
    return MemoryBlock(act_id=ActId(f"act_{depth}"), act_depth=depth, scope_label="主场", text=text)


def _event(seq: int, text: str) -> EventView:
    return EventView(id=EventId(f"evt_{seq}"), act_id=ActId("act_current"), seq=seq, kind="action", text=text)


async def _unexpected_compact(blocks: Sequence[MemoryBlock]) -> MemoryBlock:
    raise AssertionError(f"不应压缩记忆：{len(blocks)} 段")


async def _unexpected_current(events: Sequence[EventView]) -> MemoryBlock:
    raise AssertionError(f"不应压缩本幕原文：{len(events)} 条")


async def _fill(
    context: HydratedContext,
    *,
    limit: int,
    count: Callable[[str], int] = len,
    near_segments: int = 3,
    compact: Callable[[Sequence[MemoryBlock]], Awaitable[MemoryBlock]] = _unexpected_compact,
) -> FillResult:
    # 非零输出预留，确保比较的是输入额度而非整个窗口。
    reserve = 17
    return await fill_budget(
        profile_text=context.profile_block.as_text(),
        facts=context.known_facts,
        own_fact_ids=frozenset(f.id for f in context.known_facts),
        beliefs=context.beliefs,
        recent=context.recent_raw_events,
        blocks=context.memory_segments,
        inner_thoughts=context.inner_thoughts,
        budget=Budget(
            model_id="test",
            context_window=limit + reserve,
            reserve_for_output=reserve,
            facts_share=1,
            near_segments=near_segments,
        ),
        count=count,
        compact=compact,
        compact_current=_unexpected_current,
    )


def _rendered(context: HydratedContext, result: FillResult) -> str:
    return replace(
        context,
        known_facts=result.known_facts,
        beliefs=result.beliefs,
        memory_segments=result.blocks,
        recent_raw_events=result.recent,
        inner_thoughts=result.inner_thoughts,
    ).as_text()


def _legacy_content_size(context: HydratedContext) -> int:
    """旧算法所计内容，用于证明回归样本只因序列化开销越界。"""
    inner = context.inner_thoughts
    return (
        len(context.profile_block.as_text())
        + sum(len(f"- {fact.statement}") for fact in context.known_facts)
        + sum(len(f"- {belief}") for belief in context.beliefs)
        + sum(len(block.as_text()) for block in context.memory_segments)
        + sum(len(event.line()) for event in context.recent_raw_events)
        + (len("【我心里想过】\n" + "\n".join(f"- {thought}" for thought in inner) + "\n\n") if inner else 0)
    )


@pytest.mark.parametrize("populated", [False, True], ids=["empty-sections", "all-sections"])
async def test_exact_rendered_boundary_keeps_every_block_without_compaction(populated: bool) -> None:
    context = _context(populated=populated)
    text = context.as_text()
    if not populated:
        assert text == "【档案】\n名字：读者\n\n【我知道的】\n\n\n【我以为】\n\n\n【记忆】\n\n\n【本幕】\n"

    result = await _fill(context, limit=len(text))

    assert result.truncated == ()
    assert _rendered(context, result) == text
    assert result.tokens_total == len(text)
    assert sum(result.tokens_by_block.values()) == len(text)
    assert result.tokens_by_block["serialization_adjustment"] > 0


async def test_serialization_overflow_discards_old_inner_before_memory_or_current_events() -> None:
    context = replace(
        _context(populated=True), inner_thoughts=("旧想法：我可以先去问门卫。", "新想法：我还是在门边等。")
    )
    limit = len(context.as_text()) - 1
    assert _legacy_content_size(context) <= limit < len(context.as_text())

    result = await _fill(context, limit=limit)

    assert result.truncated == ("inner_thoughts_truncated",)
    assert result.inner_thoughts == context.inner_thoughts[1:]
    assert result.known_facts == context.known_facts
    assert result.beliefs == context.beliefs
    assert result.blocks == context.memory_segments
    assert result.recent == context.recent_raw_events
    assert result.tokens_total == len(_rendered(context, result)) <= limit


async def test_serialization_overflow_compacts_far_before_near_memory() -> None:
    far = _memory(1, "旧事件的细节。" * 10)
    near = replace(_memory(2, "近幕独白保留完整。" * 5), distilled="近幕蒸馏")
    context = replace(_context(populated=True), memory_segments=(far, near), inner_thoughts=())
    limit = len(context.as_text()) - 1
    assert _legacy_content_size(context) <= limit < len(context.as_text())
    calls: list[tuple[MemoryBlock, ...]] = []
    compacted = replace(far, text="旧事", form="compacted")

    async def compact(blocks: Sequence[MemoryBlock]) -> MemoryBlock:
        calls.append(tuple(blocks))
        return compacted

    result = await _fill(context, limit=limit, near_segments=1, compact=compact)

    assert calls == [(far,)]
    assert result.truncated == ("far_compacted",)
    assert result.blocks == (compacted, near)
    assert result.known_facts == context.known_facts
    assert result.recent == context.recent_raw_events
    assert result.tokens_total == len(_rendered(context, result)) <= limit


@pytest.mark.parametrize("with_event", [False, True], ids=["profile", "single-current-event"])
async def test_irreducible_serialization_overflow_is_explicit_and_preserves_source(with_event: bool) -> None:
    context = _context()
    if with_event:
        context = replace(context, recent_raw_events=(_event(1, "不能截掉这条原始动作。" * 12),))
    else:
        context = replace(context, profile_block=replace(context.profile_block, persona="必须保留的档案。" * 12))
    limit = _legacy_content_size(context)
    assert limit < len(context.as_text())

    result = await _fill(context, limit=limit)

    assert result.truncated == ("over_budget",)
    assert result.recent == context.recent_raw_events
    assert _rendered(context, result) == context.as_text()
    assert result.tokens_total == len(context.as_text()) > limit


async def test_non_additive_counter_can_have_negative_serialization_adjustment() -> None:
    # 每次计数单独向上取整；许多短条目的合计比完整文本计数更大。
    def count(text: str) -> int:
        return (len(text) + 63) // 64

    context = replace(
        _context(populated=True),
        known_facts=tuple(FactView(id=FactId(f"fct_{i}"), statement=f"事实{i}") for i in range(20)),
        beliefs=tuple(f"猜测{i}" for i in range(20)),
        memory_segments=tuple(_memory(i + 1, "记忆") for i in range(3)),
        recent_raw_events=tuple(_event(i + 1, "动作") for i in range(3)),
    )

    result = await _fill(context, limit=100, count=count)

    assert result.truncated == ()
    assert _rendered(context, result) == context.as_text()
    assert result.tokens_by_block["serialization_adjustment"] < 0
    assert result.tokens_total == sum(result.tokens_by_block.values()) == count(context.as_text())
