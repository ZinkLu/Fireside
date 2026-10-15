"""SDK harness（claude_sdk / codex）的契约测试：全部用假会话 / 假客户端，不碰网络与 CLI。

覆盖：结构化输出与一次修复、工具绑定（Claude 进程内 MCP、Codex 经工具桥的 stdio MCP）、取消、模型名映射、
计量入账（Codex：累计用量、按模型响应计数、按目录价格估算费用）与失败路径的部分观察。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from types import SimpleNamespace

import pytest

claude_agent_sdk = pytest.importorskip("claude_agent_sdk", reason="需要 fireside-agents[claude]")
pytest.importorskip("openai_codex", reason="需要 fireside-agents[codex]")

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ThinkingBlock
from fireside_agents import AgentsConfig, LoopCapture, LoopRequest, LoopTool
from fireside_agents.contracts import SeatInfo
from fireside_agents.loops.claude_sdk import MCP_SERVER, ClaudeSdkLoop
from fireside_agents.loops._mcp_bridge import SERVER_NAME
from fireside_agents.loops._mcp_relay import TOKEN_ENV
from fireside_agents.loops.codex import CATALOG_PATCH, ISOLATION_OVERRIDES, CodexLaunch, CodexLoop, _final_response
from fireside_agents.model import HarnessSettings, default_profile
from fireside_agents.outputs import InstructionOut
from fireside_agents.tool_host import ABORTED, ToolHost
from fireside_agents.tools import TOOL_LIBRARY, TurnDeps, build_loop_tools, define_tool
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_kernel.money import cost_from_tokens
from fireside_llm import CallContext, ModelSpec, Tier
from fireside_llm.models.spec import ModelInfo

INSTRUCTION = {"instruction": "先到门边，别急着开口。"}


def _usage_dict(tokens_in: int, tokens_out: int) -> dict:
    return {
        "input_tokens": tokens_in,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "output_tokens": tokens_out,
    }


def _assistant(text: str, *, usage: dict | None = None) -> AssistantMessage:
    return AssistantMessage(content=[TextBlock(text=text)], model="claude-test", usage=usage)


def _final(
    *,
    result: str | None = None,
    structured=None,
    session: str = "sess-1",
    is_error: bool = False,
    usage: dict | None = None,
    cost: float | None = 0.00114,
    errors: list | None = None,
) -> ResultMessage:
    return ResultMessage(
        subtype="error_max_turns" if is_error else "success",
        duration_ms=12,
        duration_api_ms=8,
        is_error=is_error,
        num_turns=1,
        session_id=session,
        usage=usage if usage is not None else _usage_dict(120, 30),
        total_cost_usd=cost,
        result=result,
        structured_output=structured,
        errors=errors,
    )


class _Secrets:
    def __init__(self, keys: dict | None = None) -> None:
        self.keys = keys or {}

    def get(self, name: str) -> str | None:
        return self.keys.get(name)


class _Ledger:
    def __init__(self) -> None:
        self.records: list = []

    async def safe_record(self, rec) -> None:
        self.records.append(rec)


class _Catalog:
    def __init__(self, specs: tuple[ModelSpec, ...]) -> None:
        self.specs = {s.id: s for s in specs}

    def get(self, model_id: str) -> ModelSpec | None:
        return self.specs.get(model_id)


def _spec(name: str, *, price_in: int | None, price_out: int | None, cache_read: int | None = None) -> ModelSpec:
    return ModelSpec(
        id=f"openai:{name}",
        provider="openai",
        tier=Tier.standard,
        price_in=price_in,
        price_out=price_out,
        info=ModelInfo(price_cache_read=cache_read),
    )


class _Gw:
    def __init__(self, keys: dict | None = None, specs: tuple[ModelSpec, ...] = ()) -> None:
        self.secrets = _Secrets(keys)
        self.ledger = _Ledger()
        self.clock = FrozenClock()
        self.catalog = _Catalog(specs)


class _Lens:
    """演员的席位视角：回想只给本席位可见的记忆。"""

    seat_id = "seat_1"
    entity_id = "ent_1"
    name = "张三"

    async def recall(self, query, limit=6):
        return ["[钥匙] 一条只有本席位可见的记忆"]

    async def known_about(self, name, limit=8):
        return []

    async def surroundings(self):
        return "门边。"

    async def recent_inner(self, limit=3):
        return []


def _actor_deps() -> TurnDeps:
    return TurnDeps(
        profile=default_profile("chn_1", "actor", "seat_1"),
        ctx=CallContext(channel_id="chn_1", seat_id="seat_1"),
        config=AgentsConfig(),
        seat_lens=_Lens(),
    )


def _request(
    *,
    output_type=InstructionOut,
    model: str | None = None,
    cancel_check=None,
    tools: tuple[LoopTool, ...] = (),
    deps: TurnDeps | None = None,
) -> LoopRequest:
    ctx = CallContext(channel_id="chn_1", model_override=model, cancel_check=cancel_check)
    deps = deps or TurnDeps(profile=default_profile("chn_1", "director"), ctx=ctx, config=AgentsConfig())
    return LoopRequest(
        purpose="director_instruct",
        name="director.chn_1",
        prompt="本幕方向：守住门。",
        instructions="你是导演。",
        output_type=output_type,
        tools=tools,
        harness=HarnessSettings(),
        ctx=ctx,
        deps=deps,
        max_tool_calls=4,
    )


def _fake_query(messages_by_prompt: list[list]):
    """按调用次序回放消息列表；记录收到的 (prompt, options)。形状对齐真 SDK：异步生成器函数。"""
    calls: list = []

    async def query(*, prompt: str, options=None):
        calls.append((prompt, options))
        for m in messages_by_prompt[len(calls) - 1]:
            yield m

    return query, calls


def _failing_monologue(exc: BaseException) -> LoopTool:
    async def monologue(deps: TurnDeps, about: str) -> str:
        """在心里想一想。"""
        raise exc

    return define_tool(monologue)


# ---------------------------------------------------------------- claude_sdk


async def test_claude_success_with_structured_output_and_ledger():
    gw = _Gw(keys={"anthropic": "sk-test"})
    query, calls = _fake_query(
        [
            [
                _assistant("想一想", usage=_usage_dict(120, 5)),
                _final(structured=INSTRUCTION),
            ]
        ]
    )
    loop = ClaudeSdkLoop(gw, query=query)
    capture = LoopCapture()
    result = await loop.run(_request(), capture)

    assert result.output.instruction == INSTRUCTION["instruction"]
    assert capture.requests == 1
    assert (capture.usage.tokens_in, capture.usage.tokens_out) == (120, 30)
    assert capture.usage.cost_usd_micros == 1140 and not capture.usage.cost_unknown
    assert json.dumps(json.loads(capture.messages_json)[0]["content"][0]["text"], ensure_ascii=False)
    prompt, options = calls[0]
    assert prompt == "本幕方向：守住门。"
    assert options.system_prompt == "你是导演。"
    assert "ANTHROPIC_API_KEY" not in options.env
    assert options.output_format["type"] == "json_schema"
    assert options.tools == []  # 不暴露 Claude Code 的 Bash / Read / Edit 等内置工具
    assert options.setting_sources == [] and options.permission_mode == "bypassPermissions"

    [rec] = gw.ledger.records
    assert (rec.provider, rec.model, rec.outcome) == ("claude_sdk", "claude", "ok")
    assert (rec.tokens_in, rec.tokens_out, rec.channel_id) == (120, 30, "chn_1")


async def test_claude_repairs_once_via_session_resume():
    gw = _Gw()
    query, calls = _fake_query(
        [
            [
                _assistant("先想想", usage=_usage_dict(80, 6)),
                _final(result="不是 JSON", usage=_usage_dict(80, 10), cost=0.001),
            ],
            [
                _assistant("重写", usage=_usage_dict(40, 5)),
                _final(structured=INSTRUCTION, session="sess-1", usage=_usage_dict(40, 8), cost=0.0005),
            ],
        ]
    )
    loop = ClaudeSdkLoop(gw, query=query)
    capture = LoopCapture()
    result = await loop.run(_request(), capture)
    assert result.output.instruction == INSTRUCTION["instruction"]
    assert len(calls) == 2 and calls[1][1].resume == "sess-1"  # 修复回合接续会话
    assert "不合规" in calls[1][0]
    assert capture.requests == 2  # 两段会话各一条 assistant
    assert (capture.usage.tokens_in, capture.usage.tokens_out, capture.usage.cost_usd_micros) == (120, 18, 1500)
    assert gw.ledger.records[0].outcome == "repaired"


async def test_claude_invalid_after_repair_raises_output_invalid():
    gw = _Gw()
    query, _ = _fake_query([[_final(result="完全不是 JSON")], [_final(result="还是不行", session="sess-1")]])
    loop = ClaudeSdkLoop(gw, query=query)
    with pytest.raises(DomainError) as exc:
        await loop.run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert gw.ledger.records[0].outcome == "failed"


async def test_claude_cancellation_keeps_partial_usage():
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        if calls["n"] >= 3:  # 发请求前一次、第一条 assistant 一次；在下一条消息前取消
            raise DomainError(ErrorCode.E_CANCELLED, "用户取消")

    gw = _Gw()
    query, _ = _fake_query([[_assistant("想", usage=_usage_dict(60, 4)), _final(structured=INSTRUCTION)]])
    loop = ClaudeSdkLoop(gw, query=query)
    capture = LoopCapture()
    with pytest.raises(DomainError):
        await loop.run(_request(cancel_check=cancel), capture)
    assert capture.requests == 1 and (capture.usage.tokens_in, capture.usage.tokens_out) == (60, 4)
    assert gw.ledger.records[0].outcome == "cancelled"


async def test_claude_model_mapping_and_rejects_foreign_provider():
    gw = _Gw()
    query, calls = _fake_query([[_final(structured=INSTRUCTION)]])
    loop = ClaudeSdkLoop(gw, query=query)
    await loop.run(_request(model="anthropic:claude-x"), LoopCapture())
    assert calls[0][1].model == "claude-x"

    with pytest.raises(DomainError):
        await ClaudeSdkLoop(gw, query=query).run(_request(model="openai:gpt-5"), LoopCapture())


async def test_claude_registers_the_bridge_as_a_stdio_mcp_server():
    """登记写法：工具桥以 stdio 服务器 ``fireside`` 交给 Claude Code（与 Codex / Kimi / OpenCode 同一个中继），
    ``allowed_tools`` 只放行本回合的 ``mcp__fireside__*``，令牌只在环境变量里；关掉工具搜索，客户端工具超时不短于宿主。"""
    gw = _Gw()
    seen: dict = {}

    async def query(*, prompt: str, options=None):
        seen["options"] = options
        seen["mcp"] = await _call_bridged_tool(options.mcp_servers[MCP_SERVER], "recall", {"query": "钥匙"})
        yield _final(structured=INSTRUCTION)

    deps = _actor_deps()
    result = await ClaudeSdkLoop(gw, query=query).run(
        _request(tools=build_loop_tools(("recall",)), deps=deps), LoopCapture()
    )
    options = seen["options"]
    server = options.mcp_servers[MCP_SERVER]
    assert server["type"] == "stdio" and server["args"][:2] == ["-I", "-S"]
    token = server["env"][TOKEN_ENV]
    assert token and token not in " ".join([server["command"], *server["args"]])  # 令牌只在环境变量里
    assert options.allowed_tools == [f"mcp__{MCP_SERVER}__recall"]
    assert options.tools == [] and options.setting_sources == [] and options.strict_mcp_config
    assert options.env["ENABLE_TOOL_SEARCH"] == "false"
    assert int(options.env["MCP_TOOL_TIMEOUT"]) >= deps.config.tool_timeout_s * 1000
    assert [t["name"] for t in seen["mcp"]["tools"]] == ["recall"]
    assert [c.name for c in deps.tool_calls] == ["recall"]  # 经工具宿主执行
    assert result.output.instruction and gw.ledger.records[0].outcome == "ok"


async def test_claude_repair_session_does_not_register_tools():
    """修复回合续同一会话但不再登记工具：没有 MCP 服务器、没有放行的工具。"""
    gw = _Gw()
    seen: list = []

    async def query(*, prompt: str, options=None):
        seen.append(options)
        if len(seen) == 1:
            await _call_bridged_tool(options.mcp_servers[MCP_SERVER], "recall", {"query": "钥匙"})
            yield _final(result="不是 JSON")
        else:
            yield _final(structured=INSTRUCTION)

    deps = _actor_deps()
    await ClaudeSdkLoop(gw, query=query).run(_request(tools=build_loop_tools(("recall",)), deps=deps), LoopCapture())
    first, fix = seen
    assert first.mcp_servers and fix.resume == "sess-1"
    assert not fix.mcp_servers and not fix.allowed_tools
    assert gw.ledger.records[0].outcome == "repaired"


async def test_claude_error_result_message_raises():
    gw = _Gw()
    query, calls = _fake_query([[_final(is_error=True, errors=["boom"])]])
    loop = ClaudeSdkLoop(gw, query=query)
    with pytest.raises(DomainError) as exc:
        await loop.run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert len(calls) == 1  # 错误结果直接失败，不拿失败会话做输出修复


def test_claude_transcript_strips_thinking_when_disabled():
    from fireside_agents.loops._shared import dump_message, transcript_json

    msg = AssistantMessage(
        content=[ThinkingBlock(thinking="…", signature="sig"), TextBlock(text="台词")], model="claude-test"
    )
    dump = dump_message(msg)
    kinds = lambda blocks: ["thinking" if "thinking" in b else "text" for b in blocks]  # noqa: E731
    kept = json.loads(transcript_json([dump], keep_thinking=False))
    assert kinds(kept[0]["content"]) == ["text"]
    full = json.loads(transcript_json([dump], keep_thinking=True))
    assert kinds(full[0]["content"]) == ["thinking", "text"]


# ---------------------------------------------------------------- codex


def test_codex_final_response_matches_locked_sdk_item_shape():
    from openai_codex.generated.v2_all import AgentMessageThreadItem, MessagePhase, ThreadItem

    item = ThreadItem(
        root=AgentMessageThreadItem(
            id="item-1",
            type="agentMessage",
            text="最终回复",
            phase=MessagePhase.final_answer,
        )
    )
    assert _final_response([item]) == "最终回复"


def _codex_result(text: str | None, *, status: str = "completed", usage=None, duration_ms: int = 20):
    return SimpleNamespace(
        status=status, error=None, duration_ms=duration_ms, final_response=text, items=[], usage=usage, id="turn-1"
    )


def _total(i: int, o: int, *, reasoning: int = 0, cached: int = 0):
    """Codex 的 thread 累计用量：``input`` 已含缓存命中，``output`` 已含推理，total = input + output。"""
    return SimpleNamespace(
        total=SimpleNamespace(
            input_tokens=i,
            cached_input_tokens=cached,
            cache_write_input_tokens=0,
            output_tokens=o,
            reasoning_output_tokens=reasoning,
            total_tokens=i + o,
        )
    )


class _Handle:
    def __init__(self, notifications, result):
        self._notifications = notifications
        self._result = result
        self.interrupted = False

    def stream(self):
        async def gen():
            for n in self._notifications:
                yield n
            if self._result.usage is not None:
                yield SimpleNamespace(
                    method="thread/tokenUsage/updated",
                    payload=SimpleNamespace(token_usage=self._result.usage),
                )
            items = []
            if self._result.final_response is not None:
                item = SimpleNamespace(type="agentMessage", phase="final_answer", text=self._result.final_response)
                items.append(item)
                yield SimpleNamespace(method="item/completed", payload=SimpleNamespace(item=item))
            turn = SimpleNamespace(
                id=self._result.id,
                status=self._result.status,
                error=self._result.error,
                duration_ms=self._result.duration_ms,
                items=items,
            )
            yield SimpleNamespace(method="turn/completed", payload=SimpleNamespace(turn=turn))

        return gen()

    async def run(self):
        raise AssertionError("通知流已经消费，不能再调用 handle.run()")

    async def interrupt(self):
        self.interrupted = True


class _Thread:
    def __init__(self, script, *, model: str | None = None, provider: str = "openai"):
        self.script = script  # 每次 turn/run 弹一个
        self.calls: list = []
        self.last_handle: _Handle | None = None
        self.model = model  # thread/read 报的实际模型（None = 读不出）
        self.provider = provider
        self.config: dict | None = None  # thread_start 收到的 thread 级配置

    async def read(self, *, include_turns: bool = False):
        return SimpleNamespace(thread=SimpleNamespace(model=self.model, model_provider=self.provider))

    async def turn(self, prompt, *, output_schema=None, **kw):
        self.calls.append(("turn", prompt, output_schema))
        item = self.script.pop(0)
        handle = _Handle(item.get("notifications", []), item["result"])
        self.last_handle = handle
        return handle

    async def run(self, prompt, *, output_schema=None, **kw):
        self.calls.append(("run", prompt, output_schema))
        return self.script.pop(0)["result"]


class _Client:
    def __init__(self, thread: _Thread):
        self.thread = thread
        self.started: dict = {}
        self.logged_in: str | None = None

    async def login_api_key(self, key: str) -> None:
        self.logged_in = key

    async def thread_start(self, **kw):
        self.started = kw
        self.thread.config = kw.get("config")
        return self.thread


class _ClientCtx:
    def __init__(self, client: _Client):
        self.client = client

    async def __aenter__(self):
        return self.client

    async def __aexit__(self, *exc):
        return False


_CATALOG = {
    "models": [
        {"slug": "gpt-6.1-sol", "tool_mode": "code_mode_only", "multi_agent_version": "v2", "context_window": 1},
        {"slug": "gpt-5.5", "tool_mode": None, "apply_patch_tool_type": "freeform"},
    ]
}


def _codex_loop(
    gw, client: _Client, *, mcp: tuple[str, ...] = (), launches: list | None = None, cli_calls: list | None = None
) -> CodexLoop:
    """假客户端 + 假 codex CLI（测试绝不读本机的 Codex 配置）。"""

    def factory(launch: CodexLaunch):
        if launches is not None:
            launches.append(launch)
        return _ClientCtx(client)

    async def cli(env, cwd, args):
        if cli_calls is not None:
            cli_calls.append((dict(env), args))
        if args == ("mcp", "list", "--json"):
            return json.dumps([{"name": n, "enabled": True} for n in mcp]).encode()
        if args == ("debug", "models"):
            return json.dumps(_CATALOG).encode()
        raise AssertionError(args)

    return CodexLoop(gw, client_factory=factory, cli=cli)


def _token_notif(i: int, o: int, *, cached: int = 0):
    return SimpleNamespace(
        method="thread/tokenUsageUpdated",
        payload={
            "token_usage": {
                "total": {
                    "input_tokens": i,
                    "cached_input_tokens": cached,
                    "cache_write_input_tokens": 0,
                    "output_tokens": o,
                    "reasoning_output_tokens": 0,
                    "total_tokens": i + o,
                }
            }
        },
    )


async def test_codex_success_usage_and_ledger():
    gw = _Gw(keys={"openai": "sk-oai"}, specs=(_spec("gpt-5.4", price_in=1_250_000, price_out=10_000_000),))
    thread = _Thread(
        [
            {
                "notifications": [_token_notif(100, 7)],
                "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False), usage=_total(100, 7, reasoning=3)),
            }
        ]
    )
    client = _Client(thread)
    loop = _codex_loop(gw, client)
    capture = LoopCapture()
    result = await loop.run(_request(model="openai:gpt-5.4"), capture)

    assert result.output.instruction == INSTRUCTION["instruction"]
    assert client.started["base_instructions"] == "你是导演。"
    assert client.started["model"] == "gpt-5.4"
    assert client.started["ephemeral"] is True and client.started["approval_mode"].value == "deny_all"
    assert client.started["config"] is None  # 没有工具就不挂工具桥
    assert (capture.usage.tokens_in, capture.usage.tokens_out) == (100, 7)  # 推理已含在输出里，不再另加
    assert capture.requests == 1  # 同一累计值推送两次只算一次响应
    expected = cost_from_tokens(100, 1_250_000) + cost_from_tokens(7, 10_000_000)
    assert (capture.usage.cost_usd_micros, capture.usage.cost_unknown) == (expected, False)
    [rec] = gw.ledger.records
    assert (rec.provider, rec.model, rec.outcome) == ("codex", "gpt-5.4", "ok")
    assert (rec.cost_usd_micros, rec.cost_unknown) == (expected, False)


async def test_codex_counts_model_responses_and_prices_cached_input():
    """数值取自真实运行：一次工具往返 = 两次模型响应，第二次的输入大半命中缓存。"""
    gw = _Gw(specs=(_spec("gpt-6.1-sol", price_in=2_000_000, price_out=8_000_000, cache_read=200_000),))
    notifications = [_token_notif(1664, 26), _token_notif(3402, 50, cached=1536), _token_notif(3402, 50, cached=1536)]
    thread = _Thread(
        [{"notifications": notifications, "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}],
        model="gpt-6.1-sol",
    )
    capture = LoopCapture()
    await _codex_loop(gw, _Client(thread)).run(_request(), capture)

    assert capture.requests == 2
    assert (capture.usage.tokens_in, capture.usage.tokens_out) == (3402, 50)  # 缓存命中已含在输入里
    expected = (
        cost_from_tokens(3402 - 1536, 2_000_000) + cost_from_tokens(1536, 200_000) + cost_from_tokens(50, 8_000_000)
    )
    assert (capture.usage.cost_usd_micros, capture.usage.cost_unknown) == (expected, False)
    [rec] = gw.ledger.records
    assert (rec.model, rec.tokens_in, rec.tokens_out, rec.cost_usd_micros) == ("gpt-6.1-sol", 3402, 50, expected)


async def test_codex_records_the_model_it_actually_used():
    priced = _spec("gpt-6.1-sol", price_in=2_000_000, price_out=8_000_000)
    # 没指定模型：记 Codex 自选的；改道后按改道的记，目录不认识 → 费用未知
    rerouted = SimpleNamespace(method="model/rerouted", payload=SimpleNamespace(to_model="gpt-6-luna"))
    thread = _Thread(
        [
            {
                "notifications": [rerouted, _token_notif(10, 2)],
                "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False)),
            }
        ],
        model="gpt-6.1-sol",
    )
    gw = _Gw(specs=(priced,))
    capture = LoopCapture()
    await _codex_loop(gw, _Client(thread)).run(_request(), capture)
    assert capture.usage.model == "gpt-6-luna" and capture.usage.cost_unknown
    assert gw.ledger.records[0].model == "gpt-6-luna"

    # 用户的 Codex 配了别的提供方：同名模型也不按 OpenAI 的价格算
    thread = _Thread(
        [
            {
                "notifications": [_token_notif(10, 2)],
                "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False)),
            }
        ],
        model="gpt-6.1-sol",
        provider="ollama",
    )
    gw = _Gw(specs=(priced,))
    capture = LoopCapture()
    await _codex_loop(gw, _Client(thread)).run(_request(), capture)
    assert capture.usage.cost_unknown and gw.ledger.records[0].model == "gpt-6.1-sol"

    # 读不出 thread：按指定的模型记
    thread = _Thread([{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}])
    gw = _Gw()
    await _codex_loop(gw, _Client(thread)).run(_request(model="openai:gpt-5.4"), LoopCapture())
    assert gw.ledger.records[0].model == "gpt-5.4"


async def test_codex_repair_uses_same_thread():
    gw = _Gw()
    thread = _Thread(
        [
            {"result": _codex_result("不是 JSON", usage=_total(80, 5))},
            {"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False), usage=_total(120, 8))},
        ]
    )
    client = _Client(thread)
    loop = _codex_loop(gw, client)
    capture = LoopCapture()
    result = await loop.run(_request(), capture)
    assert result.output.instruction == INSTRUCTION["instruction"]
    assert thread.calls[0][0] == "turn" and thread.calls[1][0] == "turn"
    assert "不合规" in thread.calls[1][1]
    assert (capture.requests, capture.usage.tokens_in, capture.usage.tokens_out) == (2, 120, 8)
    assert gw.ledger.records[0].outcome == "repaired"


async def test_codex_cancellation_interrupts_turn():
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        if calls["n"] >= 4:  # 启动与发请求各一次；处理第一条通知后，在第二条前取消
            raise DomainError(ErrorCode.E_CANCELLED, "用户取消")

    gw = _Gw()
    handle_result = _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))
    thread = _Thread([{"notifications": [_token_notif(40, 5), _token_notif(1, 1)], "result": handle_result}])
    client = _Client(thread)
    loop = _codex_loop(gw, client)
    capture = LoopCapture()
    with pytest.raises(DomainError):
        await loop.run(_request(cancel_check=cancel), capture)
    assert thread.last_handle is not None and thread.last_handle.interrupted
    assert capture.usage is not None and capture.usage.tokens_in == 40  # 失败路径读流上的部分用量
    assert gw.ledger.records[0].outcome == "cancelled"


async def test_codex_failed_status_raises_provider_error():
    gw = _Gw()
    result = _codex_result(None, status="failed")
    result.error = SimpleNamespace(message="模型超时")
    thread = _Thread([{"result": result}])
    client = _Client(thread)
    loop = _codex_loop(gw, client)
    with pytest.raises(DomainError) as exc:
        await loop.run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID


async def test_codex_rejects_foreign_provider():
    gw = _Gw()
    with pytest.raises(DomainError):
        await _codex_loop(gw, _Client(_Thread([]))).run(_request(model="anthropic:claude-x"), LoopCapture())


async def test_codex_does_not_receive_fireside_api_key(tmp_path):
    gw = _Gw(keys={"openai": "sk-oai"})
    client = _Client(_Thread([{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}]))
    launches: list[CodexLaunch] = []
    cli_calls: list = []
    await _codex_loop(gw, client, mcp=("notes",), launches=launches, cli_calls=cli_calls).run(_request(), LoopCapture())
    [launch] = launches
    assert "OPENAI_API_KEY" not in launch.env and "CODEX_HOME" not in launch.env
    assert client.logged_in is None
    assert [args for _, args in cli_calls] == [("mcp", "list", "--json"), ("debug", "models")]
    assert "mcp_servers.notes.enabled=false" in launch.overrides
    assert client.started["sandbox"].value == "read-only"
    import os

    assert not os.path.exists(launch.cwd)


async def test_codex_without_key_disables_user_mcp_servers():
    gw = _Gw()
    client = _Client(_Thread([{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}]))
    launches: list[CodexLaunch] = []
    await _codex_loop(gw, client, mcp=("notes", "gh-tools"), launches=launches).run(_request(), LoopCapture())

    [launch] = launches
    assert "CODEX_HOME" not in launch.env and client.logged_in is None  # 沿用本机登录
    assert launch.overrides[: len(ISOLATION_OVERRIDES)] == ISOLATION_OVERRIDES
    assert launch.overrides[len(ISOLATION_OVERRIDES) : -1] == (
        "mcp_servers.notes.enabled=false",
        "mcp_servers.gh-tools.enabled=false",
    )
    assert launch.overrides[-1].startswith("model_catalog_json=")


async def test_codex_patches_model_catalog_tools_off():
    gw = _Gw()
    seen: dict = {}

    class _Peek(_Client):
        async def thread_start(self, **kw):
            path = json.loads(launches[0].overrides[-1].partition("=")[2])
            with open(path, encoding="utf-8") as f:
                seen.update(json.load(f))
            return await super().thread_start(**kw)

    launches: list[CodexLaunch] = []
    client = _Peek(_Thread([{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}]))
    await _codex_loop(gw, client, launches=launches).run(_request(), LoopCapture())

    assert [m["slug"] for m in seen["models"]] == ["gpt-6.1-sol", "gpt-5.5"]
    for m in seen["models"]:
        assert {k: m[k] for k in CATALOG_PATCH} == CATALOG_PATCH
    assert seen["models"][0]["context_window"] == 1  # 其余字段原样保留


async def test_codex_refuses_unescapable_mcp_server_name():
    gw = _Gw()
    with pytest.raises(DomainError) as exc:
        await _codex_loop(gw, _Client(_Thread([])), mcp=("a.b",)).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert gw.ledger.records[0].outcome == "failed"


async def test_codex_tool_item_fails_closed():
    gw = _Gw()
    tool_item = SimpleNamespace(type="commandExecution", command="cat fireside.db")
    thread = _Thread(
        [
            {
                "notifications": [SimpleNamespace(method="item/started", payload=SimpleNamespace(item=tool_item))],
                "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False)),
            }
        ]
    )
    with pytest.raises(DomainError) as exc:
        await _codex_loop(gw, _Client(thread)).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert thread.last_handle is not None and thread.last_handle.interrupted
    assert gw.ledger.records[0].outcome == "failed"


async def _call_bridged_tool(server: dict, tool: str, args: dict) -> dict:
    """像 Codex 那样按 thread 级配置启动 stdio MCP 服务器（中继），握手、列工具后调用一个。"""
    proc = await asyncio.create_subprocess_exec(
        server["command"],
        *server["args"],
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        env={**os.environ, **server["env"]},
    )
    assert proc.stdin is not None and proc.stdout is not None
    steps = (
        ("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}),
        ("tools/list", {}),
        ("tools/call", {"name": tool, "arguments": args}),
    )
    replies = []
    for i, (method, params) in enumerate(steps, 1):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}).encode() + b"\n")
        await proc.stdin.drain()
        replies.append(json.loads(await asyncio.wait_for(proc.stdout.readline(), 10)))
    proc.stdin.close()
    assert await asyncio.wait_for(proc.wait(), 10) == 0
    return {"tools": replies[1]["result"]["tools"], "call": replies[2]["result"]}


class _BridgeThread(_Thread):
    """像 Codex 那样：turn 开始时连上 thread 级配置里的工具桥调一次工具，并在通知流里报这次 MCP 调用。"""

    def __init__(self, script, *, tool: str, args: dict):
        super().__init__(script)
        self.tool, self.args = tool, args
        self.mcp: dict = {}

    async def turn(self, prompt, *, output_schema=None, **kw):
        assert self.config is not None
        self.mcp = await _call_bridged_tool(self.config["mcp_servers"][SERVER_NAME], self.tool, self.args)
        item = SimpleNamespace(type="mcpToolCall", server=SERVER_NAME, tool=self.tool, status="completed")
        done = SimpleNamespace(method="item/completed", payload=SimpleNamespace(item=item))
        self.script[0].setdefault("notifications", []).insert(0, done)
        return await super().turn(prompt, output_schema=output_schema, **kw)


async def test_codex_bridges_role_tools_as_thread_mcp_server():
    gw = _Gw()
    deps = _actor_deps()
    thread = _BridgeThread(
        [{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}], tool="recall", args={"query": "钥匙"}
    )
    client = _Client(thread)
    request = _request(tools=build_loop_tools(("recall",)), deps=deps)
    result = await _codex_loop(gw, client).run(request, LoopCapture())

    server = client.started["config"]["mcp_servers"][SERVER_NAME]
    assert server["enabled_tools"] == ["recall"] and server["default_tools_approval_mode"] == "approve"
    assert server["tool_timeout_sec"] >= deps.config.tool_timeout_s  # 客户端不先于宿主放弃（Codex 缺省 60 秒）
    token = server["env"][TOKEN_ENV]
    assert token and token not in " ".join([server["command"], *server["args"]])  # 令牌只在环境变量里
    assert [t["name"] for t in thread.mcp["tools"]] == ["recall"]
    assert "只有本席位可见" in thread.mcp["call"]["content"][0]["text"]
    assert [c.name for c in deps.tool_calls] == ["recall"]  # 经中立工具执行（上限与记录都在那里）
    assert result.output.instruction and gw.ledger.records[0].outcome == "ok"


async def test_codex_tool_failure_aborts_run():
    """D2：桥上工具抛 ProviderError → 桥回「本回合已中止」的 isError，宿主记 fatal，下一个检查点中断 turn
    （``interrupt``）并把原异常原样上抛（跨引擎的部分见 ``test_tool_conformance``）。"""
    boom = ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "文本服务不可用", provider="test")
    gw = _Gw()
    thread = _BridgeThread(
        [{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}], tool="monologue", args={"about": "门"}
    )
    client = _Client(thread)
    deps = _actor_deps()
    with pytest.raises(ProviderError) as exc:
        await _codex_loop(gw, client).run(_request(tools=(_failing_monologue(boom),), deps=deps), LoopCapture())
    assert exc.value is boom and deps.fatal is boom  # 原异常同一对象
    assert thread.mcp["call"]["isError"] is True and thread.mcp["call"]["content"][0]["text"] == ABORTED
    assert deps.tool_calls[0].error.startswith("ProviderError")  # 失败也留调用记录
    assert thread.last_handle is not None and thread.last_handle.interrupted
    assert gw.ledger.records[0].outcome == "failed"


async def test_codex_stops_after_too_many_model_responses():
    """步数兜底（Codex 没有对应配置）：一个 turn 里模型响应数超过 max_tool_calls + 3 即中断，与内置引擎同一说法。"""
    gw = _Gw()
    responses = [_token_notif(10 * (i + 1), 1) for i in range(4 + 3 + 1)]  # max_tool_calls = 4：第 8 次响应越线
    thread = _Thread(
        [{"notifications": responses, "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}]
    )
    with pytest.raises(DomainError) as exc:
        await _codex_loop(gw, _Client(thread)).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID and exc.value.message == "没有在限定的步数内得到结果"
    assert thread.last_handle is not None and thread.last_handle.interrupted
    assert gw.ledger.records[0].outcome == "failed"


@pytest.mark.parametrize(("server", "tool"), [("notes", "recall"), (SERVER_NAME, "search_facts")])
async def test_codex_rejects_tool_calls_outside_the_bridge(server: str, tool: str):
    gw = _Gw()
    item = SimpleNamespace(type="mcpToolCall", server=server, tool=tool, status="inProgress")
    thread = _Thread(
        [
            {
                "notifications": [SimpleNamespace(method="item/started", payload=SimpleNamespace(item=item))],
                "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False)),
            }
        ]
    )
    request = _request(tools=build_loop_tools(("recall",)), deps=_actor_deps())
    with pytest.raises(DomainError) as exc:
        await _codex_loop(gw, _Client(thread)).run(request, LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert gw.ledger.records[0].outcome == "failed"


def _mcp_item(server: str, tool: str, arguments: dict | None = None):
    return SimpleNamespace(type="mcpToolCall", server=server, tool=tool, arguments=arguments or {}, status="inProgress")


@pytest.mark.parametrize(
    ("item", "allowed"),
    [
        (_mcp_item(SERVER_NAME, "recall"), True),
        (_mcp_item(SERVER_NAME, "search_facts"), False),  # 不是本回合的工具
        (_mcp_item("notes", "recall"), False),  # 别的 MCP 服务器
        # Codex 关不掉的资源工具（server = codex）：只放行不指定服务器或指向工具桥的
        (_mcp_item("codex", "list_mcp_resources"), True),
        (_mcp_item("codex", "list_mcp_resource_templates", {"server": SERVER_NAME}), True),
        (_mcp_item("codex", "read_mcp_resource", {"server": SERVER_NAME, "uri": "x"}), True),
        (_mcp_item("codex", "list_mcp_resources", {"server": "notes"}), False),
        (_mcp_item("codex", "read_mcp_resource", {"uri": "file:///fireside.db"}), False),
        (_mcp_item("codex", "recall"), False),
        (SimpleNamespace(type="commandExecution", command="cat fireside.db"), False),
    ],
)
def test_codex_item_guard_only_lets_bridge_calls_through(item, allowed: bool):
    from fireside_agents.loops._shared import ToolGuard
    from fireside_agents.loops.codex import TOOL_NAMES, _check_item_allowed

    guard = ToolGuard(TOOL_NAMES, {"recall"}, provider="codex", title="Codex")
    if allowed:
        _check_item_allowed(item, guard)
    else:
        with pytest.raises(DomainError) as exc:
            _check_item_allowed(item, guard)
        assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED


async def test_codex_refuses_user_mcp_server_with_the_bridge_name_only_when_bridging():
    gw = _Gw()
    request = _request(tools=build_loop_tools(("recall",)), deps=_actor_deps())
    with pytest.raises(DomainError) as exc:
        await _codex_loop(gw, _Client(_Thread([])), mcp=(SERVER_NAME,)).run(request, LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE

    launches: list[CodexLaunch] = []
    client = _Client(_Thread([{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}]))
    await _codex_loop(gw, client, mcp=(SERVER_NAME,), launches=launches).run(_request(), LoopCapture())
    assert f"mcp_servers.{SERVER_NAME}.enabled=false" in launches[0].overrides  # 没有工具时照常停用


def _strict_violations(node, path="$") -> list[str]:
    """OpenAI strict 结构化输出的硬性要求：对象 additionalProperties=false 且全部属性必填，不带 default。"""
    bad: list[str] = []
    if isinstance(node, list):
        for i, v in enumerate(node):
            bad += _strict_violations(v, f"{path}[{i}]")
    elif isinstance(node, dict):
        if "properties" in node and (
            node.get("additionalProperties") is not False or set(node.get("required", ())) != set(node["properties"])
        ):
            bad.append(path)
        if "default" in node:
            bad.append(f"{path}.default")
        for k, v in node.items():
            bad += _strict_violations(v, f"{path}.{k}")
    return bad


async def test_codex_sends_strict_output_schema_and_parses_nulls():
    """Codex 以 strict 发出 output_schema：pydantic 原样的 schema 会被 400 拒（真实运行发现）。"""
    from fireside_agents.outputs import TurnOutput

    assert _strict_violations(TurnOutput.model_json_schema())  # 原样的 schema 确实不合规
    gw = _Gw()
    reply = {"speech": "亲，我先核对。", "action": None, "structured": None, "request_sub_channel": None}
    reply |= {k: None for k in TurnOutput.model_fields if k not in reply}
    thread = _Thread([{"result": _codex_result(json.dumps(reply, ensure_ascii=False))}])
    result = await _codex_loop(gw, _Client(thread)).run(_request(output_type=TurnOutput), LoopCapture())

    sent = thread.calls[0][2]
    assert _strict_violations(sent) == []
    assert "$defs" in sent and sent["$defs"]["TripleOut"]["required"] == list(sent["$defs"]["TripleOut"]["properties"])
    assert result.output.speech == "亲，我先核对。" and gw.ledger.records[0].outcome == "ok"


async def test_codex_transcript_skips_streaming_deltas():
    gw = _Gw()
    delta = SimpleNamespace(method="item/agentMessage/delta", payload={"delta": "亲"})
    thread = _Thread(
        [
            {
                "notifications": [delta, delta, _token_notif(10, 2)],
                "result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False)),
            }
        ]
    )
    capture = LoopCapture()
    await _codex_loop(gw, _Client(thread)).run(_request(), capture)
    methods = [m["method"] for m in json.loads(capture.messages_json or "[]")]
    assert "item/agentMessage/delta" not in methods and "thread/tokenUsageUpdated" in methods


# ---------------------------------------------------------------- 登录探测（设置页）
def _cli(returncode: int = 0, stdout: bytes = b"", stderr: bytes = b"", calls: list | None = None):
    from fireside_agents.loops._shared import CliOutput

    async def run(argv):
        if calls is not None:
            calls.append(tuple(argv))
        return CliOutput(returncode, stdout, stderr)

    return run


async def test_claude_probe_uses_own_cli_login():
    from fireside_agents.loops.claude_sdk import probe_auth

    calls: list = []
    keyed = await probe_auth(_Gw({"anthropic": "sk-ant-test"}), cli=_cli(stdout=b'{"loggedIn": false}', calls=calls))
    assert (keyed.ready, keyed.auth) == (False, None) and calls

    status = json.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "someone@example.com"}).encode()
    login = await probe_auth(_Gw(), cli=_cli(stdout=status, calls=calls))
    assert (login.ready, login.auth) == (True, "login") and "Claude 账号" in login.detail
    assert "example.com" not in login.detail  # 账号信息不回传
    assert calls and calls[0][1:] == ("auth", "status")

    logged_out = json.dumps({"loggedIn": False, "authMethod": "none"}).encode()
    out = await probe_auth(_Gw(), cli=_cli(returncode=1, stdout=logged_out))
    assert (out.ready, out.auth) == (False, None)

    unknown = await probe_auth(_Gw(), cli=_cli(stdout=b"not json"))
    assert unknown.ready is None

    async def no_cli(argv):
        return None

    assert (await probe_auth(_Gw(), cli=no_cli)).ready is None


async def test_codex_probe_uses_own_login_status():
    from fireside_agents.loops.codex import probe_auth

    calls: list = []
    keyed = await probe_auth(_Gw({"openai": "sk-test"}), cli=_cli(returncode=1, calls=calls))
    assert (keyed.ready, keyed.auth) == (False, None) and calls

    login = await probe_auth(_Gw(), cli=_cli(stderr=b"Logged in using ChatGPT\n", calls=calls))
    assert (login.ready, login.auth) == (True, "login") and "ChatGPT" in login.detail
    assert calls and calls[0][1:] == ("login", "status")

    out = await probe_auth(_Gw(), cli=_cli(returncode=1, stderr=b"Not logged in\n"))
    assert (out.ready, out.auth) == (False, None) and "codex login" in out.detail

    async def no_cli(argv):
        return None

    assert (await probe_auth(_Gw(), cli=no_cli)).ready is None


async def test_run_cli_reports_exit_code_and_missing_binary(tmp_path):
    import sys

    from fireside_agents.loops._shared import run_cli

    ok = await run_cli((sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"))
    assert ok is not None and (ok.returncode, ok.stdout.strip(), ok.stderr.strip()) == (3, b"out", b"err")
    assert await run_cli((str(tmp_path / "missing-binary"), "status")) is None
    slow = await run_cli((sys.executable, "-c", "import time; time.sleep(5)"), timeout=0.2)
    assert slow is None


async def test_codex_forwards_native_answer_deltas_without_reasoning():
    from dataclasses import replace

    observed = []
    partial = '{"instruction":"先到'
    full = json.dumps(INSTRUCTION, ensure_ascii=False)
    # 真实 SDK 的属性是 item_id，线上 JSON 名是 itemId。
    from openai_codex.generated.v2_all import AgentMessageDeltaNotification

    notifications = [
        SimpleNamespace(method="item/reasoning/textDelta", payload=SimpleNamespace(delta="不要显示的思考")),
        *[
            SimpleNamespace(
                method="item/agentMessage/delta",
                payload=AgentMessageDeltaNotification(
                    itemId="answer-1", threadId="thread-1", turnId="turn-1", delta=fragment
                ),
            )
            for fragment in (partial, full[len(partial) :])
        ],
    ]
    # 去掉 JSON 默认冒号后的空格，让第二个增量与第一段连续。
    full = '{"instruction":"先到门边，别急着开口。"}'
    notifications[-1].payload.delta = full[len(partial) :]
    thread = _Thread([{"notifications": notifications, "result": _codex_result(full)}])
    result = await _codex_loop(_Gw(), _Client(thread)).run(
        replace(_request(), on_output=observed.append), LoopCapture()
    )
    assert observed == [partial, full]
    assert result.output.instruction == INSTRUCTION["instruction"]


async def test_claude_forwards_partial_structured_output_without_tool_or_thinking_content():
    from dataclasses import replace
    from claude_agent_sdk import StreamEvent

    def event(payload):
        return StreamEvent(uuid="event", session_id="session", event=payload)

    observed = []
    partial = '{"instruction":"先到'
    full = '{"instruction":"先到门边，别急着开口。"}'
    query, calls = _fake_query(
        [
            [
                event({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}}),
                event(
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "thinking_delta", "thinking": "私密思考"},
                    }
                ),
                event(
                    {
                        "type": "content_block_start",
                        "index": 1,
                        "content_block": {"type": "tool_use", "name": "read_wiki"},
                    }
                ),
                event(
                    {
                        "type": "content_block_delta",
                        "index": 1,
                        "delta": {"type": "input_json_delta", "partial_json": "工具参数"},
                    }
                ),
                event(
                    {
                        "type": "content_block_start",
                        "index": 2,
                        "content_block": {"type": "tool_use", "name": "StructuredOutput"},
                    }
                ),
                event(
                    {
                        "type": "content_block_delta",
                        "index": 2,
                        "delta": {"type": "input_json_delta", "partial_json": partial},
                    }
                ),
                event(
                    {
                        "type": "content_block_delta",
                        "index": 2,
                        "delta": {"type": "input_json_delta", "partial_json": full[len(partial) :]},
                    }
                ),
                _assistant(full),
                _final(structured=INSTRUCTION),
            ]
        ]
    )
    capture = LoopCapture()
    await ClaudeSdkLoop(_Gw(), query=query).run(replace(_request(), on_output=observed.append), capture)
    assert calls[0][1].include_partial_messages is True
    assert observed == [partial, full]
    assert "StreamEvent" not in capture.messages_json


@pytest.mark.parametrize("engine", ["codex", "claude_sdk"])
async def test_sdk_transport_cancellation_retains_partial_usage_once(engine):
    from dataclasses import replace

    def cancel():
        raise asyncio.CancelledError("浏览器已断开")

    gateway = _Gw()
    if engine == "codex":
        thread = _Thread([{"notifications": [_token_notif(50, 3)], "result": _codex_result(json.dumps(INSTRUCTION))}])
        loop = _codex_loop(gateway, _Client(thread))
        original = _Handle.stream

        class CancellingHandle(_Handle):
            def stream(self):
                async def events():
                    async for event in original(self):
                        yield event
                        cancel()

                return events()

        async def turn(*args, **kwargs):
            thread.last_handle = CancellingHandle([_token_notif(50, 3)], _codex_result(json.dumps(INSTRUCTION)))
            return thread.last_handle

        thread.turn = turn
    else:

        async def query(*, prompt, options):
            yield _assistant("部分回复", usage=_usage_dict(50, 3))
            cancel()

        loop = ClaudeSdkLoop(gateway, query=query)
    capture = LoopCapture()
    with pytest.raises(asyncio.CancelledError):
        await loop.run(_request(), capture)
    assert len(gateway.ledger.records) == 1
    record = gateway.ledger.records[0]
    assert record.outcome == "cancelled"
    assert (record.tokens_in, record.tokens_out) == (50, 3)
    if engine == "codex":
        assert thread.last_handle.interrupted
