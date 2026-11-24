"""Attribute model usage to the originating game, seat or workspace."""

from __future__ import annotations

from dataclasses import dataclass

from fireside_kernel.ids import AgentTraceId, GameId, SeatId, WorldId


@dataclass(frozen=True, kw_only=True)
class ModelAttribution:
    world_id: WorldId | None = None
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    trace_id: AgentTraceId | None = None
