"""内置缺省 harness：pydantic-ai Agent + pydantic-ai-harness 能力（20-agents.md §3.2 / §4.8）。

一次 ``run`` = ``Gateway.metered`` 计量会话里的一次 ``Agent.run``：工具循环、输出修复、自动压缩
都算这一条账（INV-9）。中立契约见 ``loop.py``；本文件是它在 pydantic-ai 上的实现，与 ``harness.py``
（技能目录发现，中立）配套。包里 import pydantic-ai / pydantic-ai-harness 的只有本文件（架构测试守护）。

- 请求侧不开启 thinking（``MeteredModel`` 强制）；模型仍返回的思考片段按 ``agents.keep_thinking``
  （缺省开）保留在转录里，但绝不进入事件或上下文（AC-AGT-05）；
- 转录用 pydantic-ai 的 ``ModelMessagesTypeAdapter`` 序列化（前端按 ``kind/parts[].part_kind`` 解析）；
  别的 harness 用自己的格式，trace 只存不解析；
- 失败原样上抛，抛出前把已观察到的请求数、用量与转录填进 ``LoopCapture``。

能力构建（``build_capabilities``）每回合一次，挂到该回合的 ``Agent(capabilities=...)`` 上：

- **技能**（``Skills``）：``harness.skill_libraries`` 发现的 ``SKILL.md``。模型先只看到名字与描述，
  需要时用 ``load_capability`` 加载正文——技能正文不常驻上下文；
- **工具结果外溢**（``ToolOutputLimits`` + ``Spill``）：超长的工具结果只留预览与句柄，模型用
  ``read_tool_result`` 按需回读。外溢存储**只活在这一回合的内存里**（``TurnSpillStore``）：不落盘，
  也不跨回合、跨席位（角色视图里查到的东西不能被别的席位读回，INV-1）；
- **自动压缩**（``TieredCompaction``）：上下文逼近窗口时先清旧的工具结果（内心独白除外），仍超再摘要。
  窗口取模型目录里的值；摘要调用走本回合的计量模型，记在同一条账本里。

跨回合的上下文管理仍归 memory 的 hydration（每回合从头组装提示词），这里只兜住一回合之内的工具循环。
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import AsyncIterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from fireside_llm import Gateway
from fireside_llm._pai import Metering, ensure_outside_write_transaction
from pydantic import BaseModel
from pydantic_ai import Agent, RunContext, Tool, capture_run_messages
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    AgentStreamEvent,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ToolCallPart,
    ToolCallPartDelta,
)
from pydantic_ai.usage import UsageLimits
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness.compaction import ClearToolResults, SummarizingCompaction, TieredCompaction
from pydantic_ai_harness.skills import Skills
from pydantic_ai_harness.tool_output_limits import Band, Spill, ToolOutputLimits, Truncate

from fireside_agents.config import AgentsConfig
from fireside_agents.harness import SkillLibrary, skill_libraries
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult, LoopTool
from fireside_agents.model import HarnessSettings
from fireside_agents.tools import TurnDeps

logger = logging.getLogger(__name__)

#: 压缩时不清的工具结果：内心独白是这个角色此刻的念头，清掉等于失忆。
KEEP_TOOL_RESULTS = frozenset({"inner_monologue"})

SUMMARY_PROMPT = """你在为一位正在演戏的角色整理"刚才这一回合里发生了什么"。下面这段对话会被你的摘要替换，
所以摘要必须带上继续演下去所需的一切。只用中文，按下面的小标题写，没有内容的小标题可以省略：

## 场面
此刻在哪、谁在场、局面如何。

## 已知
这一回合里查到、想起、确认过的事（人名、物件、设定 id 原样保留）。

## 念头与打算
角色此刻的想法和接下来想做什么。

只输出摘要本身，不要开场白，不要代码块。

