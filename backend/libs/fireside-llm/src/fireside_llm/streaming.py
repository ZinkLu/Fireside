"""pydantic-ai 流式事件 → 当前模型响应的累计输出（D-070）。

网关的无工具调用与内置 loop（``fireside_agents``）共用：只转发普通文本与结构化输出工具（``final_result``）
参数的原始字符串，不转发其他工具的参数与思考片段。回调只观察，不能写入领域状态。
"""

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
    """逐个事件累计文本或输出工具参数，每变一次把这部分的全文交给 ``on_output``；``check`` 在每个事件前调用。"""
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
            # args_as_json_str 会把未闭合 JSON 包成 INVALID_JSON；增量必须保留原始字符串。
            on_output(part.args if isinstance(part.args, str) else part.args_as_json_str())


__all__ = ["OUTPUT_TOOL", "forward_output"]
