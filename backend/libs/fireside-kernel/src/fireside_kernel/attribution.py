"""模型端口共有的业务归因；领域包不需要依赖模型网关。"""

from __future__ import annotations

from dataclasses import dataclass

from fireside_kernel.ids import ActId, AgentTraceId, BranchId, ChannelId, RunId, SeatId, WorldId


@dataclass(frozen=True, kw_only=True)
class ModelAttribution:
    world_id: WorldId | None = None
    channel_id: ChannelId | None = None
    branch_id: BranchId | None = None
    act_id: ActId | None = None
    run_id: RunId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    trace_id: AgentTraceId | None = None
