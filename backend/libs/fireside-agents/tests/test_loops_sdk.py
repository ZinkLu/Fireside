"""SDK harness（claude_sdk / codex）的契约测试：全部用假会话 / 假客户端，不碰网络与 CLI。

覆盖：结构化输出与一次修复、工具绑定（进程内 MCP）、取消、模型名映射、计量入账与失败路径的部分观察。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

claude_agent_sdk = pytest.importorskip("claude_agent_sdk", reason="需要 fireside-agents[claude]")
pytest.importorskip("openai_codex", reason="需要 fireside-agents[codex]")

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ThinkingBlock
from fireside_agents import AgentsConfig, LoopCapture, LoopRequest, LoopTool
from fireside_agents.contracts import SeatInfo
from fireside_agents.loops.claude_sdk import MCP_SERVER, ClaudeSdkLoop
from fireside_agents.loops.codex import CATALOG_PATCH, ISOLATION_OVERRIDES, CodexLaunch, CodexLoop, _final_response
from fireside_agents.model import HarnessSettings, default_profile
from fireside_agents.outputs import InstructionOut
from fireside_agents.tools import TOOL_LIBRARY, TurnDeps, build_loop_tools
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import CallContext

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


class _Gw:
    def __init__(self, keys: dict | None = None) -> None:
        self.secrets = _Secrets(keys)
        self.ledger = _Ledger()
        self.clock = FrozenClock()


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
    assert options.env["ANTHROPIC_API_KEY"] == "sk-test"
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


async def test_claude_binds_neutral_tools_as_sdk_mcp():
    gw = _Gw()
    seen: dict = {}

    def fake_query_factory():
        async def query(*, prompt: str, options=None):
            seen["options"] = options
            yield _final(structured=INSTRUCTION)

        return query

    class Lens:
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

    deps = TurnDeps(
        profile=default_profile("chn_1", "actor", "seat_1"),
        ctx=CallContext(channel_id="chn_1", seat_id="seat_1"),
        config=AgentsConfig(),
        seat_lens=Lens(),
    )
    request = _request(tools=build_loop_tools(("recall",)), deps=deps)
    loop = ClaudeSdkLoop(gw, query=fake_query_factory())
    result = await loop.run(request, LoopCapture())
    assert result.output.instruction

    options = seen["options"]
    assert options.allowed_tools == [f"mcp__{MCP_SERVER}__recall"]

    # 绑定细节直接看 _sdk_tools 的产物（create_sdk_mcp_server 的返回是活字典，不保留工具清单）
    from claude_agent_sdk import create_sdk_mcp_server  # noqa: F401 - 与实现同源，确认可组装
    from fireside_agents.loops.claude_sdk import _sdk_tools
    from fireside_agents.loops.claude_sdk import _claude_sdk as sdk_of

    (tool,) = _sdk_tools(sdk_of(), request.tools, deps)
    assert tool.name == "recall" and tool.description == TOOL_LIBRARY["recall"].description
    assert dict(tool.input_schema) == dict(TOOL_LIBRARY["recall"].parameters)
    payload = await tool.handler({"query": "钥匙"})
    assert "只有本席位可见" in payload["content"][0]["text"]
    assert [c.name for c in deps.tool_calls] == ["recall"]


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


def _total(i: int, o: int, reasoning: int = 0):
    return SimpleNamespace(
        total=SimpleNamespace(
            input_tokens=i,
            cached_input_tokens=0,
            cache_write_input_tokens=0,
            output_tokens=o,
            reasoning_output_tokens=reasoning,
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
    def __init__(self, script):
        self.script = script  # 每次 turn/run 弹一个
        self.calls: list = []
        self.last_handle: _Handle | None = None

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


def _token_notif(i: int, o: int):
    return SimpleNamespace(
        method="thread/tokenUsageUpdated",
        payload={
            "token_usage": {
                "total": {
                    "input_tokens": i,
                    "cached_input_tokens": 0,
                    "cache_write_input_tokens": 0,
                    "output_tokens": o,
                    "reasoning_output_tokens": 0,
                }
            }
        },
    )


async def test_codex_success_usage_and_ledger():
    gw = _Gw(keys={"openai": "sk-oai"})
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
    assert (capture.usage.tokens_in, capture.usage.tokens_out) == (100, 10)  # 推理 token 计入输出
    assert capture.usage.cost_unknown and capture.requests == 1
    [rec] = gw.ledger.records
    assert (rec.provider, rec.model, rec.outcome) == ("codex", "gpt-5.4", "ok")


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


async def test_codex_rejects_foreign_provider_and_warns_on_tools():
    gw = _Gw()
    with pytest.raises(DomainError):
        await _codex_loop(gw, _Client(_Thread([]))).run(_request(model="anthropic:claude-x"), LoopCapture())


async def test_codex_isolated_home_with_api_key(tmp_path):
    gw = _Gw(keys={"openai": "sk-oai"})
    client = _Client(_Thread([{"result": _codex_result(json.dumps(INSTRUCTION, ensure_ascii=False))}]))
    launches: list[CodexLaunch] = []
    cli_calls: list = []
    await _codex_loop(gw, client, mcp=("never_listed",), launches=launches, cli_calls=cli_calls).run(
        _request(), LoopCapture()
    )

    [launch] = launches
    assert launch.env["OPENAI_API_KEY"] == "sk-oai"
    assert launch.env["CODEX_HOME"].startswith(
        launch.cwd.rsplit("/", 1)[0]
    )  # 空的临时 home，与工作目录同在本回合目录下
    # 有密钥时不读用户配置，也就不用停用 MCP；模型目录从同一个隔离 home 取
    assert [args for _, args in cli_calls] == [("debug", "models")]
    assert cli_calls[0][0]["CODEX_HOME"] == launch.env["CODEX_HOME"]
    assert launch.overrides[: len(ISOLATION_OVERRIDES)] == ISOLATION_OVERRIDES
    assert len(launch.overrides) == len(ISOLATION_OVERRIDES) + 1
    assert client.logged_in == "sk-oai"
    assert client.started["cwd"] == launch.cwd
    assert client.started["sandbox"].value == "read-only"
    import os

    assert not os.path.exists(launch.cwd)  # 回合结束临时目录即删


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


async def test_claude_probe_prefers_key_then_cli_login():
    from fireside_agents.loops.claude_sdk import probe_auth

    calls: list = []
    keyed = await probe_auth(_Gw({"anthropic": "sk-ant-test"}), cli=_cli(calls=calls))
    assert (keyed.ready, keyed.auth) == (True, "api_key") and calls == []  # 有钥匙就不问命令行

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


async def test_codex_probe_prefers_key_then_login_status():
    from fireside_agents.loops.codex import probe_auth

    calls: list = []
    keyed = await probe_auth(_Gw({"openai": "sk-test"}), cli=_cli(calls=calls))
    assert (keyed.ready, keyed.auth) == (True, "api_key") and calls == []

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
