"""Antigravity harness 的契约测试：假 Agent（SDK 的真实 Step / UsageMetadata 类型），不起运行时、不联网。

覆盖：隔离后的配置、finish 结构化输出与文本回退、一次修复、两次不合规、工具兜底、取消、SDK 异常翻译、
没有密钥、模型名映射、按目录估价、工具参数过滤、转录剔除思考、登录探测。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("google.antigravity", reason="需要 fireside-agents[antigravity]")

from fireside_agents import AgentsConfig, LoopCapture, LoopRequest
from fireside_agents.loops.antigravity import (
    FINISH_INSTRUCTION,
    FINISH_TOOL,
    AntigravityLoop,
    _sdk_tool,
    probe_auth,
)
from fireside_agents.model import HarnessSettings, default_profile
from fireside_agents.outputs import InstructionOut
from fireside_agents.tools import TurnDeps, build_loop_tools
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.money import cost_from_tokens
from fireside_llm import CallContext
from fireside_llm.models.catalog import ModelCatalog
from google.antigravity.types import (
    AntigravityConnectionError,
    AntigravityValidationError,
    Step,
    StepSource,
    StepStatus,
    StepType,
    StopReason,
    ToolCall,
    UsageMetadata,
)

INSTRUCTION = {"instruction": "先到门边，别急着开口。"}


# ---------------------------------------------------------------- 假网关与假 Agent
class _Ledger:
    def __init__(self) -> None:
        self.records: list = []

    async def safe_record(self, rec) -> None:
        self.records.append(rec)


def _catalog() -> ModelCatalog:
    catalog = ModelCatalog(adapter_for=lambda p: object(), has_key=lambda p: False)
    catalog.allow_external("google", context_window=1_048_576, source="google")
    return catalog


class _Gw:
    def __init__(self, key: str | None = "gm-key") -> None:
        self.secrets = SimpleNamespace(get=lambda name: key if name == "gemini" else None)
        self.ledger = _Ledger()
        self.clock = FrozenClock()
        self.catalog = _catalog()


def _usage(prompt: int, out: int, *, cached: int = 0, thoughts: int = 0) -> UsageMetadata:
    return UsageMetadata(
        prompt_token_count=prompt,
        cached_content_token_count=cached,
        candidates_token_count=out,
        thoughts_token_count=thoughts,
        total_token_count=prompt + out + thoughts,
    )


def _user(text: str) -> Step:
    return Step(type=StepType.TEXT_RESPONSE, source=StepSource.USER, status=StepStatus.DONE, content=text)


def _text(text: str) -> Step:
    return Step(
        type=StepType.TEXT_RESPONSE,
        source=StepSource.MODEL,
        status=StepStatus.DONE,
        content=text,
        is_complete_response=True,
    )


def _finish(structured) -> Step:
    return Step(
        type=StepType.FINISH,
        source=StepSource.MODEL,
        status=StepStatus.DONE,
        content="Finished",
        tool_calls=[ToolCall(name=FINISH_TOOL, args=structured)],
        structured_output=structured,
    )


def _tool_call(name: str) -> Step:
    return Step(
        type=StepType.TOOL_CALL,
        source=StepSource.MODEL,
        status=StepStatus.ACTIVE,
        tool_calls=[ToolCall(name=name, args={"query": "钥匙"}, id="call-1")],
    )


def _thinking(text: str) -> Step:
    return Step(type=StepType.THINKING, source=StepSource.MODEL, status=StepStatus.DONE, thinking=text)


class _Conversation:
    """每次 send 弹一个回合；回合是 (步骤, 步骤之后的会话累计用量) 或要抛的异常。"""

    def __init__(self, turns: list[list]) -> None:
        self.turns = turns
        self.sent: list[str] = []
        self.cancelled = False
        self.total_usage = UsageMetadata()
        self._last_turn_stop_reason = StopReason.UNSPECIFIED
        self._current: list = []

    async def send(self, prompt: str) -> None:
        self.sent.append(prompt)
        self._current = self.turns.pop(0)

    async def receive_steps(self):
        for item in self._current:
            if isinstance(item, BaseException):
                raise item
            step, usage = item if isinstance(item, tuple) else (item, None)
            if usage is not None:
                self.total_usage = usage
            yield step

    async def cancel(self) -> None:
        self.cancelled = True


class _Agent:
    def __init__(self, conversation: _Conversation, *, enter_error: BaseException | None = None) -> None:
        self.conversation = conversation
        self.enter_error = enter_error

    async def __aenter__(self):
        if self.enter_error is not None:
            raise self.enter_error
        return self

    async def __aexit__(self, *exc):
        return False


def _loop(gw: _Gw, conversation: _Conversation, *, seen: dict | None = None, **agent_kw) -> AntigravityLoop:
    def factory(config):
        if seen is not None:
            seen["config"] = config
            seen["dirs_existed"] = Path(config.app_data_dir).is_dir()
        return _Agent(conversation, **agent_kw)

    return AntigravityLoop(gw, config=AgentsConfig(), agent_factory=factory)


class _Lens:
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


def _request(*, model: str | None = None, tools: tuple = (), deps: TurnDeps | None = None, cancel_check=None):
    ctx = CallContext(channel_id="chn_1", model_override=model, cancel_check=cancel_check)
    deps = deps or TurnDeps(profile=default_profile("chn_1", "director"), ctx=ctx, config=AgentsConfig())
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


def _actor_deps() -> TurnDeps:
    return TurnDeps(
        profile=default_profile("chn_1", "actor", "seat_1"),
        ctx=CallContext(channel_id="chn_1", seat_id="seat_1"),
        config=AgentsConfig(),
        seat_lens=_Lens(),
    )


# ---------------------------------------------------------------- 配置与成功路径
async def test_isolated_config_and_finish_output():
    gw = _Gw()
    seen: dict = {}
    conversation = _Conversation(
        [[_user("本幕方向"), (_tool_call("recall"), _usage(1000, 30)), (_finish(INSTRUCTION), _usage(2100, 70))]]
    )
    capture = LoopCapture()
    request = _request(model="google:gemini-3.8-flash", tools=build_loop_tools(("recall",)), deps=_actor_deps())
    result = await _loop(gw, conversation, seen=seen).run(request, capture)

    assert result.output.instruction == INSTRUCTION["instruction"]
    config = seen["config"]
    assert config.model == "gemini-3.8-flash" and config.api_key == "gm-key" and config.vertex is False
    assert config.system_instructions.text == "你是导演。" + FINISH_INSTRUCTION  # 整体替换内置系统指令
    assert [t.value for t in config.capabilities.enabled_tools] == ["finish"]
    assert config.capabilities.enable_subagents is False
    assert [t.__name__ for t in config.tools] == ["recall"]
    # 先全部拒绝，再只放行本回合工具与 finish
    assert [(p.tool, p.decision.value) for p in config.policies] == [
        ("*", "DENY"),
        ("recall", "APPROVE"),
        ("finish", "APPROVE"),
    ]
    assert json.loads(config.response_schema) == InstructionOut.model_json_schema()
    assert not (config.skills_paths or config.inline_skills or config.mcp_servers or config.hooks)
    # 运行时的数据、存档、工作目录与 HOME 都在同一个回合目录里，回合结束即删
    scratch = Path(config.app_data_dir).parent
    assert seen["dirs_existed"]
    assert {Path(config.save_dir).parent, Path(config.workspaces[0]).parent, Path(config.env["HOME"]).parent} == {
        scratch
    }
    assert not scratch.exists()

    # 计量：会话累计值，两次模型调用；按目录价格估算（gemini-3.8-flash 在 models.dev 快照里）
    assert (capture.requests, capture.usage.tokens_in, capture.usage.tokens_out) == (2, 2100, 70)
    spec = gw.catalog.get("google:gemini-3.8-flash")
    assert spec is not None and spec.price_known
    expected = cost_from_tokens(2100, spec.price_in) + cost_from_tokens(70, spec.price_out)
    assert (capture.usage.cost_usd_micros, capture.usage.cost_unknown) == (expected, False)
    [rec] = gw.ledger.records
    assert (rec.provider, rec.model, rec.outcome, rec.cost_usd_micros) == (
        "antigravity",
        "gemini-3.8-flash",
        "ok",
        expected,
    )


async def test_usage_counts_cached_and_thinking_tokens_like_gemini():
    gw = _Gw()
    usage = _usage(1000, 50, cached=600, thoughts=20)
    conversation = _Conversation([[(_finish(INSTRUCTION), usage)]])
    capture = LoopCapture()
    await _loop(gw, conversation).run(_request(), capture)

    assert (capture.usage.tokens_in, capture.usage.tokens_out) == (1000, 70)  # 输出 = candidates + thoughts
    spec = gw.catalog.get("google:gemini-3.8-flash")
    assert spec is not None and spec.info is not None
    expected = (
        cost_from_tokens(400, spec.price_in)
        + cost_from_tokens(600, spec.info.price_cache_read)
        + cost_from_tokens(70, spec.price_out)
    )
    assert capture.usage.cost_usd_micros == expected
    assert gw.ledger.records[0].model == "gemini-3.8-flash"  # 没指定 → SDK 的缺省模型


async def test_text_fallback_when_finish_is_skipped():
    gw = _Gw()
    conversation = _Conversation([[(_text(json.dumps(INSTRUCTION, ensure_ascii=False)), _usage(10, 5))]])
    result = await _loop(gw, conversation).run(_request(), LoopCapture())
    assert result.output.instruction == INSTRUCTION["instruction"]
    assert gw.ledger.records[0].outcome == "ok" and len(conversation.sent) == 1


async def test_repairs_once_in_the_same_conversation():
    gw = _Gw()
    conversation = _Conversation([[(_text("在门边。"), _usage(10, 5))], [(_finish(INSTRUCTION), _usage(25, 9))]])
    capture = LoopCapture()
    result = await _loop(gw, conversation).run(_request(), capture)
    assert result.output.instruction == INSTRUCTION["instruction"]
    assert "finish" in conversation.sent[1]
    assert (capture.requests, capture.usage.tokens_in) == (2, 25)
    assert gw.ledger.records[0].outcome == "repaired"


async def test_invalid_twice_raises_output_invalid():
    gw = _Gw()
    conversation = _Conversation([[(_text("不是 JSON"), _usage(10, 5))], [(_finish({"x": 1}), _usage(20, 9))]])
    with pytest.raises(DomainError) as exc:
        await _loop(gw, conversation).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert gw.ledger.records[0].outcome == "failed"


# ---------------------------------------------------------------- 兜底、取消与错误
async def test_tool_call_outside_the_turn_fails_closed():
    gw = _Gw()
    conversation = _Conversation([[(_tool_call("run_command"), _usage(10, 5)), _finish(INSTRUCTION)]])
    with pytest.raises(DomainError) as exc:
        await _loop(gw, conversation).run(
            _request(tools=build_loop_tools(("recall",)), deps=_actor_deps()), LoopCapture()
        )
    assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert conversation.cancelled
    assert gw.ledger.records[0].outcome == "failed"


async def test_cancellation_cancels_the_conversation():
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        if calls["n"] >= 4:  # 启动与发消息前各一次；处理完第一个步骤，在第二个之前取消
            raise DomainError(ErrorCode.E_CANCELLED, "用户取消")

    gw = _Gw()
    conversation = _Conversation([[(_user("x"), _usage(40, 5)), _finish(INSTRUCTION)]])
    capture = LoopCapture()
    with pytest.raises(DomainError):
        await _loop(gw, conversation).run(_request(cancel_check=cancel), capture)
    assert conversation.cancelled
    assert capture.usage is not None and capture.usage.tokens_in == 40  # 失败路径留下部分用量
    assert gw.ledger.records[0].outcome == "cancelled"


async def test_runtime_errors_are_translated():
    gw = _Gw()
    conversation = _Conversation([[AntigravityConnectionError("Error 401, Message: API key not valid.")]])
    with pytest.raises(DomainError) as exc:
        await _loop(gw, conversation).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_REJECTED and "API key not valid" in exc.value.message

    gw = _Gw()
    with pytest.raises(DomainError) as exc:
        await _loop(gw, _Conversation([]), enter_error=AntigravityValidationError("bad config")).run(
            _request(), LoopCapture()
        )
    assert exc.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE
    assert gw.ledger.records[0].outcome == "failed"


async def test_missing_key_is_reported_before_starting():
    gw = _Gw(key=None)
    with pytest.raises(DomainError) as exc:
        await _loop(gw, _Conversation([])).run(_request(), LoopCapture())
    assert exc.value.code == ErrorCode.E_PROVIDER_UNAVAILABLE and "GEMINI_API_KEY" in exc.value.message
    assert gw.ledger.records[0].outcome == "failed"


async def test_model_mapping_and_unknown_price():
    gw = _Gw()
    with pytest.raises(DomainError):
        await _loop(gw, _Conversation([])).run(_request(model="openai:gpt-5.4"), LoopCapture())

    gw = _Gw()
    capture = LoopCapture()
    conversation = _Conversation([[(_finish(INSTRUCTION), _usage(10, 2))]])
    await _loop(gw, conversation).run(_request(model="gemini-9-unknown"), capture)
    assert capture.usage.cost_unknown and gw.ledger.records[0].model == "gemini-9-unknown"


# ---------------------------------------------------------------- 工具、转录与探测
async def test_tool_wrapper_runs_the_neutral_tool_with_declared_args_only():
    deps = _actor_deps()
    (tool,) = build_loop_tools(("recall",))
    wrapped = _sdk_tool(tool, deps)
    assert wrapped.__name__ == "recall" and wrapped.__doc__ == tool.description
    assert wrapped.input_schema == dict(tool.parameters)
    text = await wrapped(query="钥匙", toolAction="Recalling", toolSummary="Recall")
    assert "只有本席位可见" in text
    assert [c.name for c in deps.tool_calls] == ["recall"]


async def test_transcript_drops_thinking_when_disabled():
    gw = _Gw()
    conversation = _Conversation([[_thinking("先想想"), (_finish(INSTRUCTION), _usage(10, 2))]])
    capture = LoopCapture()
    loop = _loop(gw, conversation)
    loop.config = AgentsConfig(keep_thinking=False)
    await loop.run(_request(), capture)
    kinds = [m["type"] for m in json.loads(capture.messages_json or "[]")]
    assert "THINKING" not in kinds and "FINISH" in kinds


async def test_probe_needs_a_gemini_key():
    ready = await probe_auth(_Gw())
    assert (ready.ready, ready.auth) == (True, "api_key")
    missing = await probe_auth(_Gw(key=None))
    assert missing.ready is False and "GEMINI_API_KEY" in missing.detail


def test_registry_lists_antigravity():
    from fireside_agents.loops import KNOWN_LOOPS, loop_available

    info = KNOWN_LOOPS["antigravity"]
    assert (info.model_namespace, info.model_source, info.extra) == ("google", "google", "fireside-agents[antigravity]")
    assert loop_available("antigravity")
