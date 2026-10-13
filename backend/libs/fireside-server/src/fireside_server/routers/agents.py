"""Agent 实例：档案、试调用、调用记录（design/10-backend/20-agents.md §6）。全部作者权限。"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Self

from fastapi import APIRouter, Depends, Query
from fireside_agents.harness import SkillInfo, available_skills
from fireside_agents.loops import KNOWN_LOOPS, LoopAuth, missing_requirement, probe_loop
from fireside_agents.model import (
    DEFAULT_TOOLS,
    TOOLLESS_ROLES,
    AgentProfile,
    AgentRole,
    AgentTemplate,
    AgentTrace,
    EffectiveAgent,
    HarnessSettings,
    LoopName,
    StoryRole,
    default_template,
)
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ChannelId, RunId, SeatId
from fireside_store import SqlRepositories
from pydantic import BaseModel, ConfigDict, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    agent_profile_service,
    agent_template_service,
    author_view,
    get_container,
    read,
    rehearsal_preview_service,
    timeline_service,
    write,
)

if TYPE_CHECKING:
    from fireside_agents.application import AgentProfileService, AgentTemplateService
    from fireside_rehearsal.application import RehearsalPreviewService
    from fireside_timeline.application import TimelineService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["agents"])

MonologueMode = Literal["off", "on_demand", "every_turn"]


# ---------------------------------------------------------------- DTO
class MonologuePolicyDto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: MonologueMode = "on_demand"
    max_chars: int = Field(240, ge=40, le=2000)


BASE_PROMPT_PLACEHOLDER = "〔角色基础指令：由 Fireside 按场次与席位现场组装〕"


class AgentProfileDto(BaseModel):
    id: AgentProfileId
    channel_id: ChannelId
    role: AgentRole
    seat_id: SeatId | None = None
    worldview: str = ""
    style: str = ""
    instructions: str = ""
    tools: list[str] = Field(default_factory=list, description="档案里写的工具；空 = 角色默认")
    effective_tools: list[str] = Field(default_factory=list, description="实际会提供给角色的工具（模板 ⊕ 档案）")
    monologue: MonologuePolicyDto
    max_tool_calls: int
    model: str | None = Field(None, description="本剧本覆盖的模型；null = 跟角色模板")
    key_act_model: str | None = Field(None, description="本剧本覆盖的关键幕模型；null = 沿用 Agent 模板")
    effective_model: str | None = Field(None, description="实际使用的模型；null = 设置页的默认模型")
    effective_system_prompt: str = Field("", description="最终系统提示词（基础指令 → 角色模板 → 本档案）")
    version: int
    persisted: bool
    updated_at: datetime | None = None

    @staticmethod
    def of(p: AgentProfile, template: AgentTemplate | None = None) -> AgentProfileDto:
        eff = EffectiveAgent(template or default_template(p.role), p)
        return AgentProfileDto(
            id=p.id,
            channel_id=p.channel_id,
            role=p.role,
            seat_id=p.seat_id,
            worldview=p.worldview,
            style=p.style,
            instructions=p.instructions,
            tools=list(p.tools),
            effective_tools=list(eff.tools),
            monologue=MonologuePolicyDto(mode=p.monologue.mode, max_chars=p.monologue.max_chars),
            max_tool_calls=p.max_tool_calls,
            model=p.model,
            key_act_model=p.key_act_model,
            effective_model=eff.model_for(key_act=False),
            effective_system_prompt=eff.system_prompt(BASE_PROMPT_PLACEHOLDER),
            version=p.version,
            persisted=p.persisted,
            updated_at=p.updated_at,
        )


class AgentProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: StoryRole
    seat_id: SeatId | None = None
    worldview: str | None = None
    style: str | None = None
    instructions: str | None = None
    tools: list[str] | None = None
    monologue: MonologuePolicyDto | None = None
    max_tool_calls: int | None = Field(default=None, ge=0, le=16)
    model: str | None = Field(None, description="覆盖模板的模型；空串 = 回到跟模板")
    key_act_model: str | None = Field(None, description="覆盖模板的关键幕模型；空串 = 恢复沿用模板")


class HarnessSettingsIn(BaseModel):
    """部分更新：只改传了的项；null 也当作不改（``skill_names: null`` 例外，表示开放全部技能）。"""

    model_config = ConfigDict(extra="forbid")
    skills: bool | None = None
    skill_names: list[str] | None = None
    spill: bool | None = None
    spill_over_chars: int | None = Field(None, ge=500, le=200_000)
    spill_preview_chars: int | None = Field(None, ge=100, le=20_000)
    compact: bool | None = None
    compact_target_fraction: float | None = Field(None, gt=0.1, lt=1.0)
    compact_keep_tool_pairs: int | None = Field(None, ge=0, le=50)
    compact_keep_messages: int | None = Field(None, ge=2, le=100)


class AgentTemplateIn(BaseModel):
    """角色模板的部分更新。``model`` / ``key_act_model`` / ``loop`` 传空串 = 回到缺省。"""

    model_config = ConfigDict(extra="forbid")
    model: str | None = None
    key_act_model: str | None = None
    system_prompt: str | None = Field(None, max_length=8000)
    tools: list[str] | None = None
    loop: str | None = Field(None, description="运行引擎；空串 / null = 回到跟全局配置；未知或未安装会被拒绝")
    harness: HarnessSettingsIn | None = None


class SkillDto(BaseModel):
    name: str
    description: str
    source: str = Field(description="builtin = 随 Fireside 发布；否则是技能根目录的路径")


class AgentLoopDto(BaseModel):
    """设置页的运行引擎：都有哪些 harness、装没装、此刻能不能跑、是不是全局缺省。"""

    name: LoopName
    title: str
    description: str
    available: bool = Field(
        description="内置恒真；SDK 实现取决于可选依赖是否已安装，命令行实现取决于本机能否找到对应的命令行"
    )
    extra: str | None = Field(None, description="未安装时需要补的可选依赖，如 fireside-agents[claude]")
    command: str | None = Field(None, description="驱动的本机命令行（如 kimi、opencode）；None = 不需要")
    model_format: str | None = Field(None, description="Agent 模板里给这个引擎指定模型时的格式提示")
    ready: bool | None = Field(
        None, description="此刻能不能跑：内置看文本服务有无可用模型，SDK 实现看本机登录 / API 密钥；null = 探测不出"
    )
    auth: LoopAuth | None = Field(
        None, description="凭据来源：gateway = 经文本服务；api_key = 已配置的 API 密钥；login = 本机命令行登录"
    )
    detail: str = Field("", description="给界面的一句状态说明（不含账号信息）")
    active: bool = Field(False, description="是否为全局运行引擎（agents.loop；设置页存过的值优先）")


class AgentLoopSetting(BaseModel):
    """全局运行引擎（设置页的开关）；存进 settings 表，启动时覆盖配置文件里的 agents.loop。"""

    model_config = ConfigDict(extra="forbid")
    loop: LoopName


class AgentTemplateDto(BaseModel):
    role: AgentRole
    model: str | None
    key_act_model: str | None
    system_prompt: str
    tools: list[str] = Field(description="默认工具；空 = 内置默认")
    loop: LoopName | None = Field(None, description="跑工具循环的 harness；None = 跟全局配置 agents.loop")
    effective_tools: list[str] = Field(description="没有档案覆盖时实际提供的工具")
    harness: HarnessSettings
    skills_available: list[SkillDto] = Field(description="这个角色能用的技能（内置 + $FIRESIDE_HOME/skills）")
    version: int
    updated_at: datetime | None = None

    @staticmethod
    def of(t: AgentTemplate, skills: list[SkillInfo]) -> AgentTemplateDto:
        return AgentTemplateDto(
            role=t.role,
            model=t.model,
            key_act_model=t.key_act_model,
            system_prompt=t.system_prompt,
            tools=list(t.tools),
            loop=t.loop,
            effective_tools=list(t.tools or DEFAULT_TOOLS.get(t.role, ())),
            harness=t.harness,
            skills_available=[SkillDto(name=s.name, description=s.description, source=s.source) for s in skills],
            version=t.version,
            updated_at=t.updated_at,
        )


class ToolCallDto(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    result_preview: str = ""
    ms: int = 0
    error: str | None = None


class AgentTraceSummaryDto(BaseModel):
    id: AgentTraceId
    role: AgentRole
    purpose: str
    outcome: Literal["ok", "failed", "cancelled"]
    seat_id: SeatId | None = None
    run_id: RunId | None = None
    act_id: ActId | None = None
    profile_id: AgentProfileId | None = None
    profile_version: int | None = None
    dry_run: bool = False
    tool_calls: list[ToolCallDto] = Field(default_factory=list)
    inner_monologues: list[str] = Field(default_factory=list)
    requests: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    error: str | None = None
    started_at: datetime
    ended_at: datetime

    @classmethod
    def of(cls, t: AgentTrace, **extra: object) -> Self:
        return cls(
            id=t.id,
            role=t.role,
            purpose=t.purpose,
            outcome=t.outcome,
            seat_id=t.seat_id,
            run_id=t.run_id,
            act_id=t.act_id,
            profile_id=t.profile_id,
            profile_version=t.profile_version,
            dry_run=t.dry_run,
            tool_calls=[ToolCallDto(**c.to_dict()) for c in t.tool_calls],
            inner_monologues=list(t.inner_monologues),
            requests=t.requests,
            tokens_in=t.tokens_in,
            tokens_out=t.tokens_out,
            cost_usd_micros=t.cost_usd_micros,
            error=t.error,
            started_at=t.started_at,
            ended_at=t.ended_at,
            **extra,
        )


class ContextSectionDto(BaseModel):
    title: str
    text: str
    tokens: int = 0
    note: str = ""


class TraceContextDto(BaseModel):
    """这次调用所用的上下文构建记录：区块、检索与缓存统计（未记录时为 null）。"""

    sections: list[ContextSectionDto] = Field(default_factory=list)
    retrieval: str = ""
    cache_hits: int = 0
    cache_misses: int = 0
    llm_calls: int = 0
    truncated: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class AgentTraceDto(AgentTraceSummaryDto):
    output: dict[str, Any] | None = None
    context: TraceContextDto | None = None
    messages: list[dict[str, Any]] | None = Field(
        default=None, description="所选运行引擎的消息转录（思考片段按 agents.keep_thinking 保留）"
    )


class InvokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seat_id: SeatId
    act_id: ActId | None = Field(default=None, description="默认 = 正传上的草稿幕（没有草稿则用正传最新一幕）")


class TurnOutputDto(BaseModel):
    speech: str | None = None
    action: str | None = None


class InvokeOut(BaseModel):
    seat_id: SeatId
    act_id: ActId
    output: TurnOutputDto
    inner_monologues: list[str]
    context_tokens: int
    trace: AgentTraceSummaryDto


# ---------------------------------------------------------------- 路由
@router.get("/channels/{channel_id}/agents", operation_id="agents_list", response_model=list[AgentProfileDto])
async def list_agents(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    profiles_svc: AgentProfileService = Depends(agent_profile_service),
    _: View = Depends(author_view),
) -> list[AgentProfileDto]:
    async with read(c):
        profiles = await profiles_svc.effective_profiles(channel_id)
    host = await c.agent_host()
    return [AgentProfileDto.of(p, await host.template(p.role)) for p in profiles]


@router.put("/channels/{channel_id}/agents", operation_id="agents_upsert", response_model=AgentProfileDto)
async def upsert_agent(
    channel_id: ChannelId,
    body: AgentProfileIn,
    c: Container = Depends(get_container),
    profiles_svc: AgentProfileService = Depends(agent_profile_service),
    _: View = Depends(author_view),
) -> AgentProfileDto:
    fields: dict[str, Any] = body.model_dump(exclude_none=True, exclude={"role", "seat_id"})
    for key in ("model", "key_act_model"):
        if fields.get(key):
            c.gateway.catalog.require(fields[key])  # 认不出的模型 id → E_VALIDATION
    if "monologue" in fields:
        fields["monologue"] = body.monologue.model_dump() if body.monologue else None
    async with write(c):
        saved = await profiles_svc.upsert_profile(channel_id, role=body.role, seat_id=body.seat_id, **fields)
    return AgentProfileDto.of(saved, await (await c.agent_host()).template(saved.role))


@router.delete(
    "/channels/{channel_id}/agents/{profile_id}", operation_id="agents_reset", response_model=AgentProfileDto
)
async def reset_agent(
    channel_id: ChannelId,
    profile_id: AgentProfileId,
    c: Container = Depends(get_container),
    profiles_svc: AgentProfileService = Depends(agent_profile_service),
    _: View = Depends(author_view),
) -> AgentProfileDto:
    async with write(c):
        p = await profiles_svc.reset_profile(channel_id, profile_id)
    return AgentProfileDto.of(p, await (await c.agent_host()).template(p.role))


# ---------------------------------------------------------------- 角色模板（全局，D-057）
async def _template_dto(c: Container, t: AgentTemplate) -> AgentTemplateDto:
    if t.role in TOOLLESS_ROLES:  # 创作助手：单次调用，没有工具与技能
        return AgentTemplateDto.of(t, [])
    host = await c.agent_host()
    return AgentTemplateDto.of(t, available_skills(host.skill_roots, t.role))


AGENT_LOOP_KEY = "agent_loop"


async def apply_agent_loop(c: Container) -> None:
    """启动时把设置页存过的全局运行引擎交给 agents 配置（AgentHost 共用这份配置对象）。"""
    stored = await c.repos.settings.get_model(AGENT_LOOP_KEY, AgentLoopSetting)
    if stored is not None:
        c.config.agents.loop = stored.loop


async def _agent_loops(c: Container) -> list[AgentLoopDto]:
    statuses = await asyncio.gather(*(probe_loop(name, c.gateway) for name in KNOWN_LOOPS))
    return [
        AgentLoopDto(
            name=info.name,  # type: ignore[arg-type]  注册表键与 LoopName 由导入期自检保证一致
            title=info.title,
            description=info.description,
            available=status.installed,
            extra=info.extra,
            command=info.command,
            model_format=info.model_format,
            ready=status.ready,
            auth=status.auth,
            detail=status.detail,
            active=info.name == c.config.agents.loop,
        )
        for info, status in zip(KNOWN_LOOPS.values(), statuses, strict=True)
    ]


@router.get("/agent-loops", operation_id="agent_loops_list", response_model=list[AgentLoopDto])
async def list_agent_loops(
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> list[AgentLoopDto]:
    """跑工具循环的 harness 目录（设置页的运行引擎）：含本机登录 / 钥匙探测，不发模型请求。"""
    return await _agent_loops(c)


@router.put("/settings/agent-loop", operation_id="settings_agent_loop_update", response_model=list[AgentLoopDto])
async def put_agent_loop(
    body: AgentLoopSetting,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> list[AgentLoopDto]:
    """换全局运行引擎：立即生效（下一次调用起），重启后仍在。未安装的引擎直接拒绝；没登录只在界面提示。"""
    if (missing := missing_requirement(body.loop)) is not None:
        info = KNOWN_LOOPS[body.loop]
        raise ValidationError(
            f"这个运行引擎用不了：{missing}", {"loop": body.loop, "extra": info.extra, "command": info.command}
        )
    async with write(c) as u:
        await u.settings.put_model(AGENT_LOOP_KEY, body)
    c.config.agents.loop = body.loop
    logger.info("global agent loop set to %s", body.loop)
    return await _agent_loops(c)


@router.get("/agent-templates", operation_id="agent_templates_list", response_model=list[AgentTemplateDto])
async def list_templates(
    c: Container = Depends(get_container),
    templates_svc: AgentTemplateService = Depends(agent_template_service),
    _: View = Depends(author_view),
) -> list[AgentTemplateDto]:
    """每个角色一份全局模板：模型、系统提示词、缺省工具、运行引擎、harness 能力。剧本里的档案在它之上覆盖。"""
    async with read(c):
        templates = await templates_svc.list_templates()
    return [await _template_dto(c, t) for t in templates]


@router.put("/agent-templates/{role}", operation_id="agent_templates_update", response_model=AgentTemplateDto)
async def update_template(
    role: AgentRole,
    body: AgentTemplateIn,
    c: Container = Depends(get_container),
    templates_svc: AgentTemplateService = Depends(agent_template_service),
    _: View = Depends(author_view),
) -> AgentTemplateDto:
    fields: dict[str, Any] = body.model_dump(exclude_unset=True, exclude={"harness"})
    if body.harness is not None:
        # null = 不改这一项；只有 skill_names 的 null 有含义（= 开放全部技能）
        sent = body.harness.model_dump(exclude_unset=True)
        fields["harness"] = {k: v for k, v in sent.items() if v is not None or k == "skill_names"}
    for key in ("model", "key_act_model"):
        model_id = fields.get(key)
        if model_id:
            c.gateway.catalog.require(model_id)  # 认不出的模型 id → E_VALIDATION
    if "loop" in fields:
        loop_id = (fields["loop"] or "").strip() or None  # 空串 / null 都回到跟全局配置
        if loop_id is not None and loop_id not in KNOWN_LOOPS:
            raise ValidationError("未知的运行引擎", {"loop": loop_id, "allowed": sorted(KNOWN_LOOPS)})
        if loop_id is not None and (missing := missing_requirement(loop_id)) is not None:
            raise ValidationError(f"这个运行引擎用不了：{missing}", {"loop": loop_id})
        fields["loop"] = loop_id
    async with write(c):
        t = await templates_svc.update_template(role, **fields)
    return await _template_dto(c, t)


@router.delete("/agent-templates/{role}", operation_id="agent_templates_reset", response_model=AgentTemplateDto)
async def reset_template(
    role: AgentRole,
    c: Container = Depends(get_container),
    templates_svc: AgentTemplateService = Depends(agent_template_service),
    _: View = Depends(author_view),
) -> AgentTemplateDto:
    async with write(c):
        t = await templates_svc.reset_template(role)
    return await _template_dto(c, t)


@router.post("/channels/{channel_id}/agents/invoke", operation_id="agents_invoke", response_model=InvokeOut)
async def invoke_agent(
    channel_id: ChannelId,
    body: InvokeIn,
    c: Container = Depends(get_container),
    timeline: TimelineService = Depends(timeline_service),
    preview: RehearsalPreviewService = Depends(rehearsal_preview_service),
    _: View = Depends(author_view),
) -> InvokeOut:
    """试调用：不落事件，只写一条 dry_run 的调用记录。"""
    async with read(c) as u:
        act_id = body.act_id or await _default_act(u, timeline, channel_id)
    p = await preview.preview_turn(seat_id=body.seat_id, act_id=act_id)
    return InvokeOut(
        seat_id=p.seat_id,
        act_id=p.act_id,
        output=TurnOutputDto(speech=p.output.speech, action=p.output.action),
        inner_monologues=list(p.inner_monologues),
        context_tokens=p.context_tokens,
        trace=AgentTraceSummaryDto.of(p.trace),
    )


@router.get(
    "/channels/{channel_id}/agent-traces",
    operation_id="agents_traces",
    response_model=list[AgentTraceSummaryDto],
)
async def list_traces(
    channel_id: ChannelId,
    run_id: RunId | None = None,
    act_id: ActId | None = None,
    seat_id: SeatId | None = None,
    limit: int = Query(50, ge=1, le=500),
    c: Container = Depends(get_container),
    profiles_svc: AgentProfileService = Depends(agent_profile_service),
    _: View = Depends(author_view),
) -> list[AgentTraceSummaryDto]:
    async with read(c):
        traces = await profiles_svc.list_traces(channel_id, run_id=run_id, act_id=act_id, seat_id=seat_id, limit=limit)
    return [AgentTraceSummaryDto.of(t) for t in traces]


@router.get("/agent-traces/{trace_id}", operation_id="agents_trace", response_model=AgentTraceDto)
async def get_trace(
    trace_id: AgentTraceId,
    c: Container = Depends(get_container),
    profiles_svc: AgentProfileService = Depends(agent_profile_service),
    _: View = Depends(author_view),
) -> AgentTraceDto:
    async with read(c):
        t = await profiles_svc.get_trace(trace_id)
    messages = json.loads(t.messages_json) if t.messages_json else None
    context: TraceContextDto | None = None
    if t.context_json:
        try:
            context = TraceContextDto(**json.loads(t.context_json))
        except Exception:  # noqa: BLE001 - 记录损坏不挡查看，宁可缺一段
            logger.warning("agent trace %s has malformed context_json", trace_id, exc_info=True)
    return AgentTraceDto.of(t, output=t.output, context=context, messages=messages)


async def _default_act(u: SqlRepositories, timeline: TimelineService, channel_id: ChannelId) -> ActId:
    t = await timeline.get_timeline(channel_id)
    b = await u.branches.get(t.canon_branch_id) if t.canon_branch_id else None
    if b is None:
        raise ValidationError("这部剧本还没有任何一幕", {"channel_id": channel_id})
    act_id = b.draft_act_id or b.tip_act_id
    if not act_id:
        raise ValidationError("这部剧本还没有任何一幕", {"channel_id": channel_id})
    return act_id
