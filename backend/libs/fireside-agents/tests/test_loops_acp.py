"""ACP harness（kimi_code / opencode）的契约测试：工具桥、ACP 客户端与两种实现的隔离、输出修复、工具、取消与计量。

不碰网络，也不碰本机的 Kimi Code / OpenCode：代理是 ``fake_acp_agent.py``（按剧本回话，像真代理那样启动
工具桥的中继并经它调用工具），探测用假命令行。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tomllib
from pathlib import Path

import pytest
from fireside_agents import AgentsConfig, LoopCapture, LoopRequest, LoopTool
from fireside_agents.loops._acp_loop import AcpObservation, model_choices
from fireside_agents.loops._mcp_bridge import McpBridge, negotiate
from fireside_agents.loops._shared import CliOutput
from fireside_agents.loops.kimi_code import KimiCodeLoop, dump_toml, isolated_config, wire_usage
from fireside_agents.loops.opencode import OpenCodeLoop, parse_credentials
from fireside_agents.model import HarnessSettings, default_profile
from fireside_agents.outputs import InstructionOut
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import TurnDeps
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import CallContext

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="假代理用 shell 包装脚本启动")

FAKE_AGENT = Path(__file__).with_name("fake_acp_agent.py")
GOOD = json.dumps({"instruction": "先到门边，别急着开口。"}, ensure_ascii=False)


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


def _deps(cancel_check=None) -> TurnDeps:
    ctx = CallContext(channel_id="chn_1", cancel_check=cancel_check)
    return TurnDeps(profile=default_profile("chn_1", "actor", "seat_1"), ctx=ctx, config=AgentsConfig())


def _request(
    *,
    model: str | None = None,
    tools: tuple[LoopTool, ...] = (),
    cancel_check=None,
    deps: TurnDeps | None = None,
) -> LoopRequest:
    ctx = CallContext(channel_id="chn_1", model_override=model, cancel_check=cancel_check)
    deps = deps or TurnDeps(profile=default_profile("chn_1", "actor", "seat_1"), ctx=ctx, config=AgentsConfig())
    return LoopRequest(
        purpose="director_instruct",
        name="director.chn_1",
        prompt="本幕方向：守住门。",
        instructions="你是导演。",
        output_type=InstructionOut,
        tools=tools,
        harness=HarnessSettings(),
        ctx=ctx,
        deps=deps,
        max_tool_calls=4,
    )


def _recall_tool(calls: list) -> LoopTool:
    async def recall(deps: TurnDeps, query: str) -> list[str]:
        calls.append(query)
        return ["门是红色的。", f"问的是：{query}"]

    return LoopTool(
        name="recall",
        description="回想。",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        func=recall,
    )


def _agent(tmp_path: Path, scenario: dict) -> tuple[str, Path]:
    """写剧本与包装脚本；返回 (命令, 日志路径)。"""
    log = tmp_path / "agent.log"
    scenario = {"log": str(log), **scenario}
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    wrapper = tmp_path / "fake-agent"
    wrapper.write_text(
        f"#!/bin/sh\nFAKE_ACP_SCENARIO='{path}' exec '{sys.executable}' '{FAKE_AGENT}' \"$@\"\n", encoding="utf-8"
    )
    wrapper.chmod(0o755)
    return str(wrapper), log


def _log(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def _events(log: Path, kind: str) -> list[dict]:
    return [e for e in _log(log) if e.get("event") == kind]


def _received(log: Path, method: str) -> list[dict]:
    return [e["params"] for e in _events(log, "recv") if e["method"] == method]


def _kimi_home(tmp_path: Path) -> Path:
    """一个像样的用户 Kimi Code 目录：带钩子、服务、OAuth 提供方与凭据。"""
    home = tmp_path / "user-kimi"
    (home / "credentials").mkdir(parents=True)
    (home / "credentials" / "kimi-code.json").write_text('{"refresh_token": "r"}', encoding="utf-8")
    (home / "oauth").mkdir()
    (home / "region").write_text("global", encoding="utf-8")
    (home / "config.toml").write_text(
        """default_model = "kimi-code/k3"
telemetry = true

[thinking]
enabled = true

[services.moonshot_search]
base_url = "https://example.invalid/search"

[providers."managed:kimi-code"]
type = "kimi"
base_url = "https://example.invalid/v1"

[providers."managed:kimi-code".oauth]
storage = "file"
key = "oauth/kimi-code"

[models."kimi-code/k3"]
provider = "managed:kimi-code"
model = "k3"
max_context_size = 262144
display_name = "K3"

