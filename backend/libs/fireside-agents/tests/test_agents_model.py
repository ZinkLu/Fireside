"""档案校验与工具视角（20-agents.md §2 / §3.1，AC-AGT-06）。"""

import pytest
from fireside_agents import TOOL_PERSPECTIVE, AgentProfile, MonologuePolicy, default_profile, validate_profile
from fireside_agents.tools import REGISTRY
from fireside_kernel.errors import DomainError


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
