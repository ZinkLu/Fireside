"""Read-only runtime model choices, policy and metered usage."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from fireside_models.agents import LoopName
from fireside_models.ids import GameId, SeatId, WorldId
from fireside_models.llm import UsageQuery, UsageRecord
from fireside_server.container import ServerContainer
from fireside_server.deps import get_container, owner_only, read
from fireside_server.dto import j

router = APIRouter(tags=["runtime"], dependencies=[Depends(owner_only)])


class PolicyOut(BaseModel):
    authoring_loop: LoopName
    test_model: bool
    max_upload_mb: float


@router.get("/models", operation_id="runtime_models")
async def models(c: ServerContainer = Depends(get_container)) -> list[dict[str, Any]]:
    """List exactly the models declared in YAML; there is no runtime model input or discovery."""
    return [{**j(spec), "availability": j(av)} for spec, av in c.gateway.catalog.list()]


@router.get("/runtime/policy", operation_id="runtime_policy")
async def policy(c: ServerContainer = Depends(get_container)) -> PolicyOut:
    return PolicyOut(
        authoring_loop=c.config.agents.loop_for("authoring_assistant"),
        test_model=c.config.llm.test_mode,
        max_upload_mb=c.config.media.max_upload_mb,
    )


@router.get("/usage", operation_id="runtime_usage")
async def usage(
    world: WorldId | None = None,
    game: GameId | None = None,
    seat: SeatId | None = None,
    job: str | None = None,
    period: Literal["week", "month"] | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    c: ServerContainer = Depends(get_container),
) -> dict[str, Any]:
    since = None
    if period == "month":
        since = c.clock.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        since = c.clock.now() - timedelta(days=7)
    query = UsageQuery(world_id=world, game_id=game, seat_id=seat, job_id=job, since=since)
    async with read(c) as repos:
        aggregate = await repos.usage.aggregate(query)
        records: list[UsageRecord] = await repos.usage.list(query, limit=limit)
    return {**aggregate.model_dump(), "records": j(records)}
