"""Streamed output reaches observers part by part, and a new part is never read as an earlier one's continuation."""

from __future__ import annotations

from collections.abc import AsyncIterator

from pydantic_ai.messages import (
    AgentStreamEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
)

from fireside_llm.streaming import OUTPUT_TOOL, forward_output


async def _events(*events: AgentStreamEvent) -> AsyncIterator[AgentStreamEvent]:
    for event in events:
        yield event


async def test_each_text_part_gets_its_own_number_even_at_an_index_an_earlier_part_held():
    texts: list[tuple[int, str]] = []
    outputs: list[str] = []
    await forward_output(
        _events(
            PartStartEvent(index=0, part=TextPart("Let me")),
            PartDeltaEvent(index=0, delta=TextPartDelta(" check.")),
            PartStartEvent(index=1, part=ToolCallPart("read_doc", '{"ref": ')),
            PartDeltaEvent(index=1, delta=ToolCallPartDelta(args_delta='"Mara"}')),
            # A new part at a used index is a part of its own.
            PartStartEvent(index=0, part=TextPart("<narr")),
            PartDeltaEvent(index=0, delta=TextPartDelta("ation>Rain.")),
            # Reasoning replaces whatever its index held: its deltas and any stale text there never reach an observer.
            PartStartEvent(index=0, part=ThinkingPart("hmm")),
            PartDeltaEvent(index=0, delta=ThinkingPartDelta(content_delta=" more")),
            PartDeltaEvent(index=0, delta=TextPartDelta(" stale")),
        ),
        outputs.append,
        on_text=lambda number, text: texts.append((number, text)),
    )
    assert texts == [(0, "Let me"), (0, "Let me check."), (2, "<narr"), (2, "<narration>Rain.")]
    assert outputs == ["Let me", "Let me check.", "<narr", "<narration>Rain."]


async def test_text_observers_never_see_an_output_tool_call():
    texts: list[tuple[int, str]] = []
    outputs: list[str] = []
    await forward_output(
        _events(
            PartStartEvent(index=0, part=ToolCallPart(OUTPUT_TOOL, '{"speech": "Hi')),
            PartDeltaEvent(index=0, delta=ToolCallPartDelta(args_delta='."}')),
        ),
        outputs.append,
        on_text=lambda number, text: texts.append((number, text)),
    )
    assert texts == [] and outputs == ['{"speech": "Hi', '{"speech": "Hi."}']
