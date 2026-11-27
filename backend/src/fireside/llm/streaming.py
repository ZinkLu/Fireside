"""Forward streamed output to observers."""

from __future__ import annotations

from collections.abc import AsyncIterable, Callable

from pydantic_ai.messages import (
    AgentStreamEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
)

OUTPUT_TOOL = "final_result"


async def forward_output(
    events: AsyncIterable[AgentStreamEvent],
    on_output: Callable[[str], None],
    *,
    check: Callable[[], None] | None = None,
) -> None:
    """Forward completed output fragments to the caller."""
    parts: dict[int, TextPart | ToolCallPart] = {}
    async for event in events:
        if check is not None:
            check()
        if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart | ToolCallPart):
            parts[event.index] = event.part
        elif isinstance(event, PartDeltaEvent) and event.index in parts:
            part = parts[event.index]
            if isinstance(event.delta, TextPartDelta) and isinstance(part, TextPart):
                parts[event.index] = event.delta.apply(part)
            elif isinstance(event.delta, ToolCallPartDelta) and isinstance(part, ToolCallPart):
                updated = event.delta.apply(part)
                if isinstance(updated, ToolCallPart):
                    parts[event.index] = updated
        else:
            continue
        part = parts[event.index]
        if isinstance(part, TextPart):
            on_output(part.content)
        elif part.tool_name == OUTPUT_TOOL:
            # Preserve partial raw JSON. args_as_json_str wraps an incomplete fragment as INVALID_JSON.
            on_output(part.args if isinstance(part.args, str) else part.args_as_json_str())


__all__ = ["OUTPUT_TOOL", "forward_output"]
