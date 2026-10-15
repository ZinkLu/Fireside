"""Claude Agent SDK harness（``loop = "claude_sdk"``，可选依赖 ``fireside-agents[claude]``）。

经 Claude Code CLI 跑工具循环：一次 ``run`` = 一次 ``query`` 会话（新会话，回合结束即弃，INV-2）。

- **工具**：关闭 Claude Code 内置工具（``tools=[]``），中立目录经工具桥（``_mcp_bridge``，与 Codex /
  Kimi Code / OpenCode 同一个）以 stdio MCP 服务器 ``fireside`` 登记（``McpStdioServerConfig``）；
  ``allowed_tools`` 只放行这批 ``mcp__fireside__*``，``setting_sources=[]`` + ``strict_mcp_config``
  不加载本机的 Claude 设置；关掉工具搜索（``ENABLE_TOOL_SEARCH=false``），工具直接出现在模型的工具列表里；
  客户端的 MCP 工具超时（``MCP_TOOL_TIMEOUT``）不短于宿主的单次超时。执行、上限、取消与调用记录都在
  工具宿主（``tool_host.ToolHost``）里。
- **越界与就绪兜底**（22-tool-layer §3.4）：``AssistantMessage`` 里的每个 ``tool_use`` 块过共用守卫
  （本回合工具或允许的 ``StructuredOutput`` 之外的立即中断）；第一段模型响应到达时本回合有工具而
  宿主没被拉过工具列表 → 中断（``E_PROVIDER_UNAVAILABLE``）。
- **结构化输出**：``output_format={"type": "json_schema", …}``（Claude Code 原生校验），
  ``ResultMessage.structured_output`` 直接取；缺失时回退解析 ``result`` 文本，仍不合规走**一次**
  ``resume`` 修复（沿用既有「一次输出修复」语义，修复回合不带工具），再失败则 ``E_MODEL_OUTPUT_INVALID``。
- **计量**：不走 ``Gateway.metered``（流量在 Claude Code 自己的客户端里），但同一条归因规则：
  一次 run = 账本一条（``_shared.record_usage``），认证沿用 Claude Code 自己的配置。
- **取消**：检查点在开始、每条流消息与流结束后，工具执行由工具宿主检查；取消时关掉流并原样上抛。
- **转录**：SDK 消息（dataclass）asdict 后存 JSON；``agents.keep_thinking`` 控制剔除 thinking 块。
- 模型只认 ``anthropic:<名字>`` 或裸名（``model_for``），别的提供方前缀直接拒绝。
- **登录探测**（``probe_auth``，设置页）：问 SDK 会用的那个 Claude Code（不转交网关密钥）
  命令行 ``claude auth status``（随包的优先，其次 PATH），只取是否登录，不回传账号信息。

本文件是包里唯一 import ``claude_agent_sdk`` 的地方，且全部延迟到调用时（extra 未装时选择该 loop
在注册表就被拒绝，不会在 import 期炸）。
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_llm import Usage
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult, PrefixedToolNames
from fireside_agents.loops._mcp_bridge import McpBridge
from fireside_agents.loops._shared import (
    CliRunner,
    LoopStatus,
    Stopwatch,
    ToolGuard,
    check_guards,
    client_tool_timeout_ms,
    dump_message,
    model_for,
    output_invalid,
    record_usage,
    run_cli,
    transcript_json,
)
from fireside_agents.tool_host import ToolHost

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fireside_llm import Gateway

logger = logging.getLogger(__name__)

MCP_SERVER = "fireside"
#: 模型看到的工具名前缀：``mcp__fireside__<规范名>``。
TOOL_PREFIX = f"mcp__{MCP_SERVER}__"
#: 允许出现的引擎自带工具：结构化输出的 ``StructuredOutput``（``output_format`` 自带，关不掉）。
_ENGINE_TOOLS = frozenset({"StructuredOutput"})
#: Claude Code usage 字典里计入输入的键（缓存写 / 缓存读都算输入侧）。
_INPUT_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _claude_sdk() -> Any:
    import claude_agent_sdk

    return claude_agent_sdk


def _usage_of(u: dict[str, Any] | None, cost_usd: float | None) -> Usage | None:
    if not isinstance(u, dict) and cost_usd is None:
        return None
    tokens_in = sum(int(u.get(k) or 0) for k in _INPUT_KEYS) if isinstance(u, dict) else 0
    tokens_out = int(u.get("output_tokens") or 0) if isinstance(u, dict) else 0
    return Usage(
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd_micros=round(cost_usd * 1_000_000) if cost_usd is not None else 0,
        cost_unknown=cost_usd is None,
    )


def _merge_usage(base: Usage | None, extra: Usage) -> Usage:
    return extra if base is None else base + extra


def _strip_code_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        _, _, rest = t.partition("\n")
        if rest.rstrip().endswith("```"):
            rest = rest.rstrip()[:-3]
        return rest.strip()
    return t


def _claude_cli() -> str | None:
    """SDK 实际会用的 Claude Code 命令行（同 SDK 的查找顺序：随包的优先，其次 PATH）；只找文件，不 import。"""
    spec = importlib.util.find_spec("claude_agent_sdk")
    if spec is not None and spec.origin:
        bundled = Path(spec.origin).parent / "_bundled" / ("claude.exe" if sys.platform == "win32" else "claude")
        if bundled.is_file():
            return str(bundled)
    return shutil.which("claude")


async def probe_auth(gateway: Gateway, *, cli: CliRunner = run_cli) -> LoopStatus:
    """只探测 Claude Code 自己的登录；Fireside 的服务密钥仅供网关使用。"""
    path = await asyncio.to_thread(_claude_cli)
    out = await cli((path, "auth", "status")) if path else None
    try:
        status = json.loads(out.stdout) if out is not None else None
    except (json.JSONDecodeError, UnicodeDecodeError):
        status = None
    logged_in = status.get("loggedIn") if isinstance(status, dict) else None
    if not isinstance(logged_in, bool):
        return LoopStatus(installed=True, ready=None, detail="无法确认本机 Claude Code 的登录状态。")
    if logged_in:
        via = "Claude 账号" if isinstance(status, dict) and status.get("authMethod") == "claude.ai" else "本机配置"
        return LoopStatus(installed=True, ready=True, auth="login", detail=f"使用本机 Claude Code 登录（{via}）。")
    return LoopStatus(
        installed=True,
        ready=False,
        detail="本机 Claude Code 尚未登录：在终端运行 claude 完成登录。",
    )


class ClaudeSdkLoop:
    """``loops`` 注册表里的 ``claude_sdk`` 实现；``query`` 参数供测试注入假会话。"""

    name = "claude_sdk"
    tool_names = PrefixedToolNames(TOOL_PREFIX)

    def __init__(self, gateway: Gateway, *, config: AgentsConfig | None = None, query: Any = None) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self._query = query

    # ------------------------------------------------------------ 会话
    def _options(
        self, request: LoopRequest[Any], schema: dict[str, Any], env: dict[str, str], bridge: McpBridge | None
    ) -> Any:
        sdk = _claude_sdk()
        options = sdk.ClaudeAgentOptions(
            tools=[],
            system_prompt=request.instructions,
            output_format={"type": "json_schema", "schema": schema},
            setting_sources=[],
            strict_mcp_config=True,
            permission_mode="bypassPermissions",  # 在场的只有我们的只读工具
            max_turns=request.max_tool_calls + 3,
            include_partial_messages=request.on_output is not None,
            env=env,
        )
        if bridge is not None:
            cmd = bridge.stdio_command()
            options.mcp_servers = {
                MCP_SERVER: {
                    "type": "stdio",
                    "command": cmd.command,
                    "args": list(cmd.args),
                    "env": dict(cmd.env),  # 令牌经这里交给中继（SDK 会把 env 传给子进程）
                }
            }
            options.allowed_tools = [self.tool_names.visible(t.name) for t in bridge.host.tools]
        return options

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        check_guards(request.purpose)
        model = model_for(request.ctx.model_override, "anthropic", "Claude")
        query = self._query or _claude_sdk().query
        schema = request.output_type.model_json_schema()
        env: dict[str, str] = {
            # Claude Code 的 MCP 工具超时（毫秒）：默认约 28 小时，显式收到宿主超时 + 余量（§3.4 第 5 条）。
            "MCP_TOOL_TIMEOUT": str(client_tool_timeout_ms(request.deps.config.tool_timeout_s)),
            # 工具搜索缺省开启：MCP 工具会藏到 ToolSearch 后面，模型看到的就不是 mcp__fireside__*（22 §6 第 1 条）。
            "ENABLE_TOOL_SEARCH": "false",
        }
        host = ToolHost.for_request(request)
        guard = ToolGuard(
            self.tool_names,
            (t.name for t in host.tools),
            allowed=_ENGINE_TOOLS,
            provider="claude_sdk",
            title="Claude Code",
            listed=host.listed if request.tools else None,
        )

        watch = Stopwatch()
        dumped: list[Any] = []
        final: Any = None
        outcome = "failed"
        output: OutT | None = None
        repaired = False
        try:
            async with contextlib.AsyncExitStack() as stack:  # 工具桥覆盖首回合与修复回合（修复不登记工具）
                bridge = await stack.enter_async_context(McpBridge(host)) if request.tools else None
                options = self._options(request, schema, env, bridge)
                if model:
                    options.model = model
                final = await self._session(query, options, request, capture, dumped, guard=guard)
                self._check_final(final, model, request.purpose)
                session_id = getattr(final, "session_id", None) if final is not None else None
                try:
                    output = self._parse(final, request.output_type)
                except (ValueError, PydanticValidationError) as exc:
                    if session_id is None:
                        raise output_invalid("claude_sdk", model or "", request.purpose, [str(exc)]) from exc
                    repaired = True
                    logger.info("claude_sdk repairing output for %s", request.name)
                    fix = self._options(request, schema, env, None)  # 修复回合不再带工具
                    fix.resume = session_id
                    if model:
                        fix.model = model
                    final = await self._session(
                        query,
                        fix,
                        request,
                        capture,
                        dumped,
                        guard=guard,
                        feedback=f"刚才的输出不合规：{exc}\n请只输出符合要求的 JSON 对象，不要包裹代码块。",
                    )
                    self._check_final(final, model, request.purpose)
                    try:
                        output = self._parse(final, request.output_type)
                    except (ValueError, PydanticValidationError) as exc2:
                        raise output_invalid(
                            "claude_sdk", model or "", request.purpose, [str(exc), str(exc2)]
                        ) from exc2
                outcome = "repaired" if repaired else "ok"
        finally:
            if (exc := sys.exc_info()[1]) is not None:
                outcome = (
                    "cancelled"
                    if isinstance(exc, asyncio.CancelledError)
                    or isinstance(exc, DomainError)
                    and exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED)
                    else "failed"
                )
            observed_usage = capture.usage
            if observed_usage is not None:
                capture.usage = replace(
                    observed_usage,
                    model=model or "claude",
                    latency_ms=watch.ms(getattr(final, "duration_ms", None) if final is not None else None),
                )
            capture.messages_json = (
                transcript_json(dumped, keep_thinking=self.config.keep_thinking) if self.config.keep_messages else None
            )
            await record_usage(
                self.gateway,
                purpose=request.purpose,
                ctx=request.ctx,
                provider="claude_sdk",
                model=model or "claude",
                outcome=outcome,
                usage=capture.usage,
            )
        if output is None:  # pragma: no cover - 成功路径必有输出；失败路径上面已经抛出
            raise RuntimeError(f"loop {self.name} finished without output")
        return LoopResult(
            output=output, requests=capture.requests, usage=capture.usage, messages_json=capture.messages_json
        )

    async def _session(
        self,
        query: Any,
        options: Any,
        request: LoopRequest[Any],
        capture: LoopCapture,
        dumped: list[Any],
        *,
        guard: ToolGuard,
        feedback: str | None = None,
    ) -> Any:
        """跑一段会话：取消检查逐条消息做、计数、流上用量与转录随时写进 capture（失败也留得住）。

        每条 ``AssistantMessage`` 是第一/又一次模型响应：越界守卫逐个检查 ``tool_use`` 块；
        本回合登记了工具而宿主还没被拉过工具列表 → 引擎没加载工具，中断（D4）。修复回合不登记工具，
        首回合已经要过列表，就绪检查自然通过。
        """
        request.deps.check_cancel()
        final: Any = None
        before_usage = capture.usage
        partial_usage: Usage | None = None
        partials: dict[int, str] = {}
        stream: AsyncIterator[Any] = query(prompt=feedback if feedback is not None else request.prompt, options=options)
        try:
            async for msg in stream:
                request.deps.check_cancel()
                if type(msg).__name__ == "StreamEvent":
                    _stream_output(getattr(msg, "event", None), partials, request)
                    continue  # 增量已在最终 AssistantMessage 中，不重复存转录。
                dumped.append(dump_message(msg))
                if type(msg).__name__ == "AssistantMessage":
                    capture.requests += 1
                    _check_tool_blocks(msg, guard)
                    guard.require_tools()
                    if (part := _usage_of(getattr(msg, "usage", None), None)) is not None:
                        partial_usage = _merge_usage(partial_usage, part)
                        capture.usage = _merge_usage(before_usage, partial_usage)
                elif type(msg).__name__ == "ResultMessage":
                    final = msg
            request.deps.check_cancel()  # 工具回调与消息流并行：宿主可能在流结束后才记下 fatal
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()
        if final is not None:
            final_usage = _usage_of(getattr(final, "usage", None), getattr(final, "total_cost_usd", None))
            if final_usage is not None:
                capture.usage = _merge_usage(before_usage, final_usage)
        return final

    def _check_final(self, final: Any, model: str | None, purpose: str) -> None:
        if final is None or not getattr(final, "is_error", False):
            return
        raise ProviderError(
            ErrorCode.E_MODEL_OUTPUT_INVALID,
            "会话出错，没有得到可用的结果",
            provider="claude_sdk",
            model=model or "",
            purpose=purpose,
            errors=[str(e) for e in (getattr(final, "errors", None) or [])],
        )

    def _parse[OutT: BaseModel](self, final: Any, output_type: type[OutT]) -> OutT:
        """优先 structured_output；缺失时解析 result 文本里的 JSON。"""
        structured = getattr(final, "structured_output", None) if final is not None else None
        if isinstance(structured, dict):
            return output_type.model_validate(structured)
        text = getattr(final, "result", None) if final is not None else None
        if isinstance(text, str) and text.strip():
            return output_type.model_validate(json.loads(_strip_code_fence(text)))
        raise ValueError("会话没有给出结构化输出")


def _check_tool_blocks(msg: Any, guard: ToolGuard) -> None:  # noqa: ANN401 - SDK 的 AssistantMessage
    """越界兜底（22 §3.4）：``AssistantMessage`` 里的每个 ``tool_use`` 块过守卫。"""
    for block in getattr(msg, "content", None) or ():
        if type(block).__name__ == "ToolUseBlock":
            guard.classify(str(getattr(block, "name", "") or ""))


def _stream_output(event: Any, partials: dict[int, str], request: LoopRequest[Any]) -> None:
    """只转发普通文本或结构化输出工具参数；思考与读取工具参数不能作为回复。"""
    if request.on_output is None or not isinstance(event, dict):
        return
    kind = event.get("type")
    if kind == "message_start":
        partials.clear()
        return
    index = event.get("index", 0)
    if not isinstance(index, int):
        return
    if kind == "content_block_start":
        block = event.get("content_block", {})
        if isinstance(block, dict) and (
            block.get("type") == "text" or (block.get("type") == "tool_use" and block.get("name") == "StructuredOutput")
        ):
            partials[index] = str(block.get("text") or "")
    elif kind == "content_block_delta" and index in partials:
        delta = event.get("delta", {})
        if isinstance(delta, dict):
            fragment = delta.get("text") if delta.get("type") == "text_delta" else delta.get("partial_json")
            if isinstance(fragment, str):
                partials[index] += fragment
                request.on_output(partials[index])


__all__ = ["MCP_SERVER", "TOOL_PREFIX", "ClaudeSdkLoop", "probe_auth"]
