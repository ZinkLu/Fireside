"""Agent 实例：档案、试调用、调用记录（design/10-backend/20-agents.md §6）。全部作者权限。"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fireside_agents.application import profiles as agp
from fireside_agents.model import AgentProfile, AgentTrace
from fireside_kernel.errors import ValidationError
from fireside_rehearsal.application.preview import preview_turn
from fireside_timeline.application import service as tl
from pydantic import BaseModel, ConfigDict, Field

from fireside_server.container import Container
from fireside_server.deps import View, author_view, get_container, read, write

logger = logging.getLogger(__name__)
router = APIRouter(tags=["agents"])

Role = Literal["actor", "director", "narrator", "summarizer", "direction_assistant", "driver"]
MonologueMode = Literal["off", "on_demand", "every_turn"]


# ---------------------------------------------------------------- DTO
class MonologuePolicyDto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: MonologueMode = "on_demand"
    max_chars: int = Field(240, ge=40, le=2000)


class AgentProfileDto(BaseModel):
    id: str
    channel_id: str
    role: Role
    seat_id: str | None = None
    worldview: str = ""
    style: str = ""
    instructions: str = ""
    tools: list[str] = Field(default_factory=list, description="档案里写的工具；空 = 角色缺省")
    effective_tools: list[str] = Field(default_factory=list, description="实际会提供给实例的工具")
    monologue: MonologuePolicyDto
    max_tool_calls: int
    version: int
    persisted: bool
    updated_at: datetime | None = None

    @staticmethod
    def of(p: AgentProfile) -> AgentProfileDto:
        return AgentProfileDto(
            id=p.id,
            channel_id=p.channel_id,
            role=p.role,
            seat_id=p.seat_id,
            worldview=p.worldview,
            style=p.style,
            instructions=p.instructions,
            tools=list(p.tools),
            effective_tools=list(p.effective_tools),
            monologue=MonologuePolicyDto(mode=p.monologue.mode, max_chars=p.monologue.max_chars),
            max_tool_calls=p.max_tool_calls,
            version=p.version,
            persisted=p.persisted,
            updated_at=p.updated_at,
        )


class AgentProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role
    seat_id: str | None = None
    worldview: str | None = None
    style: str | None = None
    instructions: str | None = None
    tools: list[str] | None = None
    monologue: MonologuePolicyDto | None = None
    max_tool_calls: int | None = Field(default=None, ge=0, le=16)


class ToolCallDto(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    result_preview: str = ""
    ms: int = 0
    error: str | None = None


class AgentTraceSummaryDto(BaseModel):
    id: str
    role: Role
    purpose: str
    outcome: Literal["ok", "failed", "cancelled"]
    seat_id: str | None = None
    run_id: str | None = None
    act_id: str | None = None
    profile_id: str | None = None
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
    def of(cls, t: AgentTrace, **extra: Any) -> Any:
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


class AgentTraceDto(AgentTraceSummaryDto):
    output: dict[str, Any] | None = None
    messages: list[dict[str, Any]] | None = Field(default=None, description="pydantic-ai 消息（thinking 已剔除）")


class InvokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seat_id: str
    act_id: str | None = Field(default=None, description="缺省 = 正传上的草稿幕（没有草稿则用正传最新一幕）")


class TurnOutputDto(BaseModel):
    speech: str | None = None
    action: str | None = None


class InvokeOut(BaseModel):
    seat_id: str
    act_id: str
    output: TurnOutputDto
    inner_monologues: list[str]
    context_tokens: int
    trace: AgentTraceSummaryDto


# ---------------------------------------------------------------- 路由
@router.get("/channels/{channel_id}/agents", operation_id="agents_list", response_model=list[AgentProfileDto])
async def list_agents(
    channel_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> list[AgentProfileDto]:
    async with read(c) as u:
        return [AgentProfileDto.of(p) for p in await agp.effective_profiles(u, channel_id)]


@router.put("/channels/{channel_id}/agents", operation_id="agents_upsert", response_model=AgentProfileDto)
async def upsert_agent(
    channel_id: str, body: AgentProfileIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> AgentProfileDto:
    fields: dict[str, Any] = body.model_dump(exclude_none=True, exclude={"role", "seat_id"})
    if "monologue" in fields:
        fields["monologue"] = body.monologue.model_dump() if body.monologue else None
    async with write(c) as u:
        saved = await agp.upsert_profile(u, channel_id, role=body.role, seat_id=body.seat_id, **fields)
    return AgentProfileDto.of(saved)


@router.delete(
    "/channels/{channel_id}/agents/{profile_id}", operation_id="agents_reset", response_model=AgentProfileDto
)
async def reset_agent(
    channel_id: str, profile_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> AgentProfileDto:
    async with write(c) as u:
        return AgentProfileDto.of(await agp.reset_profile(u, channel_id, profile_id))


@router.post("/channels/{channel_id}/agents/invoke", operation_id="agents_invoke", response_model=InvokeOut)
async def invoke_agent(
    channel_id: str, body: InvokeIn, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> InvokeOut:
    """试调用：不落事件，只写一条 dry_run 的调用记录。"""
    async with read(c) as u:
        act_id = body.act_id or await _default_act(u, channel_id)
    p = await preview_turn(
        repos=c.repos,
        transaction=c.transaction,
        hydration=c.hydration,
        gateway=c.gateway,
        host=c.agent_host,
        seat_id=body.seat_id,
        act_id=act_id,
        config=c.config.rehearsal,
    )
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
    channel_id: str,
    run_id: str | None = None,
    act_id: str | None = None,
    seat_id: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> list[AgentTraceSummaryDto]:
    async with read(c) as u:
        traces = await agp.list_traces(u, channel_id, run_id=run_id, act_id=act_id, seat_id=seat_id, limit=limit)
    return [AgentTraceSummaryDto.of(t) for t in traces]


@router.get("/agent-traces/{trace_id}", operation_id="agents_trace", response_model=AgentTraceDto)
async def get_trace(
    trace_id: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> AgentTraceDto:
    async with read(c) as u:
        t = await agp.get_trace(u, trace_id)
    messages = json.loads(t.messages_json) if t.messages_json else None
    return AgentTraceDto.of(t, output=t.output, messages=messages)


async def _default_act(u: Any, channel_id: str) -> str:
    t = await tl.get_timeline(u, channel_id)
    b = await u.branches.get(t.canon_branch_id)
    act_id = b.draft_act_id or b.tip_act_id
    if not act_id:
        raise ValidationError("这部剧本还没有任何一幕", {"channel_id": channel_id})
    return act_id
