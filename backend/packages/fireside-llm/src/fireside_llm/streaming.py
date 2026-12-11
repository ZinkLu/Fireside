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


class _Parts:
    """The text and tool call parts of one streamed response, as far as they have arrived."""

    def __init__(self) -> None:
        self.parts: dict[int, TextPart | ToolCallPart] = {}
        #: The number of the part each index holds now, counting every part the response started.
        self.numbers: dict[int, int] = {}
        self.started = 0

    def apply(self, event: AgentStreamEvent) -> int | None:
        """Apply one stream event; return the index of the part it started or changed, or None."""
        if isinstance(event, PartStartEvent):
            if not isinstance(event.part, TextPart | ToolCallPart):
                # Reasoning or another kind of part replaces whatever this index held.
                self.parts.pop(event.index, None)
                return None
            self.parts[event.index], self.numbers[event.index] = event.part, self.started
            self.started += 1
            return event.index
        if not isinstance(event, PartDeltaEvent) or event.index not in self.parts:
            return None
        part, delta = self.parts[event.index], event.delta
        if isinstance(delta, TextPartDelta) and isinstance(part, TextPart):
            self.parts[event.index] = delta.apply(part)
        elif isinstance(delta, ToolCallPartDelta) and isinstance(part, ToolCallPart):
            updated = delta.apply(part)
            if not isinstance(updated, ToolCallPart):
                return None
            self.parts[event.index] = updated
        else:
            return None
        return event.index


async def forward_output(
    events: AsyncIterable[AgentStreamEvent],
    on_output: Callable[[str], None] | None = None,
    *,
    on_text: Callable[[int, str], None] | None = None,
    check: Callable[[], None] | None = None,
) -> None:
    """Forward the output of one model response as it streams.

    `on_output` receives the cumulative text of the part being written, or the raw arguments of an output tool call.
    `on_text` receives text parts only, each with its own number in this response: every part the response starts gets
    a new one, even at an index an earlier part held, so a caller never reads a new part as the continuation of an
    earlier one.
    """
    stream = _Parts()
    async for event in events:
        if check is not None:
            check()
        index = stream.apply(event)
        if index is None:
            continue
        part = stream.parts[index]
        if isinstance(part, TextPart):
            if on_output is not None:
                on_output(part.content)
            if on_text is not None:
                on_text(stream.numbers[index], part.content)
        elif part.tool_name == OUTPUT_TOOL and on_output is not None:
            # Preserve partial raw JSON. args_as_json_str wraps an incomplete fragment as INVALID_JSON.
            on_output(part.args if isinstance(part.args, str) else part.args_as_json_str())


__all__ = ["OUTPUT_TOOL", "forward_output"]
