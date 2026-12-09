"""Configure agent templates and inspect traces."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Self

from fastapi import APIRouter, Depends, Query
from fireside_kernel.errors import ValidationError, VisibilityDenied
from pydantic import BaseModel, ConfigDict, Field

from fireside.access.service.workspace import WorkspaceSettingsService
from fireside.agents.loops import KNOWN_LOOPS, missing_requirement, probe_loop
from fireside.models.agents import (
    AGENT_LOOP_KEY,
    AgentLoopSetting,
    AgentRole,
    AgentTemplate,
    AgentTrace,
    HarnessSettings,
    LoopAuth,
    LoopName,
)
from fireside.models.ids import AgentTraceId, GameId, SeatId
from fireside.server.container import ServerContainer
from fireside.server.deps import (
    agent_template_service,
    agent_trace_service,
    current_principal,
    get_container,
    owner_only,
    read,
    seat_of,
    write,
)

if TYPE_CHECKING:
    from fireside.agents.service.templates import AgentTemplateService
    from fireside.agents.service.traces import AgentTraceService
    from fireside.models.access import Principal

logger = logging.getLogger(__name__)
router = APIRouter(tags=["agents"], dependencies=[Depends(owner_only)])


# ---------------------------------------------------------------- DTO
class HarnessSettingsIn(BaseModel):
    """Partial update to harness options."""

    model_config = ConfigDict(extra="forbid")
    spill: bool | None = None
    spill_over_chars: int | None = Field(None, ge=500, le=200_000)
    spill_preview_chars: int | None = Field(None, ge=100, le=20_000)
    compact: bool | None = None
    compact_target_fraction: float | None = Field(None, gt=0.1, lt=1.0)
    compact_trigger_tokens: int | None = Field(
        None, ge=1_000, le=10_000_000, description="Absolute trigger in tokens; send null to clear it"
    )
    compact_keep_tool_pairs: int | None = Field(None, ge=0, le=50)
    compact_keep_messages: int | None = Field(None, ge=2, le=100)


class AgentTemplateIn(BaseModel):
    """Editable defaults for an agent role."""

    model_config = ConfigDict(extra="forbid")
    model: str | None = None
    system_prompt: str | None = Field(None, max_length=8000)
    loop: str | None = Field(None, description="Tool loop, or null to use the global configuration")
    harness: HarnessSettingsIn | None = None


class AgentLoopDto(BaseModel):
    """Registered runtime and its current availability."""

    name: LoopName
    title: str
    description: str
    available: bool = Field(description="Built in")
    ready: bool | None = Field(None, description="Current model availability, or null if unknown")
    auth: LoopAuth | None = Field(None, description="Credential source")
    detail: str = Field("", description="Provider status")
    active: bool = Field(False, description="Whether this is the global tool loop")


class AgentTemplateDto(BaseModel):
    role: AgentRole
    model: str | None
    system_prompt: str
    loop: LoopName | None = Field(None, description="Tool loop, or the global configuration")
    harness: HarnessSettings
    version: int
    updated_at: datetime | None = None

    @staticmethod
    def of(t: AgentTemplate) -> AgentTemplateDto:
        return AgentTemplateDto(
            role=t.role,
            model=t.model,
            system_prompt=t.system_prompt,
            loop=t.loop,
            harness=t.harness,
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
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    tool_calls: list[ToolCallDto] = Field(default_factory=list)
    requests: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    error: str | None = None
    loop: str | None = Field(None, description="Tool loop used for this call")
    requested_model: str | None = Field(None, description="Requested model, or null for automatic selection")
    model: str | None = Field(None, description="Model reported by the provider")
    cost_unknown: bool = Field(False, description="Pricing unavailable")
    started_at: datetime
    ended_at: datetime

    @classmethod
    def of(cls, t: AgentTrace, **extra: object) -> Self:
        return cls(
            id=t.id,
            role=t.role,
            purpose=t.purpose,
            outcome=t.outcome,
            game_id=t.game_id,
            seat_id=t.seat_id,
            tool_calls=[ToolCallDto(**c.to_dict()) for c in t.tool_calls],
            requests=t.requests,
            tokens_in=t.tokens_in,
            tokens_out=t.tokens_out,
            cost_usd_micros=t.cost_usd_micros,
            error=t.error,
            loop=t.loop,
            requested_model=t.requested_model,
            model=t.model,
            cost_unknown=t.cost_unknown,
            started_at=t.started_at,
            ended_at=t.ended_at,
            **extra,
        )


class AgentTraceDto(AgentTraceSummaryDto):
    output: dict[str, Any] | None = None
    messages: list[dict[str, Any]] | None = Field(
        default=None, description="Model message history, subject to trace retention settings"
    )


async def apply_agent_loop(c: ServerContainer) -> None:
    """Apply the saved runtime selection."""
    raw = await c.repos.settings.get(AGENT_LOOP_KEY)
    if raw is None:
        return
    loop = raw.get("loop")
    if loop not in KNOWN_LOOPS:
        logger.info("stored agent loop %r removed; falling back to pydantic_ai", loop)
        loop = "pydantic_ai"
    c.config.agents.loop = loop  # type: ignore[assignment] - Import-time validation keeps the registry and LoopName in sync.


async def _agent_loops(c: ServerContainer) -> list[AgentLoopDto]:
    statuses = await asyncio.gather(*(probe_loop(name, c.gateway) for name in KNOWN_LOOPS))
    return [
        AgentLoopDto(
            name=info.name,  # type: ignore[arg-type] - Registry keys are validated against LoopName at import.
            title=info.title,
            description=info.description,
            available=status.installed,
            ready=status.ready,
            auth=status.auth,
            detail=status.detail,
            active=info.name == c.config.agents.loop,
        )
        for info, status in zip(KNOWN_LOOPS.values(), statuses, strict=True)
    ]


@router.get("/agent-loops", operation_id="agent_loops_list", response_model=list[AgentLoopDto])
async def list_agent_loops(
    c: ServerContainer = Depends(get_container),
) -> list[AgentLoopDto]:
    """List available loops and their readiness."""
    return await _agent_loops(c)


@router.put("/settings/agent-loop", operation_id="settings_agent_loop_update", response_model=list[AgentLoopDto])
async def put_agent_loop(
    body: AgentLoopSetting,
    c: ServerContainer = Depends(get_container),
) -> list[AgentLoopDto]:
    """Save the global tool loop."""
    if (missing := missing_requirement(body.loop)) is not None:
        raise ValidationError(f"Tool loop unavailable: {missing}", {"loop": body.loop})
    async with write(c):
        await (await c.load(WorkspaceSettingsService)).save(AGENT_LOOP_KEY, body)
    c.config.agents.loop = body.loop
    logger.info("global agent loop set to %s", body.loop)
    return await _agent_loops(c)


@router.get("/agent-templates", operation_id="agent_templates_list", response_model=list[AgentTemplateDto])
async def list_templates(
    c: ServerContainer = Depends(get_container),
    templates_svc: AgentTemplateService = Depends(agent_template_service),
) -> list[AgentTemplateDto]:
    """List effective role templates."""
    async with read(c):
        templates = await templates_svc.list_templates()
    return [AgentTemplateDto.of(t) for t in templates]


@router.put("/agent-templates/{role}", operation_id="agent_templates_update", response_model=AgentTemplateDto)
async def update_template(
    role: AgentRole,
    body: AgentTemplateIn,
    c: ServerContainer = Depends(get_container),
    templates_svc: AgentTemplateService = Depends(agent_template_service),
) -> AgentTemplateDto:
    fields: dict[str, Any] = body.model_dump(exclude_unset=True, exclude={"harness"})
    if body.harness is not None:
        sent = body.harness.model_dump(exclude_unset=True)
        # Only the absolute compaction trigger is nullable; null clears it.
        fields["harness"] = {k: v for k, v in sent.items() if v is not None or k == "compact_trigger_tokens"}
    model_id = fields.get("model")
    if model_id:
        c.gateway.require_tool_model(model_id)  # Every role runs on tools; unknown or tool-less models are refused.
    if "loop" in fields:
        loop_id = (fields["loop"] or "").strip() or None  # An empty value restores global defaults.
        if loop_id is not None and loop_id not in KNOWN_LOOPS:
            raise ValidationError("Unknown tool loop", {"loop": loop_id, "allowed": sorted(KNOWN_LOOPS)})
        if loop_id is not None and (missing := missing_requirement(loop_id)) is not None:
            raise ValidationError(f"Tool loop unavailable: {missing}", {"loop": loop_id})
        fields["loop"] = loop_id
    async with write(c):
        t = await templates_svc.update_template(role, **fields)
    return AgentTemplateDto.of(t)


@router.delete("/agent-templates/{role}", operation_id="agent_templates_reset", response_model=AgentTemplateDto)
async def reset_template(
    role: AgentRole,
    c: ServerContainer = Depends(get_container),
    templates_svc: AgentTemplateService = Depends(agent_template_service),
) -> AgentTemplateDto:
    async with write(c):
        t = await templates_svc.reset_template(role)
    return AgentTemplateDto.of(t)


async def _not_playing(c: ServerContainer, principal: Principal, game_id: GameId) -> None:
    """Restrict diagnostics to the GM or observing owner."""
    seat = await seat_of(c, principal, game_id)
    if seat is not None and seat.role != "gm":
        raise VisibilityDenied("Seated players cannot inspect game traces")


@router.get("/games/{game_id}/agent-traces", operation_id="agents_traces", response_model=list[AgentTraceSummaryDto])
async def list_traces(
    game_id: GameId,
    seat_id: SeatId | None = None,
    limit: int = Query(50, ge=1, le=500),
    c: ServerContainer = Depends(get_container),
    traces: AgentTraceService = Depends(agent_trace_service),
    principal: Principal = Depends(current_principal),
) -> list[AgentTraceSummaryDto]:
    await _not_playing(c, principal, game_id)
    async with read(c):
        found = await traces.list_traces(game_id=game_id, seat_id=seat_id, limit=limit)
    return [AgentTraceSummaryDto.of(t) for t in found]


@router.get("/agent-traces/{trace_id}", operation_id="agents_trace", response_model=AgentTraceDto)
async def get_trace(
    trace_id: AgentTraceId,
    c: ServerContainer = Depends(get_container),
    traces: AgentTraceService = Depends(agent_trace_service),
    principal: Principal = Depends(current_principal),
) -> AgentTraceDto:
    async with read(c):
        t = await traces.get_trace(trace_id)
    if t.game_id is not None:
        await _not_playing(c, principal, t.game_id)
    messages = json.loads(t.messages_json) if t.messages_json else None
    return AgentTraceDto.of(t, output=t.output, messages=messages)
