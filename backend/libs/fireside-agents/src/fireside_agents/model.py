"""Agent 实例的领域模型（20-agents.md §2）：角色模板、档案、独白策略、调用记录、工具目录。

配置分两层（D-057）：

- **角色模板**（``AgentTemplate``，全局、每个角色一份，设置页编辑）：模型、系统提示词、缺省工具、harness 能力；
- **档案**（``AgentProfile``，每部剧本每个角色 / 席位一份）：世界观、口吻、额外要求、工具、独白策略，
  以及可选的模型覆盖。

``EffectiveAgent`` 把两层合成一次调用实际用的配置；最终系统提示词 = 角色基础指令（代码）→ 模板的系统提示词
→ 档案的世界观 / 口吻 / 额外要求。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final, Literal, get_args

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ChannelId, RunId, SeatId
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

#: 剧本里的角色：每部剧本一份档案（actor 每个角色席位一份）。
StoryRole = Literal["actor", "director", "narrator", "summarizer", "direction_assistant", "driver"]
#: 全局角色模板里的角色 = 剧本角色 + 创作助手。创作助手属于世界观构建（fireside-authoring），
#: 只有全局模板，没有剧本档案；创作工具由 fireside-authoring 定义。
AgentRole = Literal[StoryRole, "authoring_assistant"]
ROLES: Final[tuple[str, ...]] = get_args(AgentRole)
STORY_ROLES: Final[tuple[str, ...]] = get_args(StoryRole)
#: 不使用演出工具目录与关键幕模型的角色；创作助手有独立工具目录。
TOOLLESS_ROLES: Final[frozenset[str]] = frozenset(ROLES) - frozenset(STORY_ROLES)
MonologueMode = Literal["off", "on_demand", "every_turn"]
Perspective = Literal["seat", "author"]
TraceOutcome = Literal["ok", "failed", "cancelled"]

#: 已登记的 agent loop harness（跑工具循环的第二公民）。名字 ↔ ``loops.KNOWN_LOOPS`` 由导入期自检守护。
LoopName = Literal["pydantic_ai", "claude_sdk", "codex", "kimi_code", "opencode"]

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
    "authoring_assistant": (),
}

#: 每个角色允许的视角。
ROLE_PERSPECTIVE: Final[Mapping[str, Perspective]] = {
    "actor": "seat",
    "director": "author",
    "narrator": "author",
    "summarizer": "author",
    "direction_assistant": "author",
    "driver": "author",
    "authoring_assistant": "author",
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

    id: AgentProfileId
    channel_id: ChannelId
    role: AgentRole
    seat_id: SeatId | None = None
    worldview: str = ""
    style: str = ""
    instructions: str = ""
    tools: tuple[str, ...] = ()
    monologue: MonologuePolicy = field(default_factory=MonologuePolicy)
    max_tool_calls: int = 4
    model: str | None = None  # 覆盖模板的模型；None = 跟模板
    key_act_model: str | None = None  # 覆盖模板的命门幕模型；None = 跟模板
    version: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None
    persisted: bool = True

    @property
    def effective_tools(self) -> tuple[str, ...]:
        """不看模板时的工具（空 = 角色缺省）。调用时以 ``EffectiveAgent.tools`` 为准。"""
        return _with_monologue(self.role, self.monologue, self.tools or DEFAULT_TOOLS.get(self.role, ()))

    @property
    def key(self) -> tuple[str, str, str | None]:
        return (self.channel_id, self.role, self.seat_id)


def _with_monologue(role: str, monologue: MonologuePolicy, tools: tuple[str, ...]) -> tuple[str, ...]:
    """按独白策略增减 ``inner_monologue``（只对 actor）。"""
    if role != "actor":
        return tools
    if monologue.mode == "on_demand" and "inner_monologue" not in tools:
        return ("inner_monologue", *tools)
    if monologue.mode != "on_demand":
        return tuple(t for t in tools if t != "inner_monologue")
    return tools


# ---------------------------------------------------------------- 角色模板（全局）
class HarnessSettings(BaseModel):
    """pydantic-ai-harness 的能力开关（20-agents.md §4.8）。缺省全开。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    skills: bool = Field(True, description="按需加载的技能（SKILL.md）：模型先只看名字与描述，需要时再加载正文")
    skill_names: tuple[str, ...] | None = Field(None, description="只开放这些技能；None = 角色能用的全部")
    spill: bool = Field(True, description="超长的工具结果另存：只留预览与句柄，模型按需回读")
    spill_over_chars: int = Field(8_000, ge=500, le=200_000, description="工具结果超过这么多字符就另存")
    spill_preview_chars: int = Field(1_000, ge=100, le=20_000, description="另存时留在上下文里的预览长度")
    compact: bool = Field(True, description="一回合内上下文逼近窗口时自动压缩（先清旧工具结果，仍超再摘要）")
    compact_target_fraction: float = Field(0.75, gt=0.1, lt=1.0, description="压缩目标：占模型上下文窗口的比例")
    compact_keep_tool_pairs: int = Field(3, ge=0, le=50, description="清理旧工具结果时保留最近几组调用")
    compact_keep_messages: int = Field(8, ge=2, le=100, description="摘要时保留最近几条消息原样不动")