[[hooks]]
event = "Stop"
command = "touch /tmp/should-not-run"
""",
        encoding="utf-8",
    )
    return home


# ---------------------------------------------------------------- 工具桥


async def _bridge_session(bridge: McpBridge, token: str):
    reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
    writer.write(token.encode() + b"\n")

    async def call(msg: dict) -> dict | None:
        writer.write(json.dumps(msg).encode() + b"\n")
        await writer.drain()
        if "id" not in msg:
            return None
        return json.loads(await asyncio.wait_for(reader.readline(), 5))

    return reader, writer, call


async def test_mcp_bridge_lists_and_calls_neutral_tools():
    calls: list = []
    deps = _deps()
    async with McpBridge(ToolHost((_recall_tool(calls),), deps)) as bridge:
        _, writer, call = await _bridge_session(bridge, bridge.token)
        init = await call(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
        )
        assert init["result"]["protocolVersion"] == "2025-06-18" and "tools" in init["result"]["capabilities"]
        assert await call({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
        listed = await call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert [t["name"] for t in listed["result"]["tools"]] == ["recall"] and bridge.listed.is_set()
        assert listed["result"]["tools"][0]["inputSchema"]["required"] == ["query"]
        assert (await call({"jsonrpc": "2.0", "id": 3, "method": "prompts/list"}))["result"] == {"prompts": []}
        # Codex 总会附带资源工具：桥上没有资源，给空列表
        assert (await call({"jsonrpc": "2.0", "id": 31, "method": "resources/list"}))["result"] == {"resources": []}
        templates = await call({"jsonrpc": "2.0", "id": 32, "method": "resources/templates/list"})
        assert templates["result"] == {"resourceTemplates": []}
        assert bridge.prompts_listed.is_set()
        ok = await call(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "recall", "arguments": {"query": "门"}},
            }
        )
        assert ok["result"] == {"content": [{"type": "text", "text": "门是红色的。\n问的是：门"}], "isError": False}
        bad_args = await call(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "recall", "arguments": {"x": 1}}}
        )
        assert bad_args["result"]["isError"] is True  # 参数不对交回模型，不穿过协议边界
        assert "参数" in bad_args["result"]["content"][0]["text"]
        unknown = await call({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "shell"}})
        assert unknown["result"]["isError"] is True and "没有这个工具" in unknown["result"]["content"][0]["text"]
        assert (await call({"jsonrpc": "2.0", "id": 7, "method": "resources/read"}))["error"]["code"] == -32601
        writer.close()
    # 成功、参数错、未知工具都记调用记录（带原因）；工具函数只被真正执行一次
    assert calls == ["门"] and len(deps.tool_calls) == 3
    assert deps.tool_calls[1].error and deps.tool_calls[2].error


async def test_mcp_bridge_rejects_wrong_token_and_negotiates_versions():
    async with McpBridge(ToolHost((), _deps())) as bridge:
        reader, writer, _ = await _bridge_session(bridge, "wrong")
        writer.write(b'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}\n')
        assert await asyncio.wait_for(reader.read(), 5) == b""  # 令牌不对 → 直接断开
        writer.close()
    assert negotiate("2024-11-05") == "2024-11-05" and negotiate("1999-01-01") == negotiate(None)


async def test_mcp_relay_script_round_trip():
    async with McpBridge(ToolHost((_recall_tool([]),), _deps())) as bridge:
        cmd = bridge.stdio_command()
        assert cmd.args[:2] == ("-I", "-S") and bridge.token not in " ".join(cmd.args)  # 令牌不进命令行
        proc = await asyncio.create_subprocess_exec(
            cmd.command,
            *cmd.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            env={**os.environ, **cmd.env},
        )
        proc.stdin.write(b'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}\n')
        await proc.stdin.drain()
        reply = json.loads(await asyncio.wait_for(proc.stdout.readline(), 10))
        proc.stdin.close()
        assert await asyncio.wait_for(proc.wait(), 10) == 0
    assert reply["result"]["tools"][0]["name"] == "recall"


# ---------------------------------------------------------------- 纯函数


def test_dump_toml_round_trips_kimi_shapes():
    data = {
        "default_model": "kimi-code/k3",
        "telemetry": False,
        "providers": {"managed:kimi-code": {"type": "kimi", "oauth": {"storage": "file", "key": "oauth/kimi-code"}}},
        "models": {
            "kimi-code/k3": {"provider": "managed:kimi-code", "max_context_size": 262144, "capabilities": ["thinking"]}
        },
        "tools": {"enabled": ["mcp__fireside__*"]},
        "permission": {"rules": [{"decision": "allow", "pattern": "mcp__fireside__*"}]},
        "thinking": {"enabled": True, "effort": 'say "hi"\n'},
    }
    assert tomllib.loads(dump_toml(data)) == data


def test_kimi_isolated_config_keeps_only_model_sections(tmp_path):
    user = tomllib.loads((_kimi_home(tmp_path) / "config.toml").read_text(encoding="utf-8"))
    config = isolated_config(user, max_steps=7)
    assert "hooks" not in config and "services" not in config  # 钩子、服务不带进临时家目录
    assert config["default_model"] == "kimi-code/k3" and "managed:kimi-code" in config["providers"]
    assert config["telemetry"] is False and config["tools"] == {"enabled": ["mcp__fireside__*"]}
    assert config["loop_control"] == {"max_steps_per_turn": 7} and config["watch"] == {"enabled": False}


def test_kimi_wire_usage_sums_records_and_requests(tmp_path):
    wire = tmp_path / "sessions" / "wd_a" / "session_b" / "agents" / "main" / "wire.jsonl"
    wire.parent.mkdir(parents=True)
    lines = [
        {"type": "llm.request"},
        {
            "type": "usage.record",
            "usage": {"inputOther": 100, "output": 20, "inputCacheRead": 50, "inputCacheCreation": 5},
        },
        {"type": "llm.request"},
        {"type": "usage.record", "usage": {"inputOther": 10, "output": 2}, "usageScope": "turn"},
    ]
    wire.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n", encoding="utf-8")
    usage, requests = wire_usage(tmp_path)
    assert (usage.tokens_in, usage.tokens_out, usage.cost_unknown, requests) == (165, 22, True, 2)
    assert wire_usage(tmp_path / "empty") == (None, 0)


def test_opencode_parse_credentials_keeps_api_keys_only():
    export = [
        {
            "id": "c1",
            "integrationID": "deepseek",
            "label": "API key",
            "active": False,
            "value": {"type": "key", "key": "old"},
        },
        {
            "id": "c2",
            "integrationID": "deepseek",
            "label": "API key",
            "active": True,
            "value": {"type": "key", "key": "sk-ds"},
        },
        {
            "id": "c3",
            "integrationID": "openai",
            "label": "ChatGPT",
            "active": True,
            "value": {"type": "oauth", "methodID": "m", "refresh": "r", "access": "a", "expires": 1},
        },
        {
            "id": "c4",
            "integrationID": "azure",
            "label": "CLI",
            "active": True,
            "value": {"type": "external", "methodID": "m"},
        },
    ]
    assert parse_credentials(json.dumps(export).encode()) == {"deepseek": "sk-ds"}  # OAuth 不带（刷新会轮换令牌）
    with pytest.raises(ValueError):
        parse_credentials(b'{"not": "a list"}')


def test_model_choices_reads_config_options_groups_and_legacy_models():
    flat = {"configOptions": [{"id": "model", "currentValue": "a/b", "options": [{"value": "a/b"}, {"value": "c/d"}]}]}
    assert model_choices(flat) == ("a/b", ["a/b", "c/d"])
    grouped = {
        "configOptions": [
            {"id": "model", "currentValue": "x", "options": [{"group": "g", "options": [{"value": "x"}]}]}
        ]
    }
    assert model_choices(grouped) == ("x", ["x"])
    legacy = {"models": {"currentModelId": "m1", "availableModels": [{"modelId": "m1"}, {"modelId": "m2"}]}}
    assert model_choices(legacy) == ("m1", ["m1", "m2"])
    assert model_choices({}) == (None, [])


def test_observation_keeps_text_after_the_last_tool_call():
    obs = AcpObservation()
    obs.begin_turn("p")
    obs.observe({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "我先想想"}}, None)
    obs.observe({"sessionUpdate": "tool_call", "toolCallId": "1", "title": "mcp__fireside__recall"}, True)
    obs.observe({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "嗯"}}, None)
    obs.observe({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "……"}}, None)
    obs.observe({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": '{"a"'}}, None)
    obs.observe({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": ": 1}"}}, None)
    obs.end_turn({"stopReason": "end_turn", "usage": {"inputTokens": 10, "outputTokens": 3, "cachedReadTokens": 5}})
    assert obs.final_text() == '{"a": 1}' and obs.requests == 2 and obs.tool_calls == 1
    assert [e["type"] for e in obs.transcript] == ["prompt", "text", "tool_call", "thinking", "text", "stop"]
    assert obs.transcript[3]["text"] == "嗯……"  # 连续的片段合成一条
    assert (obs.usage.tokens_in, obs.usage.tokens_out) == (15, 3) and obs.rejected is None
    obs.observe({"sessionUpdate": "tool_call", "toolCallId": "2", "title": "Bash"}, False)
    assert obs.rejected == "Bash"


# ---------------------------------------------------------------- Kimi Code


async def test_kimi_success_isolated_home_usage_and_ledger(tmp_path):
    user = _kimi_home(tmp_path)
    cmd, log = _agent(
        tmp_path,
        {
            "models": {"current": "kimi-code/k3", "options": ["kimi-code/k3"]},
            "turns": [
                [
                    {"thought": "导演该怎么说"},
                    {"text": GOOD},
                    {"wire": {"type": "llm.request"}},
                    {"wire": {"type": "usage.record", "usage": {"inputOther": 120, "output": 30}}},
                ]
            ],
        },
    )
    gw = _Gw()
    loop = KimiCodeLoop(gw, command=cmd, home=user, config=AgentsConfig(keep_thinking=False))
    capture = LoopCapture()
    result = await loop.run(_request(), capture)
    assert result.output.instruction == "先到门边，别急着开口。"
    assert (result.requests, result.usage.tokens_in, result.usage.tokens_out) == (1, 120, 30)
    assert result.usage.model == "kimi-code/k3" and result.usage.cost_unknown
    [rec] = gw.ledger.records
    assert (rec.provider, rec.model, rec.outcome, rec.tokens_in) == ("kimi_code", "kimi-code/k3", "ok", 120)
    assert "thinking" not in result.messages_json and "导演该怎么说" not in result.messages_json

    [session] = _events(log, "session")
    env, files = session["env"], session["files"]
    assert Path(env["KIMI_CODE_HOME"]).parent == Path(session["cwd"]).parent  # 都在同一个临时目录里
    assert env["HOME"] != os.environ.get("HOME") and env["KIMI_DISABLE_TELEMETRY"] == "1"
    assert files["SYSTEM.md"].startswith("你是导演。") and "JSON schema" in files["SYSTEM.md"]
    config = tomllib.loads(files["config.toml"])
    assert "hooks" not in config and "services" not in config and config["tools"]["enabled"] == ["mcp__fireside__*"]
    assert files["credentials"] == str((user / "credentials").resolve())  # 登录凭据指回用户目录，不复制
    assert _received(log, "session/new")[0]["mcpServers"] == []  # 没有工具就不开工具桥
    assert _events(log, "exit")  # 回合结束，代理进程正常退出
    assert not Path(env["KIMI_CODE_HOME"]).exists()  # 临时家目录回合后删除


async def test_kimi_binds_tools_through_bridge_and_approves_only_them(tmp_path):
    calls: list = []
    cmd, log = _agent(
        tmp_path,
        {
            "turns": [
                [
                    {"text": "我回想一下。"},
                    {"tool": "mcp__fireside__recall", "mcp": "recall", "args": {"query": "门"}, "permission": True},
                    {"text": GOOD},
                ]
            ]
        },
    )
    loop = KimiCodeLoop(_Gw(), command=cmd, home=_kimi_home(tmp_path))
    result = await loop.run(_request(tools=(_recall_tool(calls),)), LoopCapture())
    assert result.output.instruction.startswith("先到门边") and calls == ["门"]
    assert result.requests == 2  # 工具结果回去之后模型又回了一次
    [server] = _received(log, "session/new")[0]["mcpServers"]
    assert server["name"] == "fireside" and server["args"][:2] == ["-I", "-S"]
    env = _events(log, "session")[0]["env"]
    assert int(env["KIMI_MCP_TOOL_TIMEOUT_MS"]) >= AgentsConfig().tool_timeout_s * 1000  # 客户端不先于宿主放弃
    [permission] = _events(log, "permission")
    assert permission["outcome"]["outcome"] == {"outcome": "selected", "optionId": "yes"}
    [mcp] = _events(log, "mcp")
    assert [t["name"] for t in mcp["tools"]["tools"]] == ["recall"]
    assert "tool_call" in result.messages_json and "门是红色的" in result.messages_json


async def test_kimi_repairs_once_in_the_same_session(tmp_path):
    cmd, log = _agent(
        tmp_path, {"turns": [[{"text": "好的，导演指令如下：守住门"}], [{"text": f"```json\n{GOOD}\n```"}]]}
    )
    gw = _Gw()
    result = await KimiCodeLoop(gw, command=cmd, home=_kimi_home(tmp_path)).run(_request(), LoopCapture())
    assert result.output.instruction.startswith("先到门边")
    prompts = _received(log, "session/prompt")
    assert len(prompts) == 2 and {p["sessionId"] for p in prompts} == {"ses_fake"}
    assert "JSON schema" in prompts[1]["prompt"][0]["text"]  # 修复提示带着校验错误与 schema
    assert gw.ledger.records[0].outcome == "repaired"


async def test_kimi_invalid_after_repair_raises_output_invalid(tmp_path):
    cmd, _ = _agent(tmp_path, {"turns": [[{"text": "不是 JSON"}], [{"text": "还不是"}]]})
    gw = _Gw()
    with pytest.raises(DomainError) as exc:
        await KimiCodeLoop(gw, command=cmd, home=_kimi_home(tmp_path)).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert gw.ledger.records[0].outcome == "failed"


async def test_kimi_foreign_tool_fails_closed(tmp_path):
    cmd, _ = _agent(tmp_path, {"turns": [[{"foreign": "Bash"}, {"text": GOOD}]]})
    gw = _Gw()
    capture = LoopCapture()
    with pytest.raises(DomainError) as exc:
        await KimiCodeLoop(gw, command=cmd, home=_kimi_home(tmp_path)).run(_request(), capture)
    assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED and exc.value.details["tool"] == "Bash"
    assert gw.ledger.records[0].outcome == "failed" and "Bash" in capture.messages_json


async def test_kimi_cancellation_sends_session_cancel(tmp_path):
    cmd, log = _agent(tmp_path, {"turns": [[{"text": "想"}, {"sleep": 20}, {"text": GOOD}]]})
    flag = {"cancel": False}

    def check():
        if flag["cancel"]:
            raise DomainError(ErrorCode.E_CANCELLED, "取消了")

    gw = _Gw()
    loop = KimiCodeLoop(gw, command=cmd, home=_kimi_home(tmp_path))

    async def cancel_soon():
        await asyncio.sleep(0.8)
        flag["cancel"] = True

    capture = LoopCapture()
    task = asyncio.ensure_future(cancel_soon())
    with pytest.raises(DomainError) as exc:
        await asyncio.wait_for(loop.run(_request(cancel_check=check), capture), 15)
    await task
    assert exc.value.code == ErrorCode.E_CANCELLED
    assert _received(log, "session/cancel") == [{"sessionId": "ses_fake"}]
    assert gw.ledger.records[0].outcome == "cancelled" and capture.messages_json is not None


def _failing_recall(exc: BaseException) -> LoopTool:
    async def recall(deps: TurnDeps, query: str) -> list[str]:
        raise exc

    return LoopTool(
        name="recall",
        description="回想。",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        func=recall,
    )


async def test_kimi_tool_failure_aborts_run(tmp_path):
    """D2：工具抛 ProviderError → 宿主记 fatal，回合进行中就中止：发 ``session/cancel``，原异常原样上抛
    （跨引擎的部分见 ``test_tool_conformance``）。"""
    from fireside_kernel.errors import ProviderError

    boom = ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "文本服务不可用", provider="test")
    cmd, log = _agent(
        tmp_path,
        {
            "turns": [
                [
                    {"tool": "mcp__fireside__recall", "mcp": "recall", "args": {"query": "门"}, "permission": True},
                    {"sleep": 20},  # 让回合停在半路上：fatal 的下一检查点必然落在回合进行中
                    {"text": GOOD},
                ]
            ]
        },
    )
    gw = _Gw()
    deps = _deps()
    with pytest.raises(ProviderError) as exc:
        await KimiCodeLoop(gw, command=cmd, home=_kimi_home(tmp_path)).run(
            _request(tools=(_failing_recall(boom),), deps=deps), LoopCapture()
        )
    assert exc.value is boom and deps.fatal is boom  # 原异常同一对象
    assert deps.tool_calls[0].error.startswith("ProviderError")  # 失败也留调用记录
    assert _received(log, "session/cancel") == [{"sessionId": "ses_fake"}]
    assert gw.ledger.records[0].outcome == "failed"
    [result] = _events(log, "tool_result")
    assert result["result"]["isError"] is True and result["result"]["content"][0]["text"] == "本回合已中止。"


async def test_kimi_model_mapping(tmp_path, monkeypatch):
    import fireside_agents.loops._acp_loop as acp_loop

    monkeypatch.setattr(acp_loop, "CATALOG_WAIT", 0.3)
    cmd, log = _agent(
        tmp_path,
        {
            "models": {"current": "kimi-code/k3", "options": ["kimi-code/k3", "kimi-code/fast"]},
            "turns": [[{"text": GOOD}]],
        },
    )
    gw = _Gw()
    home = _kimi_home(tmp_path)
    result = await KimiCodeLoop(gw, command=cmd, home=home).run(_request(model="kimi:kimi-code/fast"), LoopCapture())
    assert _received(log, "session/set_config_option") == [
        {"sessionId": "ses_fake", "configId": "model", "value": "kimi-code/fast"}
    ]
    assert gw.ledger.records[0].model == "kimi-code/fast" and result.output.instruction
    with pytest.raises(DomainError) as unknown:
        await KimiCodeLoop(_Gw(), command=cmd, home=home).run(_request(model="kimi:nope"), LoopCapture())
    assert unknown.value.code == ErrorCode.E_VALIDATION and "kimi-code/fast" in unknown.value.details["available"]
    with pytest.raises(DomainError) as foreign:
        await KimiCodeLoop(_Gw(), command=cmd, home=home).run(_request(model="openai:gpt-5"), LoopCapture())
    assert foreign.value.code == ErrorCode.E_VALIDATION


async def test_kimi_strips_overrides_that_break_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("KIMI_MODEL_NAME", "sneaky")
    cmd, log = _agent(tmp_path, {"turns": [[{"text": GOOD}]]})
    await KimiCodeLoop(_Gw(), command=cmd, home=_kimi_home(tmp_path)).run(_request(), LoopCapture())
    assert _events(log, "session")[0]["env"]["KIMI_MODEL_NAME"] is None


async def test_missing_cli_is_unavailable(tmp_path):
    with pytest.raises(DomainError) as exc:
        await KimiCodeLoop(_Gw(), command=str(tmp_path / "no-such-kimi"), home=_kimi_home(tmp_path)).run(
            _request(), LoopCapture()
        )
    assert exc.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE


# ---------------------------------------------------------------- OpenCode


def _export(*keys: tuple[str, str], default: str | None = None):
    """假的用户环境 OpenCode：``auth export`` 给这些密钥，``api model.default`` 给默认模型（None → 问不出）。"""
    body = json.dumps(
        [
            {
                "id": f"c{i}",
                "integrationID": pid,
                "label": "API key",
                "active": True,
                "value": {"type": "key", "key": key},
            }
            for i, (pid, key) in enumerate(keys)
        ]
    ).encode()
    calls: list = []

    async def run(argv):
        calls.append(tuple(argv[1:]))
        if tuple(argv[1:]) == ("api", "model.default"):
            if default is None:
                return CliOutput(1, b"", b"no service")
            provider, _, model = default.partition("/")
            return CliOutput(0, json.dumps({"data": {"id": model, "providerID": provider}}).encode(), b"")
        return CliOutput(0, body, b"")

    return run, calls


async def test_opencode_success_isolated_config_keys_cost_and_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CONFIG", "/home/user/opencode.json")  # 用户的覆盖不能漏进临时实例
    monkeypatch.setenv("XDG_CONFIG_HOME", "/home/user/.config")
    cmd, log = _agent(
        tmp_path,
        {
            "mcp": "config",
            "models": {"current": "opencode/free", "options": ["opencode/free", "deepseek/deepseek-v4-pro"]},
            "turns": [
                [
                    {"text": GOOD},
                    {"cost": 0.0123},
                    {"usage": {"inputTokens": 200, "outputTokens": 40, "cachedReadTokens": 10, "totalTokens": 250}},
                ]
            ],
        },
    )
    runner, calls = _export(("deepseek", "sk-ds"))
    gw = _Gw({"anthropic": "sk-ant", "openrouter": "sk-or"})
    loop = OpenCodeLoop(gw, command=cmd, credentials=runner)
    result = await loop.run(_request(model="opencode:deepseek/deepseek-v4-pro"), LoopCapture())
    assert result.output.instruction.startswith("先到门边")
    assert set(calls) == {("auth", "export"), ("api", "model.default")}
    assert (result.usage.tokens_in, result.usage.tokens_out) == (210, 40)
    assert (result.usage.cost_usd_micros, result.usage.cost_unknown) == (12300, False)  # OpenCode 报的费用
    [rec] = gw.ledger.records
    assert (rec.provider, rec.model, rec.outcome) == ("opencode", "deepseek/deepseek-v4-pro", "ok")

    [session] = _events(log, "session")
    env = session["env"]
    assert env["OPENCODE_DB"] == ":memory:" and env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
    assert env["OPENCODE_CONFIG"] is None and env["XDG_CONFIG_HOME"] is None and env["HOME"] != os.environ["HOME"]
    config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    agent = config["agents"]["fireside"]
    assert config["default_agent"] == "fireside" and agent["system"].startswith("你是导演。")
    assert agent["permissions"] == [{"action": "*", "resource": "*", "effect": "deny"}]  # 没有工具 → 全部拒绝
    assert config["agents"]["title"] == {"disabled": True} and "mcp" not in config
    # 密钥只在环境变量里，配置里是引用；OpenCode 有 deepseek，Fireside 补上 anthropic 与 openrouter
    assert set(config["providers"]) == {"anthropic", "deepseek", "openrouter"}
    assert "sk-ds" not in env["OPENCODE_CONFIG_CONTENT"]
    refs = {pid: p["settings"]["apiKey"] for pid, p in config["providers"].items()}
    assert refs["anthropic"] == "{env:FIRESIDE_OPENCODE_KEY_0}" and env["FIRESIDE_OPENCODE_KEY_0"] == "sk-ant"
    assert refs["deepseek"] == "{env:FIRESIDE_OPENCODE_KEY_1}" and env["FIRESIDE_OPENCODE_KEY_1"] == "sk-ds"
    assert _received(log, "session/set_config_option")[0]["value"] == "deepseek/deepseek-v4-pro"


async def test_opencode_waits_for_tools_and_binds_them_via_config(tmp_path):
    calls: list = []
    cmd, log = _agent(
        tmp_path,
        {
            "mcp": "config",
            "turns": [[{"tool": "fireside_recall", "mcp": "recall", "args": {"query": "钥匙"}}, {"text": GOOD}]],
        },
    )
    runner, _ = _export()
    result = await OpenCodeLoop(_Gw(), command=cmd, credentials=runner).run(
        _request(tools=(_recall_tool(calls),)), LoopCapture()
    )
    assert calls == ["钥匙"] and result.output.instruction
    config = json.loads(_events(log, "session")[0]["env"]["OPENCODE_CONFIG_CONTENT"])
    server = config["mcp"]["servers"]["fireside"]
    assert server["type"] == "local" and server["codemode"] is False and server["command"][1:3] == ["-I", "-S"]
    assert server["timeout"]["execution"] >= AgentsConfig().tool_timeout_s * 1000  # 客户端不先于宿主放弃
    assert {"action": "fireside_*", "resource": "*", "effect": "allow"} in config["agents"]["fireside"]["permissions"]
    # 工具桥被列出（OpenCode 登记好工具）之后才发提示词
    order = [e["event"] if e["event"] != "recv" else e["method"] for e in _log(log)]
    assert order.index("mcp") < order.index("session/prompt")


async def test_opencode_runs_keyless_when_export_fails(tmp_path):
    cmd, log = _agent(tmp_path, {"mcp": "config", "turns": [[{"text": GOOD}]]})

    async def broken(argv):
        return CliOutput(1, b"", b"service unavailable")

    result = await OpenCodeLoop(_Gw(), command=cmd, credentials=broken).run(_request(), LoopCapture())
    assert result.output.instruction
    config = json.loads(_events(log, "session")[0]["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["providers"] == {}


async def test_opencode_uses_user_default_after_catalog_refresh(tmp_path):
    """没指定：用用户环境里 OpenCode 的默认；临时实例随包的目录里还没有它 → 等目录刷新完再切过去。"""
    cmd, log = _agent(
        tmp_path,
        {
            "mcp": "config",
            "models": {"current": "opencode/stale-free", "options": ["opencode/stale-free"]},
            "refresh": {"after": 0.3, "current": "opencode/stale-free", "options": ["opencode/fresh", "deepseek/x"]},
            "turns": [[{"text": GOOD}]],
        },
    )
    runner, _ = _export(("deepseek", "sk"), default="opencode/fresh")
    gw = _Gw()
    await OpenCodeLoop(gw, command=cmd, credentials=runner).run(_request(), LoopCapture())
    assert _received(log, "session/set_config_option")[0]["value"] == "opencode/fresh"
    assert gw.ledger.records[0].model == "opencode/fresh"


async def test_opencode_default_not_offered_falls_back_but_explicit_is_refused(tmp_path, monkeypatch):
    import fireside_agents.loops._acp_loop as acp_loop

    monkeypatch.setattr(acp_loop, "CATALOG_WAIT", 0.3)
    scenario = {"mcp": "config", "models": {"current": "a/b", "options": ["a/b"]}, "turns": [[{"text": GOOD}]]}
    cmd, log = _agent(tmp_path, scenario)
    runner, _ = _export(default="gone/model")
    gw = _Gw()
    await OpenCodeLoop(gw, command=cmd, credentials=runner).run(_request(), LoopCapture())
    assert _received(log, "session/set_config_option") == [] and gw.ledger.records[0].model == "a/b"
    with pytest.raises(DomainError) as exc:
        await OpenCodeLoop(_Gw(), command=cmd, credentials=runner).run(
            _request(model="opencode:gone/model"), LoopCapture()
        )
    assert exc.value.code == ErrorCode.E_VALIDATION and exc.value.details["available"] == ["a/b"]


async def test_agent_rpc_error_becomes_provider_error(tmp_path, monkeypatch):
    from fireside_agents.loops._acp import AcpConnection

    cmd, _ = _agent(tmp_path, {"turns": [[{"text": GOOD}]]})
    runner, _ = _export(("deepseek", "sk"))
    original = AcpConnection.request

    async def failing(self, method, params, *, timeout=None):  # 假代理不认的方法 → 它回 JSON-RPC 错误
        return await original(
            self, "session/unknown" if method == "session/prompt" else method, params, timeout=timeout
        )

    monkeypatch.setattr(AcpConnection, "request", failing)
    with pytest.raises(DomainError) as exc:
        await OpenCodeLoop(_Gw(), command=cmd, credentials=runner).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED and "OpenCode 没能完成这次请求" in exc.value.message


# ---------------------------------------------------------------- 探测


def _cli(outputs: dict):
    calls: list = []

    async def run(argv):
        calls.append(tuple(argv[1:]))
        out = outputs.get(tuple(argv[1:]))
        return None if out is None else CliOutput(*out)

    return run, calls


async def test_kimi_probe_checks_version_and_login(tmp_path, monkeypatch):
    from fireside_agents.loops import kimi_code

    home = _kimi_home(tmp_path)
    monkeypatch.setenv("KIMI_CODE_HOME", str(home))
    monkeypatch.setattr(kimi_code, "find_cli", lambda name, fallbacks=(): "/usr/bin/kimi")
    ok, calls = _cli({("--version",): (0, b"2.1.1\n", b"")})
    status = await kimi_code.probe_auth(_Gw(), cli=ok)
    assert (status.installed, status.ready, status.auth) == (True, True, "login") and "K3" in status.detail
    assert calls == [("--version",)]

    old, _ = _cli({("--version",): (0, b"0.43.1\n", b"")})
    assert (await kimi_code.probe_auth(_Gw(), cli=old)).ready is False

    (home / "credentials" / "kimi-code.json").unlink()
    logged_out = await kimi_code.probe_auth(_Gw(), cli=ok)
    assert logged_out.ready is False and "kimi login" in logged_out.detail

    monkeypatch.setattr(kimi_code, "find_cli", lambda name, fallbacks=(): None)
    assert (await kimi_code.probe_auth(_Gw(), cli=ok)).installed is False


async def test_opencode_probe_checks_version_and_counts_keys(monkeypatch):
    from fireside_agents.loops import opencode

    monkeypatch.setattr(opencode, "find_cli", lambda name, fallbacks=(): "/usr/bin/opencode")
    export = json.dumps(
        [{"id": "c", "integrationID": "deepseek", "active": True, "value": {"type": "key", "key": "k"}}]
    )
    version = (0, b"opencode v2.0.26\n", b"")

    def default(model: str) -> tuple:
        provider, _, name = model.partition("/")
        return (0, json.dumps({"data": {"id": name, "providerID": provider}}).encode(), b"")

    keyed = {("--version",): version, ("auth", "export"): (0, export.encode(), b"")}
    ok, calls = _cli({**keyed, ("api", "model.default"): default("deepseek/v4")})
    status = await opencode.probe_auth(_Gw(), cli=ok)
    assert (status.ready, status.auth) == (True, "login") and "1 把" in status.detail and "deepseek/v4" in status.detail
    assert set(calls) == {("--version",), ("auth", "export"), ("api", "model.default")}

    # OpenCode 的默认要用的登录不会带进来：提醒在 Agent 设置里指定一个有密钥的提供方
    account, _ = _cli({**keyed, ("api", "model.default"): default("opencode/free")})
    hint = await opencode.probe_auth(_Gw(), cli=account)
    assert hint.ready is True and "opencode:deepseek/" in hint.detail

    keyless, _ = _cli({("--version",): version, ("auth", "export"): (0, b"[]", b"")})
    none = await opencode.probe_auth(_Gw(), cli=keyless)
    assert none.ready is False and "opencode auth login" in none.detail  # 一把密钥都没有：不能跑
    fireside_only = await opencode.probe_auth(_Gw({"openai": "sk"}), cli=keyless)
    assert (fireside_only.ready, fireside_only.auth) == (True, "api_key")

    v1, _ = _cli({("--version",): (0, b"1.19.0\n", b"")})
    assert (await opencode.probe_auth(_Gw(), cli=v1)).ready is False