<messages>
{messages}
</messages>"""


class TurnSpillStore:
    """一回合的外溢存储（``OverflowStore`` 协议）：内存字典，回合结束即丢弃。"""

    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    async def write(self, key: str, data: bytes) -> str:
        self._data[key] = data
        logger.debug("tool output spilled key=%s bytes=%d", key, len(data))
        return key

    async def read(self, handle: str) -> bytes:
        try:
            return self._data[handle]
        except KeyError:
            raise FileNotFoundError(handle) from None


def _skills(lib: SkillLibrary, only: tuple[str, ...] | None) -> Skills | None:
    backend = LocalWorkspaceBackend(lib.root)
    if only is None:
        return Skills(lib.libraries, exclude=sorted(lib.shadowed) or None, workspace=backend)
    picked = sorted(n for n in only if n in lib.names)
    return Skills(lib.libraries, include=picked, workspace=backend) if picked else None


def build_capabilities(
    config: HarnessSettings,
    *,
    role: str,
    skill_roots: Sequence[Path],
    context_window: int,
    supports_tools: bool,
) -> list[AbstractCapability[TurnDeps]]:
    """这一回合的 harness 能力。模型不支持工具调用时只剩压缩（技能与回读都要靠工具）。"""
    caps: list[AbstractCapability[TurnDeps]] = []
    if supports_tools and config.skills:
        for lib in skill_libraries(skill_roots, role):
            skills = _skills(lib, config.skill_names)
            if skills is not None:
                caps.append(skills)
    if supports_tools and config.spill:
        spill = Spill(preview_chars=config.spill_preview_chars, then=Truncate(max_chars=config.spill_over_chars))
        caps.append(ToolOutputLimits(bands=[Band(over=config.spill_over_chars, action=spill)], store=TurnSpillStore()))
    if config.compact:
        caps.append(
            TieredCompaction(
                tiers=[
                    ClearToolResults(
                        max_tokens=1, keep_pairs=config.compact_keep_tool_pairs, exclude_tools=KEEP_TOOL_RESULTS
                    ),
                    SummarizingCompaction(
                        max_messages=1, keep_messages=config.compact_keep_messages, summary_prompt=SUMMARY_PROMPT
                    ),
                ],
                target_fraction=config.compact_target_fraction,
                context_window=context_window,
            )
        )
    return caps


def _strip_thinking(messages: list[ModelMessage]) -> list[ModelMessage]:
    """thinking 关闭保存时，把 ThinkingPart 从将要入库的消息里剔除（事件路径永不接触 thinking）。"""
    out: list[ModelMessage] = []
    for m in messages:
        if isinstance(m, ModelResponse) and any(isinstance(p, ThinkingPart) for p in m.parts):
            m = replace(m, parts=[p for p in m.parts if not isinstance(p, ThinkingPart)])
        out.append(m)
    return out


def bind_tool(tool: LoopTool) -> Tool[TurnDeps]:
    """中立工具 → pydantic-ai ``Tool``。

    pydantic-ai 从函数签名推导参数 schema，所以这里重建一个 ``RunContext`` 首参的签名
    （其余参数原样保留），并同步 ``__annotations__``——``get_type_hints`` 不看 ``__signature__``。
    """
    fn = tool.func
    sig = inspect.signature(fn, eval_str=True)
    neutral = list(sig.parameters.values())
    params = [inspect.Parameter("ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=RunContext[TurnDeps])]
    params.extend(neutral[1:])
    annotations: dict[str, Any] = {
        "ctx": RunContext[TurnDeps],
        "return": sig.return_annotation,
        **{p.name: p.annotation for p in neutral[1:]},
    }

    async def bound(ctx: RunContext[TurnDeps], /, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - 签名重建的垫片：参数形状由中立目录的 schema 决定，这里只负责转发
        return await fn(ctx.deps, *args, **kwargs)

    bound.__signature__ = inspect.Signature(params)  # type: ignore[misc]  函数没有这个声明槽位，运行时约定俗成
    bound.__annotations__ = annotations
    return Tool(bound, takes_ctx=True, name=tool.name, description=tool.description or None, max_retries=1)


class PydanticAiLoop:
    """``loop = "pydantic_ai"``：档案 + 能力现场组装 ``Agent``，一次调用一次 ``run``。"""

    name = "pydantic_ai"

    def __init__(
        self, gateway: Gateway, *, config: AgentsConfig | None = None, skill_roots: Sequence[Path] = ()
    ) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self.skill_roots = tuple(skill_roots)

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        ensure_outside_write_transaction(request.purpose)
        deps = request.deps
        captured: list[ModelMessage] = []
        messages: list[ModelMessage] = []
        output: OutT | None = None
        meter: Metering | None = None
        try:
            with capture_run_messages() as captured:
                async with self.gateway.metered(
                    request.purpose, request.ctx, output_model=request.output_type, max_tokens=request.max_tokens
                ) as m:
                    meter = m
                    capabilities = build_capabilities(
                        request.harness,
                        role=deps.profile.role,
                        skill_roots=self.skill_roots,
                        context_window=m.spec.context_window,
                        supports_tools=m.supports_tools,
                    )
                    agent: Agent[TurnDeps, OutT] = Agent(
                        m.model,
                        output_type=m.output_spec(request.output_type),
                        instructions=request.instructions,
                        deps_type=TurnDeps,
                        tools=[bind_tool(t) for t in request.tools] if m.supports_tools else [],
                        capabilities=capabilities,
                        retries={"tools": 1, "output": 1},
                        end_strategy="early",
                        name=request.name,
                    )
                    limits = UsageLimits(request_limit=request.max_tool_calls + 3)

                    async def observe(_: RunContext[TurnDeps], events: AsyncIterable[AgentStreamEvent]) -> None:
                        await _stream_output(request, events)

                    result = await agent.run(
                        request.prompt,
                        deps=deps,
                        model_settings=m.settings,
                        usage_limits=limits,
                        event_stream_handler=observe if request.on_output is not None else None,
                    )
                    output = result.output
                    messages = result.all_messages()
        finally:
            # metered 的退出过程在成败两条路径都会结算；此处已退出上下文，不能只在成功时读取用量。
            if meter is not None:
                capture.usage = meter.usage
            seen = messages or list(captured)
            capture.requests = sum(1 for msg in seen if isinstance(msg, ModelResponse))
            capture.messages_json = self._serialize(seen)
        if output is None:  # pragma: no cover - 成功路径必有输出；失败路径上面已经抛出
            raise RuntimeError(f"loop {self.name} finished without output")
        return LoopResult(
            output=output, requests=capture.requests, usage=capture.usage, messages_json=capture.messages_json
        )

    # ------------------------------------------------------------ 转录
    def _serialize(self, messages: list[ModelMessage]) -> str | None:
        if not self.config.keep_messages or not messages:
            return None
        try:
            kept = messages if self.config.keep_thinking else _strip_thinking(messages)
            return ModelMessagesTypeAdapter.dump_json(kept).decode("utf-8")
        except Exception:  # noqa: BLE001 - 序列化失败不影响调用
            logger.warning("could not serialize agent messages for trace", exc_info=True)
            return None


async def _stream_output(request: LoopRequest[Any], events: AsyncIterable[AgentStreamEvent]) -> None:
    parts: dict[int, TextPart | ToolCallPart] = {}
    async for event in events:
        request.deps.check_cancel()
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
        if request.on_output is not None:
            if isinstance(part, TextPart):
                request.on_output(part.content)
            elif part.tool_name == "final_result":
                # args_as_json_str 会把未闭合 JSON 包成 INVALID_JSON；增量必须保留原始字符串。
                request.on_output(part.args if isinstance(part.args, str) else part.args_as_json_str())


__all__ = ["KEEP_TOOL_RESULTS", "SUMMARY_PROMPT", "PydanticAiLoop", "TurnSpillStore", "bind_tool", "build_capabilities"]
