"""ACP harness 的共用骨架（``kimi_code`` / ``opencode``）：外部编码代理经 ACP 跑一次角色回合。

一次 ``run``：

1. 建一个回合即删的临时目录（工作目录、代理的家目录与配置都放在里面）；
2. 请求里有工具时开工具桥（``_mcp_bridge``）：代理以 stdio MCP 方式经中继调用这一回合的中立工具，
   执行、上限、取消与调用记录都在工具宿主（``tool_host.ToolHost``）里；
3. 子类按各自的隔离办法备好启动参数（``_prepare``），起 ACP 子进程：``initialize`` → ``session/new`` →
   （指定了模型就）``session/set_config_option`` → ``session/prompt``；
4. **结构化输出**：代理没有原生的 JSON Schema 约束，系统指令末尾附上 schema 与「只输出一个 JSON 对象」
   的要求（``fireside_llm.structured``）；回复取最后一次工具调用之后的文本，抽取并校验，不合规在同一会话里
   修复**一次**，再失败 ``E_MODEL_OUTPUT_INVALID``；
5. **计量**：一次 run = 账本一条（``_shared.record_usage``），用量来源由子类决定；
6. **隔离兜底**（共用 ``_shared.ToolGuard``）：流里出现不属于本回合工具的工具调用即中断（``E_PROVIDER_REJECTED``）；
   权限请求只放行本回合工具；本回合有工具而代理到第一次模型响应时还没要过工具列表 → 中断
   （``E_PROVIDER_UNAVAILABLE``，D4）；子类要先等工具登记好的（OpenCode），等不到同样中断，不再不带工具照跑；
7. **取消**：开始、等待回复时每 ``POLL`` 秒、修复前各检查一次；取消时发 ``session/cancel``，稍等后原样上抛；
8. **转录**：合并后的更新序列（提示词、文本、思考、工具调用与结果、每回合的结束原因与用量）存 JSON，
   ``agents.keep_thinking`` 控制剔除思考片段。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import sys
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_llm import Usage
from fireside_llm.structured import repair_message, schema_instruction, validate_output
from fireside_llm.types import Outcome
from pydantic import BaseModel

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult, ToolNames
from fireside_agents.loops._acp import PROTOCOL_VERSION, AcpConnection, AcpLaunch, JsonObject
from fireside_agents.loops._mcp_bridge import McpBridge
from fireside_agents.loops._shared import (
    Stopwatch,
    ToolGuard,
    check_guards,
    model_for,
    output_invalid,
    record_usage,
    tools_not_loaded,
    transcript_json,
)
from fireside_agents.tool_host import ToolHost

if TYPE_CHECKING:
    from fireside_llm import Gateway

logger = logging.getLogger(__name__)

POLL = 0.5  # 等回复时检查取消的间隔（秒）
CANCEL_GRACE = 3.0  # 发出 session/cancel 后等代理收尾的时间
STARTUP_TIMEOUT = 60.0  # initialize / session/new
TOOLS_READY_TIMEOUT = 15.0  # 等代理登记好工具桥
CATALOG_WAIT = 10.0  # 要用的模型还不在代理的目录里时，等它刷新目录的时间
_IGNORED_UPDATES = frozenset(
    {
        "available_commands_update",
        "session_info_update",
        "current_mode_update",
        "plan",
        "user_message_chunk",
    }
)


@dataclass(frozen=True)
class AcpPrepared:
    """子类备好的一次 run：启动参数、交给 ``session/new`` 的 MCP 服务器、是否要等工具登记好再发提示词。"""

    launch: AcpLaunch
    mcp_servers: list[JsonObject] = field(default_factory=list)  # ACP McpServer 载荷（协议的开放形状）
    wait_for_tools: bool = False
    home: Path | None = None  # 代理的私有数据目录（子类事后从里面取用量）
    default_model: str | None = None  # 没指定模型时用的模型（用户环境里该代理的默认）；None = 会话的当前值


@dataclass
class AcpObservation:
    """一次 run 在 ACP 流上看到的东西（初次与修复两个回合累积）。"""

    transcript: list[JsonObject] = field(default_factory=list)
    segment: list[str] = field(default_factory=list)  # 本回合最后一次工具调用之后的回复文本
    after_tool: bool = False
    requests: int = 0
    tool_calls: int = 0
    rejected: str | None = None
    unready: bool = False  # 模型已经响应，而宿主还没被拉过工具列表（就绪兜底，D4）
    usage: Usage | None = None  # 代理在 prompt 回复里报的用量（各回合相加）
    cost_usd: float | None = None  # 代理报的会话累计费用（美元）
    model_options: tuple[str | None, list[str]] | None = None  # 代理推送的最新模型选项（目录刷新后）
    options_changed: asyncio.Event = field(default_factory=asyncio.Event)

    def begin_turn(self, prompt: str) -> None:
        self.transcript.append({"type": "prompt", "text": prompt})
        self.segment = []
        self.after_tool = False
        self.requests += 1

    def end_turn(self, result: JsonObject) -> None:
        self.transcript.append({"type": "stop", "reason": result.get("stopReason"), "usage": result.get("usage")})
        if (reported := _usage_of(result.get("usage"))) is not None:
            self.usage = reported if self.usage is None else self.usage + reported

    def final_text(self) -> str:
        return "".join(self.segment)

    def _merge(self, kind: str, text: str) -> None:
        last = self.transcript[-1] if self.transcript else None
        if last is not None and last.get("type") == kind:
            last["text"] = str(last.get("text", "")) + text
        else:
            self.transcript.append({"type": kind, "text": text})

    def _new_response(self) -> None:
        if self.after_tool:  # 工具结果回去之后，模型的下一次回复
            self.after_tool = False
            self.requests += 1
            self.segment = []

    def _observe_tool(self, update: JsonObject, own_tool: bool | None) -> None:
        if update.get("sessionUpdate") == "tool_call":
            self.tool_calls += 1
            self.after_tool = True
            self.segment = []
            title = str(update.get("title") or update.get("name") or "")
            if own_tool is False and self.rejected is None:
                self.rejected = title or "?"
            self.transcript.append(
                {"type": "tool_call", "id": update.get("toolCallId"), "title": title, "input": update.get("rawInput")}
            )
            return
        status = update.get("status")
        if status in ("completed", "failed"):
            self.transcript.append(
                {
                    "type": "tool_result",
                    "id": update.get("toolCallId"),
                    "status": status,
                    "output": _tool_output(update.get("content")),
                }
            )

    def observe(self, update: JsonObject, own_tool: bool | None) -> None:
        """一条 ``session/update``；``own_tool`` 只对工具调用有意义（是否本回合的工具）。"""
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            self._new_response()
            text = _content_text(update.get("content"))
            self.segment.append(text)
            self._merge("text", text)
        elif kind == "agent_thought_chunk":
            self._new_response()
            self._merge("thinking", _content_text(update.get("content")))
        elif kind in ("tool_call", "tool_call_update"):
            self._observe_tool(update, own_tool)
        elif kind == "usage_update":
            cost = update.get("cost")
            if isinstance(cost, dict) and isinstance(cost.get("amount"), int | float):
                self.cost_usd = float(cost["amount"])
        elif kind == "config_option_update":
            self.model_options = model_choices({"configOptions": update.get("configOptions") or []})
            self.options_changed.set()
        elif kind not in _IGNORED_UPDATES:
            self.transcript.append({"type": "update", "update": update})


def _scratch_dir(prefix: str) -> str:
    return tempfile.mkdtemp(prefix=prefix)


def _content_text(content: object) -> str:
    if isinstance(content, dict) and content.get("type") == "text":
        return str(content.get("text") or "")
    return ""


def _tool_output(content: object) -> str:
    if not isinstance(content, list):
        return ""
    parts = [_content_text(c.get("content")) for c in content if isinstance(c, dict) and c.get("type") == "content"]
    return "\n".join(p for p in parts if p)


def _usage_of(reported: object) -> Usage | None:
    """ACP 结束回合用量（``usage``：inputTokens / outputTokens / cachedReadTokens / cachedWriteTokens）。"""
    if not isinstance(reported, dict):
        return None

    def take(key: str) -> int:
        value = reported.get(key)
        return int(value) if isinstance(value, int | float) else 0

    return Usage(
        tokens_in=take("inputTokens") + take("cachedReadTokens") + take("cachedWriteTokens"),
        tokens_out=take("outputTokens") + take("thoughtTokens"),
        cost_unknown=True,
    )


def model_choices(session: JsonObject) -> tuple[str | None, list[str]]:
    """``session/new`` 回复里的模型选项 → (当前模型, 可选值)。认 ``configOptions`` 与旧的 ``models``。"""
    for option in session.get("configOptions") or []:
        if isinstance(option, dict) and option.get("id") == "model":
            values: list[str] = []
            for item in option.get("options") or []:
                if isinstance(item, dict) and isinstance(item.get("value"), str):
                    values.append(item["value"])
                elif isinstance(item, dict) and isinstance(item.get("options"), list):  # 分组
                    values.extend(o["value"] for o in item["options"] if isinstance(o, dict) and "value" in o)
            current = option.get("currentValue")
            return (current if isinstance(current, str) else None), values
    models = session.get("models")
    if isinstance(models, dict):
        available = [
            m["modelId"] for m in models.get("availableModels") or [] if isinstance(m, dict) and "modelId" in m
        ]
        current = models.get("currentModelId")
        return (current if isinstance(current, str) else None), available
    return None, []


@dataclass
class _RunState:
    """一次 run 跨阶段的状态（成败都要用来记账）。"""

    model: str | None
    effective_model: str | None = None  # 指定的模型，或代理会话里的当前模型
    prepared: AcpPrepared | None = None
    repaired: bool = False
    outcome: Outcome = "failed"
    obs: AcpObservation = field(default_factory=AcpObservation)


#: 模型响应的更新（出现即说明模型已经响应过一次，用于就绪兜底）。
_RESPONSE_UPDATES = frozenset({"agent_message_chunk", "agent_thought_chunk", "tool_call"})


class _Gate:
    """代理流的两道回调：观察更新（兼做隔离与就绪兜底），裁决权限请求（只放行本回合工具）。

    回调跑在连接的读循环里，不在这里抛异常：违规记进观察，由等待回复的轮询（``check``）在下一个检查点抛出。
    """

    def __init__(self, guard: ToolGuard, obs: AcpObservation, on_output: Callable[[str], None] | None = None) -> None:
        self.guard = guard
        self.obs = obs
        self.on_output = on_output

    def on_update(self, params: JsonObject) -> None:
        update = params.get("update")
        if not isinstance(update, dict):
            return
        kind = update.get("sessionUpdate")
        title = str(update.get("title") or update.get("name") or "")
        self.obs.observe(update, self.guard.admits(title) if kind == "tool_call" else None)
        if kind in _RESPONSE_UPDATES and not self.guard.tools_ready():
            self.obs.unready = True
        if self.on_output is not None and kind == "agent_message_chunk":
            self.on_output(self.obs.final_text())

    def check(self) -> None:
        """越界在前（安全相关），就绪在后。"""
        if self.obs.rejected is not None:
            raise self.guard.rejection(self.obs.rejected)
        if self.obs.unready:
            raise tools_not_loaded(self.guard.provider, self.guard.title)

    def on_permission(self, params: JsonObject) -> JsonObject:
        raw = params.get("toolCall")
        call: JsonObject = raw if isinstance(raw, dict) else {}
        title = str(call.get("title") or call.get("name") or "")
        allowed = self.guard.admits(title)
        if not allowed and self.obs.rejected is None:
            self.obs.rejected = title or "?"
        wanted = "allow_once" if allowed else "reject_once"
        options = [o for o in params.get("options") or [] if isinstance(o, dict)]
        chosen = next((o for o in options if o.get("kind") == wanted), None)
        if chosen is None:
            return {"outcome": {"outcome": "cancelled"}}
        return {"outcome": {"outcome": "selected", "optionId": chosen.get("optionId")}}


class AcpLoop(ABC):
    """ACP harness 的共用实现；子类给出名字、启动与隔离（``_prepare``）、工具名映射（``tool_names``）。"""

    name: str
    title: str  # 界面与错误文案里的名字
    model_provider: str  # ``provider:model`` 覆盖 id 认的前缀
    tool_names: ToolNames  # 代理流里的工具名 ↔ 规范名（22-tool-layer §3.4）

    def __init__(self, gateway: Gateway, *, config: AgentsConfig | None = None, command: str | None = None) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self.command = command  # 测试与自定义安装：替换本机命令行的路径

    # ------------------------------------------------------------ 子类
    @abstractmethod
    async def _prepare(
        self, scratch: Path, request: LoopRequest[Any], instructions: str, bridge: McpBridge | None
    ) -> AcpPrepared: ...

    async def _collect(self, prepared: AcpPrepared, observation: AcpObservation) -> None:  # noqa: B027 - 可选钩子
        """进程退出后、临时目录删除前：子类从代理的私有数据里补用量等观察。"""

    # ------------------------------------------------------------ run
    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        check_guards(request.purpose)
        state = _RunState(model=model_for(request.ctx.model_override, self.model_provider, self.title))
        state.effective_model = state.model
        watch = Stopwatch()
        scratch = Path(await asyncio.to_thread(_scratch_dir, f"fireside-{self.name}-"))
        output: OutT | None = None
        try:
            output = await self._converse(request, scratch, state)
            state.outcome = "repaired" if state.repaired else "ok"
        finally:
            await self._settle(request, capture, scratch, state, watch, sys.exc_info()[1])
        return LoopResult(
            output=output, requests=capture.requests, usage=capture.usage, messages_json=capture.messages_json
        )

    async def _converse[OutT: BaseModel](self, request: LoopRequest[OutT], scratch: Path, state: _RunState) -> OutT:
        """开工具桥与代理进程，跑初次回合与至多一次修复回合，返回校验过的输出。"""
        schema = request.output_type.model_json_schema()
        instructions = f"{request.instructions}\n\n{schema_instruction(schema)}"
        host = ToolHost.for_request(request)
        guard = ToolGuard(
            self.tool_names,
            (t.name for t in host.tools),
            provider=self.name,
            title=self.title,
            listed=host.listed if request.tools else None,
        )
        gate = _Gate(guard, state.obs, request.on_output)
        async with contextlib.AsyncExitStack() as stack:
            bridge = await stack.enter_async_context(McpBridge(host)) if request.tools else None
            state.prepared = await self._prepare(scratch, request, instructions, bridge)
            conn = await stack.enter_async_context(
                await AcpConnection.open(
                    state.prepared.launch,
                    provider=self.name,
                    title=self.title,
                    on_update=gate.on_update,
                    on_permission=gate.on_permission,
                )
            )
            session_id = await self._open_session(conn, request, state)
            if bridge is not None and state.prepared.wait_for_tools:
                if not await bridge.wait_ready(TOOLS_READY_TIMEOUT):
                    logger.warning("%s did not pick up the tool bridge in %.0fs", self.name, TOOLS_READY_TIMEOUT)
                    raise tools_not_loaded(self.name, self.title)
            text = await self._turn(conn, session_id, request.prompt, request, gate)
            parsed, errors = validate_output(text, request.output_type)
            if parsed is None:
                state.repaired = True
                logger.info("%s repairing output for %s", self.name, request.name)
                request.deps.check_cancel()
                text = await self._turn(conn, session_id, repair_message(errors, schema), request, gate)
                parsed, again = validate_output(text, request.output_type)
                if parsed is None:
                    messages = [f"{e['loc']}: {e['msg']}" for e in (*errors, *again)]
                    raise output_invalid(self.name, state.effective_model or "", request.purpose, messages)
        if not isinstance(parsed, request.output_type):  # pragma: no cover - validate_output 按类型校验
            raise TypeError("unexpected output type")
        return parsed

    async def _open_session(self, conn: AcpConnection, request: LoopRequest[Any], state: _RunState) -> str:
        """initialize → session/new →（指定了模型就）切模型；返回会话 id。"""
        if state.prepared is None:  # pragma: no cover - _converse 先 prepare 再开会话
            raise RuntimeError("session opened before prepare")
        request.deps.check_cancel()
        await conn.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": "fireside", "version": "1"},
            },
            timeout=STARTUP_TIMEOUT,
        )
        session = await conn.request(
            "session/new",
            {"cwd": state.prepared.launch.cwd, "mcpServers": state.prepared.mcp_servers},
            timeout=STARTUP_TIMEOUT,
        )
        session_id = str(session.get("sessionId") or "")
        state.effective_model = await self._select_model(conn, session_id, session, state, request)
        return session_id

    async def _settle(
        self,
        request: LoopRequest[Any],
        capture: LoopCapture,
        scratch: Path,
        state: _RunState,
        watch: Stopwatch,
        exc: BaseException | None,
    ) -> None:
        """成败都走：补观察、删临时目录、把观察值写进 capture、记一条账本。"""
        obs = state.obs
        if state.prepared is not None:
            try:
                await self._collect(state.prepared, obs)
            except Exception:  # noqa: BLE001 - 补观察失败不影响结果
                logger.warning("%s could not collect usage", self.name, exc_info=True)
        await asyncio.to_thread(shutil.rmtree, scratch, True)
        if exc is not None:
            cancelled = isinstance(exc, asyncio.CancelledError) or (
                isinstance(exc, DomainError) and exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED)
            )
            state.outcome = "cancelled" if cancelled else "failed"
        usage = obs.usage
        if obs.cost_usd is not None:
            usage = replace(usage or Usage(), cost_usd_micros=round(obs.cost_usd * 1_000_000), cost_unknown=False)
        model = state.effective_model or self.name
        capture.requests = obs.requests
        capture.usage = replace(usage, model=model, latency_ms=watch.ms()) if usage is not None else None
        capture.messages_json = (
            transcript_json(obs.transcript, keep_thinking=self.config.keep_thinking)
            if self.config.keep_messages
            else None
        )
        await record_usage(
            self.gateway,
            purpose=request.purpose,
            ctx=request.ctx,
            provider=self.name,
            model=model,
            outcome=state.outcome,
            usage=capture.usage,
        )

    async def _select_model(
        self, conn: AcpConnection, session_id: str, session: JsonObject, state: _RunState, request: LoopRequest[Any]
    ) -> str | None:
        """指定了模型就切过去；没指定就用子类给的默认（没有 → 会话的当前值）。要的模型还不在代理的目录里时，
        先等代理刷新目录（它随包的目录可能过期）；指定的模型等不到 → 拒绝，默认的等不到 → 用会话的当前值。"""
        current, available = model_choices(session)
        target = state.model or (state.prepared.default_model if state.prepared else None)
        if target is None or target == current:
            return target or current
        if available and target not in available:
            current, available = await self._await_model(target, (current, available), state.obs, request)
            if target == current:
                return target
            if target not in available:
                if state.model is not None:
                    hint = f"检查 Agent 设置里填的名字，或先在 {self.title} 里配好它的 API 密钥"
                    raise ValidationError(
                        f"{self.title} 不认识 {target}：{hint}",
                        {"model": target, "loop": self.name, "available": available[:30]},
                    )
                logger.warning("%s does not offer its default %s; using %s", self.name, target, current)
                return current
        await conn.request(
            "session/set_config_option",
            {"sessionId": session_id, "configId": "model", "value": target},
            timeout=STARTUP_TIMEOUT,
        )
        return target

    async def _await_model(
        self,
        target: str,
        choices: tuple[str | None, list[str]],
        obs: AcpObservation,
        request: LoopRequest[Any],
    ) -> tuple[str | None, list[str]]:
        """等代理推送新的模型选项（``config_option_update``），直到出现 ``target`` 或超时；返回最新的选项。"""
        deadline = asyncio.get_running_loop().time() + CATALOG_WAIT
        while (remaining := deadline - asyncio.get_running_loop().time()) > 0:
            if obs.model_options is not None:
                choices = obs.model_options
                if target in choices[1]:
                    break
            obs.options_changed.clear()
            request.deps.check_cancel()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(obs.options_changed.wait(), min(remaining, POLL))
        return obs.model_options or choices

    async def _turn(
        self, conn: AcpConnection, session_id: str, prompt: str, request: LoopRequest[Any], gate: _Gate
    ) -> str:
        """跑一个回合：等回复期间定时检查取消与工具兜底；返回最后一次工具调用之后的回复文本。"""
        obs = gate.obs
        request.deps.check_cancel()
        obs.begin_turn(prompt)
        task = asyncio.ensure_future(
            conn.request("session/prompt", {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]})
        )
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=POLL)
                gate.check()
                request.deps.check_cancel()
                if done:
                    break
        except BaseException:
            if not task.done():
                with contextlib.suppress(Exception):
                    await conn.notify("session/cancel", {"sessionId": session_id})
                with contextlib.suppress(BaseException):
                    await asyncio.wait_for(asyncio.shield(task), CANCEL_GRACE)
                task.cancel()
            raise
        result = task.result()
        obs.end_turn(result)
        gate.check()
        stop = result.get("stopReason")
        if stop == "cancelled":
            raise DomainError(ErrorCode.E_INTERRUPTED, f"{self.title} 中断了这一回合")
        if stop == "refusal":
            raise ProviderError(ErrorCode.E_PROVIDER_REJECTED, f"{self.title} 拒绝了这次请求", provider=self.name)
        return obs.final_text()


__all__ = ["AcpLoop", "AcpObservation", "AcpPrepared", "model_choices"]
