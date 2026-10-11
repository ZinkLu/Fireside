"""档案校验与工具视角（20-agents.md §2 / §3.1，AC-AGT-06）。"""

import json

import pytest
from fireside_agents import TOOL_PERSPECTIVE, AgentProfile, MonologuePolicy, default_profile, validate_profile
from fireside_agents.config import AgentsConfig
from fireside_agents.model import ContextSection, TraceContext
from fireside_agents.tools import REGISTRY
from fireside_kernel.errors import DomainError
from pydantic_ai.messages import ModelResponse, TextPart, ThinkingPart


def test_seat_and_author_tools_are_disjoint():
    seat = {t for t, p in TOOL_PERSPECTIVE.items() if p == "seat"}
    author = {t for t, p in TOOL_PERSPECTIVE.items() if p == "author"}
    assert seat and author and not seat & author
    assert set(REGISTRY) == set(TOOL_PERSPECTIVE)


def test_actor_cannot_use_author_tools():
    p = AgentProfile(id="agp_1", channel_id="chn_1", role="actor", seat_id="seat_1", tools=("search_facts",))
    with pytest.raises(DomainError) as ei:
        validate_profile(p)
    assert ei.value.details["perspective"] == "seat"


def test_role_seat_binding():
    with pytest.raises(DomainError):
        validate_profile(AgentProfile(id="x", channel_id="c", role="actor"))
    with pytest.raises(DomainError):
        validate_profile(AgentProfile(id="x", channel_id="c", role="director", seat_id="seat_1"))


def test_effective_tools_follow_monologue_mode():
    on_demand = default_profile("c", "actor", "seat_1")
    assert on_demand.effective_tools[0] == "inner_monologue"
    every = AgentProfile(
        id="x", channel_id="c", role="actor", seat_id="s", monologue=MonologuePolicy(mode="every_turn")
    )
    off = AgentProfile(id="x", channel_id="c", role="actor", seat_id="s", monologue=MonologuePolicy(mode="off"))
    assert "inner_monologue" not in every.effective_tools and "inner_monologue" not in off.effective_tools
    assert default_profile("c", "narrator").effective_tools == ()


def test_limits_validated():
    with pytest.raises(DomainError):
        validate_profile(AgentProfile(id="x", channel_id="c", role="director", max_tool_calls=99))
    with pytest.raises(DomainError):
        validate_profile(
            AgentProfile(id="x", channel_id="c", role="actor", seat_id="s", monologue=MonologuePolicy(max_chars=5))
        )


# ---------------------------------------------------------------- 上下文构建记录与思考片段（AC-AGT-05 / AC-AGT-09）
def test_trace_context_json_roundtrip():
    ctx = TraceContext(
        sections=(
            ContextSection(title="档案", text="名字：阿照", tokens=7),
            ContextSection(title="记忆 · 第一幕·公开", text="码头起了雾。", note="独白重写"),
        ),
        retrieval="lexical",
        cache_hits=3,
        cache_misses=1,
        llm_calls=1,
        truncated=("far_compacted",),
        notes=("历史回想：候选 12 · 匹配 4 · 展示 3 · 略过 9",),
    )
    back = TraceContext.from_json(ctx.to_json())
    assert back == ctx
    raw = json.loads(ctx.to_json())
    assert [s["title"] for s in raw["sections"]] == ["档案", "记忆 · 第一幕·公开"]


def test_trace_context_from_json_tolerates_missing_fields():
    back = TraceContext.from_json("{}")
    assert back.sections == () and back.retrieval == "" and back.truncated == ()


def test_keep_thinking_defaults_on_and_strips_when_off():
    assert AgentsConfig().keep_thinking
    from fireside_agents.loops.pydantic_ai import _strip_thinking

    msg = ModelResponse(parts=[ThinkingPart(content="先想一想"), TextPart(content="开口")])
    assert _strip_thinking([msg]) != [msg]
    assert [p for p in _strip_thinking([msg])[0].parts if isinstance(p, ThinkingPart)] == []
    assert isinstance(_strip_thinking([msg])[0].parts[0], TextPart)
