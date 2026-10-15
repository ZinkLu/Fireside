"""跨引擎一致性（22-tool-layer.md §7）：同一份工具目录、同一组调用，经五个引擎（两种传输）结果一致。

每个引擎用各自的假会话 / 假客户端 / 假 ACP 代理跑真实的 ``AgentLoop.run``：外部引擎（Claude Code、Codex、
Kimi Code、OpenCode）像真引擎那样按登记的 stdio 配置启动中继、经它连到工具宿主；pydantic-ai 用
``FunctionModel`` 按剧本调用工具（直连传输）。剧本只描述「模型想调什么」，各驱动把它翻译成该引擎报给
Fireside 的形状，并把模型看到的工具结果收回来。比对的基准是同一组调用直接经 ``ToolHost`` 的结果。

覆盖 AC-TOOL-01 至 10 中能离线判定的项；登记写法（配置形状）留在各引擎自己的测试里。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fireside_agents import AgentsConfig, LoopCapture, LoopRequest, LoopTool
from fireside_agents.instance import AgentInstance
from fireside_agents.loops import KNOWN_LOOPS
from fireside_agents.loops import _acp_loop as acp_loop
from fireside_agents.loops._mcp_bridge import SERVER_NAME, McpBridge
from fireside_agents.loops._shared import CliOutput
from fireside_agents.loops.kimi_code import KimiCodeLoop
from fireside_agents.loops.opencode import OpenCodeLoop
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_agents.model import HarnessSettings, ToolCallRecord, default_profile
from fireside_agents.monologue import InnerContext
from fireside_agents.outputs import InstructionOut
from fireside_agents.tool_host import ABORTED, ToolHost
from fireside_agents.tools import ENOUGH, TOOL_LIBRARY, TurnDeps, define_tool
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_llm import CallContext
from pydantic_ai.messages import ModelResponse, RetryPromptPart, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.output import ToolOutput

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="假代理与中继用 POSIX 子进程")

FAKE_AGENT = Path(__file__).with_name("fake_acp_agent.py")
INSTRUCTION = {"instruction": "先到门边，别急着开口。"}
GOOD = json.dumps(INSTRUCTION, ensure_ascii=False)
MAX_TOOL_CALLS = 6


def _installed(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


ENGINES = [
    "pydantic_ai",
    pytest.param("claude_sdk", marks=pytest.mark.skipif(not _installed("claude_agent_sdk"), reason="需要 [claude]")),
    pytest.param("codex", marks=pytest.mark.skipif(not _installed("openai_codex"), reason="需要 [codex]")),
    "kimi_code",
    "opencode",
]
EXTERNAL = [e for e in ENGINES if not (isinstance(e, str) and e == "pydantic_ai")]


# ---------------------------------------------------------------- 目录与剧本
async def count_doors(deps: TurnDeps, room: str, n: int = 2) -> list[str]:
    """数一数某个房间的门（测试里临时登记的新工具）。room：房间；n：最多列几扇。"""
    return [f"{room}的第{i + 1}扇门" for i in range(n)]


async def read_note(deps: TurnDeps, id: str) -> str:
    """按 id 读一条笔记；不属于当前世界的 id 会被拒绝。"""
    raise ValidationError("资料不在当前世界中")


#: 本次目录：两件角色工具 + 两件测试里临时登记的工具（AC-TOOL-10：不改任何引擎代码）。
CATALOG: tuple[LoopTool, ...] = (
    TOOL_LIBRARY["recall"],
    TOOL_LIBRARY["look_around"],
    define_tool(count_doors),
    define_tool(read_note),
)


@dataclass(frozen=True)
class Call:
    """模型想调的一次工具（规范名 + 参数）。"""

    name: str
    args: dict[str, Any] = field(default_factory=dict)


#: 主剧本：列表结果、新工具、三种参数错、工具抛 E_VALIDATION，最后一次撞上每回合上限（AC-TOOL-02 至 05、10）。
SCRIPT: tuple[Call, ...] = (
    Call("recall", {"query": "钥匙"}),
    Call("count_doors", {"room": "厅", "n": 3}),
    Call("recall", {}),
    Call("look_around", {"radius": 3}),
    Call("count_doors", {"room": "厅", "n": "三"}),
    Call("read_note", {"id": "w9"}),
    Call("look_around", {}),
)


class _Lens:
    seat_id = "seat_1"
    entity_id = "ent_1"
    name = "张三"

    async def recall(self, query, limit=6):
        return [f"[{query}] 第一条只有本席位可见的记忆", f"[{query}] 第二条"]

    async def known_about(self, name, limit=8):
        return []

    async def surroundings(self):
        return "门边。"

    async def recent_inner(self, limit=3):
        return []


class _BrokenVoice:
    """内心独白调用文本服务失败（AC-TOOL-06）。"""

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    async def aspeak(self, profile, inner_context, about, ctx, *, on_output=None):
        raise self.exc


def _deps(*, inner_voice=None) -> TurnDeps:
    return TurnDeps(
        profile=replace(default_profile("chn_1", "actor", "seat_1"), max_tool_calls=MAX_TOOL_CALLS),
        ctx=CallContext(channel_id="chn_1", seat_id="seat_1"),
        config=AgentsConfig(),
        seat_lens=_Lens(),
        inner_voice=inner_voice,
        inner_context=InnerContext(name="张三") if inner_voice is not None else None,
    )


def _request(tools: tuple[LoopTool, ...], deps: TurnDeps) -> LoopRequest:
    return LoopRequest(
        purpose="actor_turn",
        name="actor.seat_1",
        prompt="轮到你了。",
        instructions="你是张三。",
        output_type=InstructionOut,
        tools=tools,
        harness=HarnessSettings(),
        ctx=deps.ctx,
        deps=deps,
        max_tool_calls=MAX_TOOL_CALLS,
    )


def _records(calls: list[ToolCallRecord]) -> list[tuple]:
    """调用记录里与引擎无关的部分（耗时除外）。"""
    return [(r.name, r.args, r.result_preview, r.error) for r in calls]


def _catalog(tools: tuple[LoopTool, ...]) -> list[tuple[str, str, dict]]:
    return [(t.name, t.description, dict(t.parameters)) for t in tools]


async def _baseline(calls: tuple[Call, ...]) -> tuple[list[str], list[tuple]]:
    """同一组调用直接经工具宿主：模型该看到的文本与该留下的记录。"""
    deps = _deps()
    host = ToolHost(CATALOG, deps)
    texts = [(await host.call(c.name, c.args)).text for c in calls]
    return texts, _records(deps.tool_calls)


# ---------------------------------------------------------------- 观察
@dataclass
class Seen:
    """一个引擎在这次 run 里的所见：拿到的工具目录（名字、描述、参数 schema）与模型看到的工具结果。"""

    catalog: list[tuple[str, str, dict]] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    errors: list[bool] = field(default_factory=list)  # MCP 结果的 isError（直连传输没有这一位）
    allowed: list[str] = field(default_factory=list)  # 引擎侧放行的工具名（登记写法里能看到的）


class _Secrets:
    def get(self, name: str) -> str | None:
        return None


class _Ledger:
    def __init__(self) -> None:
        self.records: list = []

    async def safe_record(self, rec) -> None:
        self.records.append(rec)


class _Gw:
    """外部引擎用的网关桩：账本、时钟、密钥、目录。"""

    def __init__(self) -> None:
        self.ledger = _Ledger()
        self.clock = FrozenClock()
        self.secrets = _Secrets()
        self.catalog = SimpleNamespace(get=lambda model_id: None)


# ---------------------------------------------------------------- 中继客户端（像外部引擎那样）
class _Relay:
    """按登记的 stdio 配置启动中继、握手；之后按需列工具、调工具。"""

    def __init__(self, command: str, args: list[str], env: dict[str, str]) -> None:
        self.argv = (command, *args)
        self.env = env
        self.proc: asyncio.subprocess.Process | None = None
        self.next_id = 0

    async def __aenter__(self) -> _Relay:
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            env={**os.environ, **self.env},
        )
        await self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self.proc is None:
            return
        if self.proc.stdin is not None:
            self.proc.stdin.close()
        try:
            await asyncio.wait_for(self.proc.wait(), 5)
        except TimeoutError:
            self.proc.kill()
            await self.proc.wait()

    async def request(self, method: str, params: dict) -> dict:
        assert self.proc is not None and self.proc.stdin is not None and self.proc.stdout is not None
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        await self.proc.stdin.drain()
        reply = json.loads(await asyncio.wait_for(self.proc.stdout.readline(), 10))
        return reply["result"]

    async def tools(self) -> list[tuple[str, str, dict]]:
        listed = await self.request("tools/list", {})
        return [(t["name"], t["description"], t["inputSchema"]) for t in listed["tools"]]

    async def call(self, name: str, args: dict) -> tuple[str, bool]:
        result = await self.request("tools/call", {"name": name, "arguments": args})
        return result["content"][0]["text"], bool(result["isError"])


# ---------------------------------------------------------------- 驱动：pydantic-ai（直连传输）
class _Meter:
    def __init__(self, model: FunctionModel) -> None:
        self.model = model
        self.spec = SimpleNamespace(context_window=200_000)
        self.supports_tools = True
        self.settings = None
        self.usage = None

    def output_spec(self, schema):
        return ToolOutput(schema)


class _PaiGw:
    """``metered`` 交出 FunctionModel 的网关桩：pydantic-ai 引擎照常组装 Agent、绑定工具、跑工具循环。"""

    def __init__(self, model: FunctionModel) -> None:
        self.model = model

    @contextlib.asynccontextmanager
    async def metered(self, purpose, ctx, **kw) -> AsyncIterator[_Meter]:
        yield _Meter(self.model)


#: pydantic-ai 允许出现的引擎自带工具（22 §3.4）：harness 能力带来的，不属于 Fireside 的工具目录。
PAI_ENGINE_TOOLS = frozenset({"load_capability", "read_tool_result"})


def _pai_model(calls: tuple[Call, ...], seen: Seen) -> FunctionModel:
    def model(messages, info: AgentInfo) -> ModelResponse:
        if not seen.catalog:
            seen.catalog = [
                (t.name, t.description or "", t.parameters_json_schema)
                for t in info.function_tools
                if t.name not in PAI_ENGINE_TOOLS
            ]
        for part in getattr(messages[-1], "parts", ()):
            if isinstance(part, ToolReturnPart):
                seen.texts.append(part.model_response_str())
            elif isinstance(part, RetryPromptPart):
                seen.texts.append(part.model_response())
        step = sum(isinstance(m, ModelResponse) for m in messages)
        if step < len(calls):
            return ModelResponse(parts=[ToolCallPart(tool_name=calls[step].name, args=calls[step].args)])
        return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=INSTRUCTION)])

    return FunctionModel(model)


# ---------------------------------------------------------------- 驱动：Claude Code
def _claude_query(calls: tuple[Call, ...], seen: Seen, mode: str):
    from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ToolUseBlock
    from fireside_agents.loops.claude_sdk import MCP_SERVER, TOOL_PREFIX

    def assistant(*blocks) -> AssistantMessage:
        return AssistantMessage(content=list(blocks), model="claude-test", usage=None)

    async def query(*, prompt: str, options=None):
        server = (options.mcp_servers or {})[MCP_SERVER]
        seen.allowed = list(options.allowed_tools or [])
        async with _Relay(server["command"], server["args"], server["env"]) as relay:
            if mode != "unlisted":
                seen.catalog = await relay.tools()
            if mode == "foreign":
                yield assistant(ToolUseBlock(id="t0", name="Bash", input={"command": "cat fireside.db"}))
            for i, c in enumerate(calls, 1):
                yield assistant(ToolUseBlock(id=f"t{i}", name=f"{TOOL_PREFIX}{c.name}", input=c.args))
                text, error = await relay.call(c.name, c.args)
                seen.texts.append(text)
                seen.errors.append(error)
            yield assistant(TextBlock(text=GOOD))
            yield ResultMessage(
                subtype="success",
                duration_ms=5,
                duration_api_ms=4,
                is_error=False,
                num_turns=len(calls) + 1,
                session_id="sess-1",
                usage={"input_tokens": 10, "output_tokens": 5},
                total_cost_usd=None,
                result=GOOD,
                structured_output=INSTRUCTION,
            )

    return query


# ---------------------------------------------------------------- 驱动：Codex
class _CodexHandle:
    def __init__(self, stream: AsyncIterator[Any]) -> None:
        self._stream = stream
        self.interrupted = False

    def stream(self) -> AsyncIterator[Any]:
        return self._stream

    async def interrupt(self) -> None:
        self.interrupted = True
        await self._stream.aclose()  # type: ignore[attr-defined]  假流是异步生成器：关掉它，中继随之退出


def _notif(method: str, **payload) -> SimpleNamespace:
    return SimpleNamespace(method=method, payload=SimpleNamespace(**payload))


def _usage(total: int) -> SimpleNamespace:
    tokens = SimpleNamespace(
        input_tokens=total, cached_input_tokens=0, output_tokens=0, reasoning_output_tokens=0, total_tokens=total
    )
    return _notif("thread/tokenUsage/updated", token_usage=SimpleNamespace(total=tokens))


class _CodexThread:
    """像 Codex 那样：turn 开始时按 thread 级配置启动中继、列工具，然后逐个调用并在通知流里报条目与用量。"""

    def __init__(self, calls: tuple[Call, ...], seen: Seen, mode: str) -> None:
        self.calls, self.seen, self.mode = calls, seen, mode
        self.config: dict | None = None

    async def read(self, *, include_turns: bool = False):
        return SimpleNamespace(thread=SimpleNamespace(model="gpt-test", model_provider="openai"))

    async def turn(self, prompt, *, output_schema=None, **kw) -> _CodexHandle:
        return _CodexHandle(self._stream())

    async def _stream(self) -> AsyncIterator[Any]:
        assert self.config is not None
        server = self.config["mcp_servers"][SERVER_NAME]
        self.seen.allowed = list(server["enabled_tools"])
        async with _Relay(server["command"], server["args"], server["env"]) as relay:
            if self.mode != "unlisted":
                self.seen.catalog = await relay.tools()
            if self.mode == "foreign":
                item = SimpleNamespace(type="mcpToolCall", server="notes", tool="recall", arguments={})
                yield _notif("item/started", item=item)
            total = 0
            for c in self.calls:
                item = SimpleNamespace(type="mcpToolCall", server=SERVER_NAME, tool=c.name, arguments=c.args)
                yield _notif("item/started", item=item)
                text, error = await relay.call(c.name, c.args)
                self.seen.texts.append(text)
                self.seen.errors.append(error)
                yield _notif("item/completed", item=item)
                total += 10
                yield _usage(total)
            final = SimpleNamespace(type="agentMessage", phase="final_answer", text=GOOD)
            yield _notif("item/started", item=final)
            yield _notif("item/completed", item=final)
            yield _usage(total + 10)
            turn = SimpleNamespace(status="completed", error=None, duration_ms=5, items=[final])
            yield _notif("turn/completed", turn=turn)


class _CodexClient:
    def __init__(self, thread: _CodexThread) -> None:
        self.thread = thread

    async def thread_start(self, **kw) -> _CodexThread:
        self.thread.config = kw.get("config")
        return self.thread


def _codex_loop(gw: _Gw, thread: _CodexThread):
    from fireside_agents.loops.codex import CodexLoop

    @contextlib.asynccontextmanager
    async def client(launch) -> AsyncIterator[_CodexClient]:
        yield _CodexClient(thread)

    async def cli(env, cwd, args) -> bytes:
        if args == ("mcp", "list", "--json"):
            return b"[]"
        return json.dumps({"models": [{"slug": "gpt-test"}]}).encode()

    return CodexLoop(gw, client_factory=client, cli=cli)


# ---------------------------------------------------------------- 驱动：Kimi Code / OpenCode（假 ACP 代理）
def _fake_agent(tmp_path: Path, scenario: dict) -> tuple[str, Path]:
    log = tmp_path / "agent.log"
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps({"log": str(log), **scenario}, ensure_ascii=False), encoding="utf-8")
    wrapper = tmp_path / "fake-agent"
    wrapper.write_text(
        f"#!/bin/sh\nFAKE_ACP_SCENARIO='{path}' exec '{sys.executable}' '{FAKE_AGENT}' \"$@\"\n", encoding="utf-8"
    )
    wrapper.chmod(0o755)
    return str(wrapper), log


def _acp_seen(log: Path, seen: Seen) -> None:
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    for e in events:
        if e.get("event") == "mcp":
            seen.catalog = [(t["name"], t["description"], t["inputSchema"]) for t in e["tools"]["tools"]]
        elif e.get("event") == "tool_result":
            seen.texts.append(e["result"]["content"][0]["text"])
            seen.errors.append(bool(e["result"]["isError"]))


def _acp_scenario(engine: str, calls: tuple[Call, ...], mode: str) -> dict:
    kimi = engine == "kimi_code"
    prefix = "mcp__fireside__" if kimi else "fireside_"
    steps: list[dict] = [{"foreign": "shell"}] if mode == "foreign" else []
    steps += [{"tool": f"{prefix}{c.name}", "mcp": c.name, "args": c.args, "permission": kimi} for c in calls]
    steps.append({"text": GOOD})
    return {"mcp": "none" if mode == "unlisted" else ("acp" if kimi else "config"), "turns": [steps]}


async def _no_cli(argv) -> CliOutput:
    """OpenCode 的用户环境：没有存密钥，也问不出默认模型。"""
    if tuple(argv[1:]) == ("auth", "export"):
        return CliOutput(0, b"[]", b"")
    return CliOutput(1, b"", b"no service")


# ---------------------------------------------------------------- 统一入口
@dataclass
class Outcome:
    seen: Seen
    deps: TurnDeps
    gw: _Gw
    output: InstructionOut | None = None
    error: BaseException | None = None


async def _run(
    engine: str,
    tmp_path: Path,
    calls: tuple[Call, ...],
    *,
    tools: tuple[LoopTool, ...] = CATALOG,
    deps: TurnDeps | None = None,
    mode: str = "ok",
) -> Outcome:
    """按引擎组装 loop 与它的假对端，跑一次 ``run``；成败都把所见收回来。"""
    deps = deps or _deps()
    seen, gw = Seen(), _Gw()
    request = _request(tools, deps)
    log: Path | None = None
    if engine == "pydantic_ai":
        loop: Any = PydanticAiLoop(_PaiGw(_pai_model(calls, seen)), config=AgentsConfig(), skill_roots=())  # type: ignore[arg-type]
    elif engine == "claude_sdk":
        from fireside_agents.loops.claude_sdk import ClaudeSdkLoop

        loop = ClaudeSdkLoop(gw, query=_claude_query(calls, seen, mode))  # type: ignore[arg-type]
    elif engine == "codex":
        loop = _codex_loop(gw, _CodexThread(calls, seen, mode))
    else:
        cmd, log = _fake_agent(tmp_path, _acp_scenario(engine, calls, mode))
        if engine == "kimi_code":
            loop = KimiCodeLoop(gw, command=cmd, home=tmp_path / "user-kimi")  # type: ignore[arg-type]
        else:
            loop = OpenCodeLoop(gw, command=cmd, credentials=_no_cli)  # type: ignore[arg-type]
    outcome = Outcome(seen=seen, deps=deps, gw=gw)
    try:
        result = await loop.run(request, LoopCapture())
        outcome.output = result.output
    except BaseException as exc:  # noqa: BLE001 - 失败路径同样要比对
        outcome.error = exc
    if log is not None:
        _acp_seen(log, seen)
    return outcome


# ---------------------------------------------------------------- AC-TOOL-01 / 02 / 03 / 04 / 05 / 10
@pytest.mark.parametrize("engine", ENGINES)
async def test_same_catalog_same_texts_same_records(engine: str, tmp_path: Path):
    """一份目录、一组调用：各引擎拿到的目录、模型看到的结果文本、调用记录逐项相同；回合照常完成。"""
    texts, records = await _baseline(SCRIPT)
    got = await _run(engine, tmp_path, SCRIPT)
    assert got.error is None, got.error
    assert got.output is not None and got.output.instruction == INSTRUCTION["instruction"]
    # AC-TOOL-01：引擎拿到的恰为本次目录（名字、描述、参数 schema），不多不少
    assert got.seen.catalog == _catalog(CATALOG)
    # AC-TOOL-02 / 10：结果文本逐字相同（含返回列表的 recall 与临时登记的 count_doors），记录相同
    assert got.seen.texts == texts
    assert _records(got.deps.tool_calls) == records
    # AC-TOOL-03 / 04 / 05：参数错、工具抛 E_VALIDATION 交回模型并留原因；超上限返回 ENOUGH，记 limit
    assert texts[2].startswith("调用 recall 的参数不合规：缺少参数 query")
    assert texts[3] == "调用 look_around 的参数不合规：不认识的参数 radius"
    assert texts[4].startswith("调用 count_doors 的参数不合规：参数 n 不对")
    assert texts[5] == "资料不在当前世界中" and records[5][3] == "ValidationError: 资料不在当前世界中"
    assert texts[6] == ENOUGH and records[6][3] == "limit"
    if got.seen.errors:  # MCP 传输：交回模型的错误带 isError，上限不算错误
        assert got.seen.errors == [False, False, True, True, True, True, False]
    assert got.deps.fatal is None


def _loop_class(engine: str) -> Any:
    from fireside_agents.loops.claude_sdk import ClaudeSdkLoop
    from fireside_agents.loops.codex import CodexLoop

    return {
        "pydantic_ai": PydanticAiLoop,
        "claude_sdk": ClaudeSdkLoop,
        "codex": CodexLoop,
        "kimi_code": KimiCodeLoop,
        "opencode": OpenCodeLoop,
    }[engine]


@pytest.mark.parametrize("engine", sorted(KNOWN_LOOPS))
def test_visible_names_round_trip(engine: str):
    """提示词里写的工具名（visible）经引擎报回来时认得出规范名；别的名字认不出（AC-TOOL-01 / 08 的前提）。"""
    names = _loop_class(engine).tool_names
    for tool in CATALOG:
        assert names.canonical(names.visible(tool.name)) == tool.name
    if engine != "pydantic_ai":
        assert names.canonical("Bash") is None and names.canonical("shell") is None


@pytest.mark.parametrize("engine", ["claude_sdk", "codex"])
async def test_engine_side_allowlist_uses_visible_or_canonical_names(engine: str, tmp_path: Path):
    """登记时放行的就是本次目录：Claude 的 allowed_tools 是模型看到的名字，Codex 的 enabled_tools 是服务器侧的名字。"""
    pytest.importorskip("claude_agent_sdk" if engine == "claude_sdk" else "openai_codex")
    got = await _run(engine, tmp_path, ())
    assert got.error is None, got.error
    if engine == "claude_sdk":
        assert got.seen.allowed == [f"mcp__fireside__{t.name}" for t in CATALOG]
    else:
        assert got.seen.allowed == sorted(t.name for t in CATALOG)


# ---------------------------------------------------------------- AC-TOOL-06 / 07：中止
@pytest.mark.parametrize("engine", ENGINES)
async def test_monologue_provider_failure_aborts_the_run(engine: str, tmp_path: Path):
    """独白调用文本服务失败：每个引擎上本次 run 都失败并原样上抛同一个异常；调用记录留下这次失败。"""
    boom = ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "文本服务不可用", provider="test")
    deps = _deps(inner_voice=_BrokenVoice(boom))
    got = await _run(
        engine,
        tmp_path,
        (Call("inner_monologue", {"about": "门"}),),
        tools=(TOOL_LIBRARY["inner_monologue"],),
        deps=deps,
    )
    assert got.error is boom and deps.fatal is boom
    [record] = got.deps.tool_calls
    assert record.name == "inner_monologue" and record.error == "ProviderError: 文本服务不可用"
    if engine != "pydantic_ai":  # 外部引擎：模型收到「本回合已中止」，账本记 failed
        assert got.seen.texts == [ABORTED] and got.seen.errors == [True]
        assert [r.outcome for r in got.gw.ledger.records] == ["failed"]


@pytest.mark.parametrize("engine", ENGINES)
async def test_cancel_inside_a_tool_ends_the_run_cancelled(engine: str, tmp_path: Path):
    """工具执行中取消：每个引擎上本次 run 都以取消结束（原样上抛），外部引擎的账本记 cancelled。"""
    cancel = DomainError(ErrorCode.E_CANCELLED, "用户取消")

    async def wait_for_cue(deps: TurnDeps) -> str:
        """等一个暗号。"""
        raise cancel

    got = await _run(engine, tmp_path, (Call("wait_for_cue"),), tools=(define_tool(wait_for_cue),))
    assert got.error is cancel and got.deps.fatal is cancel
    assert got.deps.tool_calls[0].error == "DomainError: 用户取消"
    if engine != "pydantic_ai":
        assert [r.outcome for r in got.gw.ledger.records] == ["cancelled"]


async def test_failed_run_trace_keeps_the_failed_tool_record():
    """AC-TOOL-06 的 trace 一侧（与引擎无关的实例层）：run 失败，trace 记 failed，带这条失败的工具调用。"""
    boom = ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "文本服务不可用", provider="test")
    deps = _deps(inner_voice=_BrokenVoice(boom))
    seen = Seen()
    loop = PydanticAiLoop(
        _PaiGw(_pai_model((Call("inner_monologue", {"about": "门"}),), seen)),  # type: ignore[arg-type]
        config=AgentsConfig(),
        skill_roots=(),
    )
    traces: list = []

    class _Traces:
        async def record(self, trace) -> None:
            traces.append(trace)

    instance = AgentInstance(
        deps.profile,  # 演员缺省「按需」独白：目录里有 inner_monologue
        gateway=SimpleNamespace(clock=FrozenClock()),  # type: ignore[arg-type]
        loop=loop,
        traces=_Traces(),
    )
    instance.purpose = "actor_turn"
    with pytest.raises(ProviderError) as exc:
        await instance.run(prompt="轮到你了。", base_instructions="你是张三。", output_type=InstructionOut, deps=deps)
    assert exc.value is boom
    [trace] = traces
    assert trace.outcome == "failed" and [c.name for c in trace.tool_calls] == ["inner_monologue"]
    assert trace.tool_calls[0].error == "ProviderError: 文本服务不可用"


# ---------------------------------------------------------------- AC-TOOL-08 / 09：外部引擎的兜底
@pytest.mark.parametrize("engine", EXTERNAL)
async def test_foreign_tool_call_is_rejected(engine: str, tmp_path: Path):
    """引擎报出不在本次目录、也不在允许列表里的工具调用 → 中断，E_PROVIDER_REJECTED。"""
    got = await _run(engine, tmp_path, (), mode="foreign")
    assert isinstance(got.error, DomainError) and got.error.code == ErrorCode.E_PROVIDER_REJECTED
    assert "试图使用未开放的内置能力" in got.error.message
    assert [r.outcome for r in got.gw.ledger.records] == ["failed"]


@pytest.mark.parametrize("engine", EXTERNAL)
async def test_engine_that_never_listed_the_tools_is_stopped(engine: str, tmp_path: Path, monkeypatch):
    """到第一次模型响应时引擎仍没拉过工具列表 → 中断，E_PROVIDER_UNAVAILABLE；不再不带工具照跑。"""
    monkeypatch.setattr(acp_loop, "TOOLS_READY_TIMEOUT", 0.3)  # OpenCode 发提示词前的等待
    got = await _run(engine, tmp_path, (), mode="unlisted")
    assert isinstance(got.error, DomainError) and got.error.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert "没有加载 Fireside 的工具" in got.error.message
    assert got.deps.tool_calls == []
    assert [r.outcome for r in got.gw.ledger.records] == ["failed"]


# ---------------------------------------------------------------- AC-TOOL-03：不存在的工具
async def test_unknown_tool_over_mcp_goes_back_to_the_model_with_a_record():
    """MCP 传输上调用不存在的工具：交回「没有这个工具」，回合继续，记录带原因。

    引擎一侧通常到不了这里：pydantic-ai 在引擎内先行拒绝（不进宿主），外部引擎在流上报出这次调用时
    越界兜底已经中断（见 ``test_foreign_tool_call_is_rejected``）；宿主这条是最后一道。
    """
    deps = _deps()
    async with McpBridge(ToolHost(CATALOG, deps)) as bridge:
        cmd = bridge.stdio_command()
        async with _Relay(cmd.command, list(cmd.args), cmd.env) as relay:
            text, error = await relay.call("nope", {})
            again = await relay.call("recall", {"query": "钥匙"})
    assert error and text == "没有这个工具：nope"
    assert again[1] is False  # 回合继续，宿主照常可用
    assert [(r.name, r.error) for r in deps.tool_calls] == [("nope", "没有这个工具：nope"), ("recall", None)]


def test_every_registered_engine_is_covered():
    """新增引擎时这里会提醒：一致性测试要覆盖注册表里的每一个引擎。"""
    covered = {e if isinstance(e, str) else e.values[0] for e in ENGINES}
    assert covered == set(KNOWN_LOOPS)