class AgentTemplate(BaseModel):
    """一个角色的全局模板（settings 表 ``agent_template:<role>``）。没存过的角色用 ``default_template``。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    role: AgentRole
    model: str | None = Field(None, description="这个角色用的模型；None = 设置页的默认模型")
    key_act_model: str | None = Field(None, description="关键幕改用的模型；None = 与主模型相同")
    system_prompt: str = Field("", max_length=8000, description="作者为这个角色写的系统提示词（接在基础指令之后）")
    tools: tuple[str, ...] = Field((), description="默认工具；空 = 内置默认。档案里写了工具则以档案为准")
    loop: LoopName | None = Field(
        None, description="跑工具循环的 harness；None = 跟全局配置 agents.loop（默认 pydantic-ai）"
    )
    harness: HarnessSettings = Field(default_factory=HarnessSettings)
    version: int = 1
    updated_at: datetime | None = None

    @field_validator("loop", mode="before")
    @classmethod
    def _tolerate_removed_loop(cls, v: object) -> object:
        """存量模板里已移除的引擎名（如 antigravity）：视为跟随全局（None）并记 warning，不拖垮整份模板。"""
        if isinstance(v, str) and v and v not in get_args(LoopName):
            logger.warning("agent template loop %s 不是已知的运行引擎（可能已移除），视为跟随全局引擎", v)
            return None
        return v

    @property
    def settings_key(self) -> str:
        return template_key(self.role)


def template_key(role: str) -> str:
    return f"agent_template:{role}"


def default_template(role: AgentRole) -> AgentTemplate:
    return AgentTemplate(role=role)


def validate_template(t: AgentTemplate) -> AgentTemplate:
    """模板校验：演出工具名与视角一致；创作助手的工具由创作用例提供。"""
    if t.role in TOOLLESS_ROLES and (t.tools or t.key_act_model):
        raise ValidationError(
            "创作助手使用专用的资料查询工具，没有演出工具与关键幕模型",
            {"role": t.role, "tools": list(t.tools), "key_act_model": t.key_act_model, "loop": t.loop},
        )
    _check_tools(t.role, t.tools)
    return t.model_copy(update={"tools": tuple(dict.fromkeys(t.tools))})


@dataclass(frozen=True)
class EffectiveAgent:
    """模板 ⊕ 档案：一次调用实际用的配置。"""

    template: AgentTemplate
    profile: AgentProfile

    @property
    def role(self) -> AgentRole:
        return self.profile.role

    def model_for(self, *, key_act: bool) -> str | None:
        """这次调用的模型；None = 交给 llm 的缺省槽位。命门幕先看命门幕模型。"""
        p, t = self.profile, self.template
        if key_act and (p.key_act_model or t.key_act_model):
            return p.key_act_model or t.key_act_model
        return p.model or t.model

    @property
    def tools(self) -> tuple[str, ...]:
        p = self.profile
        base = p.tools or self.template.tools or DEFAULT_TOOLS.get(p.role, ())
        return _with_monologue(p.role, p.monologue, base)

    @property
    def loop_name(self) -> LoopName | None:
        """这次调用用的 harness；None = 跟全局配置 ``agents.loop``。"""
        return self.template.loop

    @property
    def harness(self) -> HarnessSettings:
        return self.template.harness

    def system_prompt(self, base: str) -> str:
        """最终系统提示词：基础指令 → 模板的系统提示词 → 档案的世界观 / 口吻 / 额外要求。"""
        p = self.profile
        parts = [base.strip()]
        if self.template.system_prompt.strip():
            parts.append(self.template.system_prompt.strip())
        if p.worldview:
            parts.append(f"你看世界的方式：{p.worldview.strip()}")
        if p.style:
            parts.append(f"你的口吻与文风：{p.style.strip()}")
        if p.instructions:
            parts.append(f"作者对你的额外要求：{p.instructions.strip()}")
        return "\n\n".join(parts)


def default_profile(channel_id: ChannelId, role: AgentRole, seat_id: SeatId | None = None) -> AgentProfile:
    """没有持久化档案时的有效档案（``persisted=False``，id 为确定性占位）。"""
    pid = f"default:{role}:{seat_id}" if seat_id else f"default:{role}"
    return AgentProfile(id=AgentProfileId(pid), channel_id=channel_id, role=role, seat_id=seat_id, persisted=False)


def validate_profile(p: AgentProfile) -> AgentProfile:
    """档案校验（AC-AGT-06）：角色合法、席位与角色匹配、工具名已知且视角与角色一致、数值在范围内。"""
    check_story_role(p.role)
    if (p.role == "actor") != (p.seat_id is not None):
        raise ValidationError("只有角色席位（actor）的档案绑定席位", {"role": p.role, "seat_id": p.seat_id})
    _check_tools(p.role, p.tools)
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


def check_story_role(role: str) -> None:
    """档案只属于剧本角色；创作助手是全局的，只在设置页的角色模板里配置。"""
    if role in STORY_ROLES:
        return
    if role in ROLES:
        raise ValidationError("创作助手没有剧本档案，请在设置页的角色模板里配置", {"role": role})
    raise ValidationError("未知的 Agent 角色", {"role": role, "allowed": list(STORY_ROLES)})


def _check_tools(role: str, tools: tuple[str, ...]) -> None:
    unknown = [t for t in tools if t not in TOOL_PERSPECTIVE]
    if unknown:
        raise ValidationError("未知的工具", {"tools": unknown, "allowed": sorted(TOOL_PERSPECTIVE)})
    want = ROLE_PERSPECTIVE[role]
    wrong = [t for t in tools if TOOL_PERSPECTIVE[t] != want]
    if wrong:
        raise ValidationError(
            "这个角色不能用这些工具（角色视角与作者视角的工具不能混用）",
            {"role": role, "tools": wrong, "perspective": want},
        )


@dataclass(frozen=True, kw_only=True)
class ToolCallRecord:
    name: str
    args: dict[str, Any] = field(default_factory=dict)  # 工具参数 JSON（开放）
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
class ContextSection:
    """上下文构建的一个区块（演出记录展示用）：标题、全文与可得的 token 估算。"""

    title: str
    text: str
    tokens: int = 0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "text": self.text, "tokens": self.tokens, "note": self.note}

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> ContextSection:
        return ContextSection(
            title=str(d.get("title", "")),
            text=str(d.get("text", "")),
            tokens=int(d.get("tokens", 0)),
            note=str(d.get("note", "")),
        )


@dataclass(frozen=True, kw_only=True)
class TraceContext:
    """一次调用所用的上下文构建记录（缓存与支撑类：可清空，不进事件、不进 hydration）。

    由调用方（rehearsal）从 ``HydratedContext`` 转换后随依赖传入，随 ``AgentTrace`` 保存，
    供作者查看「这个角色这一回合看到了什么、怎么拼出来的」。sections 的顺序与发给模型的
    上下文文本一致；检索与缓存统计来自 ``HydrationMeta``。
    """

    sections: tuple[ContextSection, ...] = ()
    retrieval: str = ""
    cache_hits: int = 0
    cache_misses: int = 0
    llm_calls: int = 0
    truncated: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def to_json(self) -> str:
        return json.dumps(
            {
                "sections": [s.to_dict() for s in self.sections],
                "retrieval": self.retrieval,
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "llm_calls": self.llm_calls,
                "truncated": list(self.truncated),
                "notes": list(self.notes),
            },
            ensure_ascii=False,
        )

    @staticmethod
    def from_json(raw: str) -> TraceContext:
        d = json.loads(raw)
        return TraceContext(
            sections=tuple(ContextSection.from_dict(s) for s in d.get("sections", ())),
            retrieval=str(d.get("retrieval", "")),
            cache_hits=int(d.get("cache_hits", 0)),
            cache_misses=int(d.get("cache_misses", 0)),
            llm_calls=int(d.get("llm_calls", 0)),
            truncated=tuple(str(t) for t in d.get("truncated", ())),
            notes=tuple(str(n) for n in d.get("notes", ())),
        )


@dataclass(frozen=True, kw_only=True)
class AgentTrace:
    """一次实例调用的记录（缓存与支撑类：可清空，不进 hydration、不进导出）。"""

    id: AgentTraceId
    role: AgentRole
    purpose: str
    outcome: TraceOutcome
    started_at: datetime
    ended_at: datetime
    profile_id: AgentProfileId | None = None
    profile_version: int | None = None
    channel_id: ChannelId | None = None
    seat_id: SeatId | None = None
    run_id: RunId | None = None
    act_id: ActId | None = None
    dry_run: bool = False
    tool_calls: tuple[ToolCallRecord, ...] = ()
    inner_monologues: tuple[str, ...] = ()
    output: dict[str, Any] | None = None  # 结构化输出的 JSON（开放）
    messages_json: str | None = None
    context_json: str | None = None  # 上下文构建记录（TraceContext 序列化；未传入时为 None）
    requests: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    error: str | None = None


__all__ = [
    "DEFAULT_TOOLS",
    "ROLES",
    "ROLE_PERSPECTIVE",
    "STORY_ROLES",
    "TOOLLESS_ROLES",
    "TOOL_PERSPECTIVE",
    "AgentProfile",
    "AgentRole",
    "AgentTemplate",
    "ContextSection",
    "EffectiveAgent",
    "HarnessSettings",
    "AgentTrace",
    "LoopName",
    "MonologueMode",
    "MonologuePolicy",
    "ToolCallRecord",
    "StoryRole",
    "TraceContext",
    "TraceOutcome",
    "check_story_role",
    "default_profile",
    "default_template",
    "template_key",
    "validate_profile",
    "validate_template",
]
