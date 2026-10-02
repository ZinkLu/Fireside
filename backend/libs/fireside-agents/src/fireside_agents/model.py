"""Agent 实例的领域模型（20-agents.md §2）：档案、独白策略、调用记录、工具目录。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final, Literal, get_args

from fireside_kernel.errors import ValidationError

logger = logging.getLogger(__name__)

AgentRole = Literal["actor", "director", "narrator", "summarizer", "direction_assistant", "driver"]
ROLES: Final[tuple[str, ...]] = get_args(AgentRole)
MonologueMode = Literal["off", "on_demand", "every_turn"]
Perspective = Literal["seat", "author"]
TraceOutcome = Literal["ok", "failed", "cancelled"]

#: 工具名 → 视角。角色视角（seat）的工具只经 ``SeatLens`` 读；作者视角（author）的工具读全知数据。
#: 两个集合不相交，且 actor 只能用 seat 视角的工具——INV-1 在工具层的构造保证（AC-AGT-06）。
TOOL_PERSPECTIVE: Final[Mapping[str, Perspective]] = {
    "inner_monologue": "seat",
    "recall": "seat",
    "what_i_know_about": "seat",
    "look_around": "seat",
    "seat_profile": "author",
    "search_facts": "author",
}

#: 每个角色的缺省工具（档案 ``tools`` 为空时用这个）。
DEFAULT_TOOLS: Final[Mapping[str, tuple[str, ...]]] = {
    "actor": ("inner_monologue", "recall", "what_i_know_about", "look_around"),
    "director": ("seat_profile", "search_facts"),
    "narrator": (),
    "summarizer": ("search_facts",),
    "direction_assistant": ("search_facts",),
    "driver": ("search_facts",),
}

#: 每个角色允许的视角。
ROLE_PERSPECTIVE: Final[Mapping[str, Perspective]] = {
    "actor": "seat",
    "director": "author",
    "narrator": "author",
    "summarizer": "author",
    "direction_assistant": "author",
    "driver": "author",
}


@dataclass(frozen=True, kw_only=True)
class MonologuePolicy:
    """内心独白策略（20-agents.md §4.2）。只对 actor 有意义。"""

    mode: MonologueMode = "on_demand"
    max_chars: int = 240

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "max_chars": self.max_chars}

    @staticmethod
    def from_dict(d: Mapping[str, Any] | None) -> MonologuePolicy:
        if not d:
            return MonologuePolicy()
        return MonologuePolicy(mode=d.get("mode", "on_demand"), max_chars=int(d.get("max_chars", 240)))


@dataclass(frozen=True, kw_only=True)
class AgentProfile:
    """一个 Agent 实例的持久化档案。剧本级配置，不随分支变化（经历在事件日志里）。"""

    id: str
    channel_id: str
    role: AgentRole
    seat_id: str | None = None
    worldview: str = ""
    style: str = ""
    instructions: str = ""
    tools: tuple[str, ...] = ()
    monologue: MonologuePolicy = field(default_factory=MonologuePolicy)
    max_tool_calls: int = 4
    version: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None
    persisted: bool = True

    @property
    def effective_tools(self) -> tuple[str, ...]:
        """档案里的工具（空 = 角色缺省），再按独白策略增减。"""
        tools = self.tools or DEFAULT_TOOLS.get(self.role, ())
        if self.role == "actor":
            if self.monologue.mode == "on_demand" and "inner_monologue" not in tools:
                tools = ("inner_monologue", *tools)
            if self.monologue.mode != "on_demand":
                tools = tuple(t for t in tools if t != "inner_monologue")
        return tools

    @property
    def key(self) -> tuple[str, str, str | None]:
        return (self.channel_id, self.role, self.seat_id)


def default_profile(channel_id: str, role: AgentRole, seat_id: str | None = None) -> AgentProfile:
    """没有持久化档案时的有效档案（``persisted=False``，id 为确定性占位）。"""
    pid = f"default:{role}:{seat_id}" if seat_id else f"default:{role}"
    return AgentProfile(id=pid, channel_id=channel_id, role=role, seat_id=seat_id, persisted=False)


def validate_profile(p: AgentProfile) -> AgentProfile:
    """档案校验（AC-AGT-06）：角色合法、席位与角色匹配、工具名已知且视角与角色一致、数值在范围内。"""
    if p.role not in ROLES:
        raise ValidationError("未知的 Agent 角色", {"role": p.role, "allowed": list(ROLES)})
    if (p.role == "actor") != (p.seat_id is not None):
        raise ValidationError("只有角色席位（actor）的档案绑定席位", {"role": p.role, "seat_id": p.seat_id})
    unknown = [t for t in p.tools if t not in TOOL_PERSPECTIVE]
    if unknown:
        raise ValidationError("未知的工具", {"tools": unknown, "allowed": sorted(TOOL_PERSPECTIVE)})
    want = ROLE_PERSPECTIVE[p.role]
    wrong = [t for t in p.tools if TOOL_PERSPECTIVE[t] != want]
    if wrong:
        raise ValidationError(
            "这个角色不能用这些工具（角色视角与作者视角的工具不能混用）",
            {"role": p.role, "tools": wrong, "perspective": want},
        )
    if p.monologue.mode not in get_args(MonologueMode):
        raise ValidationError("未知的独白模式", {"mode": p.monologue.mode})
    if not 40 <= p.monologue.max_chars <= 2000:
        raise ValidationError("独白长度上限应在 40–2000 字之间", {"max_chars": p.monologue.max_chars})
    if not 0 <= p.max_tool_calls <= 16:
        raise ValidationError("每回合工具调用上限应在 0–16 之间", {"max_tool_calls": p.max_tool_calls})
    for name, value, limit in (
        ("worldview", p.worldview, 2000),
        ("style", p.style, 1000),
        ("instructions", p.instructions, 4000),
    ):
        if len(value) > limit:
            raise ValidationError(f"{name} 太长了", {"field": name, "max": limit, "length": len(value)})
    return replace(p, tools=tuple(dict.fromkeys(p.tools)))


@dataclass(frozen=True, kw_only=True)
class ToolCallRecord:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    result_preview: str = ""
    ms: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "args": self.args,
            "result_preview": self.result_preview,
            "ms": self.ms,
            "error": self.error,
        }

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> ToolCallRecord:
        return ToolCallRecord(
            name=d["name"],
            args=dict(d.get("args") or {}),
            result_preview=d.get("result_preview", ""),
            ms=int(d.get("ms", 0)),
            error=d.get("error"),
        )


@dataclass(frozen=True, kw_only=True)
class AgentTrace:
    """一次实例调用的记录（缓存与支撑类：可清空，不进 hydration、不进导出）。"""

    id: str
    role: AgentRole
    purpose: str
    outcome: TraceOutcome
    started_at: datetime
    ended_at: datetime
    profile_id: str | None = None
    profile_version: int | None = None
    channel_id: str | None = None
    seat_id: str | None = None
    run_id: str | None = None
    act_id: str | None = None
    dry_run: bool = False
    tool_calls: tuple[ToolCallRecord, ...] = ()
    inner_monologues: tuple[str, ...] = ()
    output: dict[str, Any] | None = None
    messages_json: str | None = None
    requests: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    error: str | None = None


__all__ = [
    "DEFAULT_TOOLS",
    "ROLES",
    "ROLE_PERSPECTIVE",
    "TOOL_PERSPECTIVE",
    "AgentProfile",
    "AgentRole",
    "AgentTrace",
    "MonologueMode",
    "MonologuePolicy",
    "ToolCallRecord",
    "TraceOutcome",
    "default_profile",
    "validate_profile",
]
