"""Inspect agent traces."""

from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Self

from fastapi import APIRouter, Depends, Query
from fireside_kernel.errors import VisibilityDenied
from pydantic import BaseModel, Field

from fireside_models.agents import AgentRole, AgentTrace
from fireside_models.ids import AgentTraceId, GameId, SeatId
from fireside_play.roll_privacy import trace_call, trace_messages
from fireside_server.container import ServerContainer
from fireside_server.deps import agent_trace_service, current_principal, get_container, owner_only, read, seat_of

if TYPE_CHECKING:
    from fireside_agents.service.traces import AgentTraceService
    from fireside_models.access import Principal

router = APIRouter(tags=["agents"], dependencies=[Depends(owner_only)])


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
    loop: str | None = None
    requested_model: str | None = None
    model: str | None = None
    cost_unknown: bool = False
    started_at: datetime
    ended_at: datetime

    @classmethod
    def of(cls, trace: AgentTrace, **extra: object) -> Self:
        return cls(
            id=trace.id,
            role=trace.role,
            purpose=trace.purpose,
            outcome=trace.outcome,
            game_id=trace.game_id,
            seat_id=trace.seat_id,
            tool_calls=[ToolCallDto(**trace_call(call.to_dict())) for call in trace.tool_calls],
            requests=trace.requests,
            tokens_in=trace.tokens_in,
            tokens_out=trace.tokens_out,
            cost_usd_micros=trace.cost_usd_micros,
            error=trace.error,
            loop=trace.loop,
            requested_model=trace.requested_model,
            model=trace.model,
            cost_unknown=trace.cost_unknown,
            started_at=trace.started_at,
            ended_at=trace.ended_at,
            **extra,
        )


class AgentTraceDto(AgentTraceSummaryDto):
    output: dict[str, Any] | None = None
    messages: list[dict[str, Any]] | None = Field(
        default=None, description="Model message history, subject to trace retention settings"
    )


async def _not_playing(c: ServerContainer, principal: Principal, game_id: GameId) -> None:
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
    return [AgentTraceSummaryDto.of(trace) for trace in found]


@router.get("/agent-traces/{trace_id}", operation_id="agents_trace", response_model=AgentTraceDto)
async def get_trace(
    trace_id: AgentTraceId,
    c: ServerContainer = Depends(get_container),
    traces: AgentTraceService = Depends(agent_trace_service),
    principal: Principal = Depends(current_principal),
) -> AgentTraceDto:
    async with read(c):
        trace = await traces.get_trace(trace_id)
    if trace.game_id is not None:
        await _not_playing(c, principal, trace.game_id)
    messages = trace_messages(trace.messages_json) if trace.messages_json else None
    if trace.loop == "decision_model" and isinstance(messages, dict):
        # Stored decision requests also appear in the trace viewer's message timeline, including existing traces.
        messages = [
            {
                "kind": "request",
                "parts": [{"part_kind": "user-prompt", "content": json.dumps(messages, ensure_ascii=False, indent=2)}],
            }
        ]
    return AgentTraceDto.of(trace, output=trace.output, messages=messages)
