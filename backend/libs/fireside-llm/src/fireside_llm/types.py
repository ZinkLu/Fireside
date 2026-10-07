"""网关的值对象（02-llm.md §2）：消息、调用上下文、用量、账本记录、聚合、报价。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId, UsageId, WorldId

from fireside_llm.purposes import Purpose

Role = Literal["system", "user", "assistant"]
Outcome = Literal["ok", "repaired", "failed", "cancelled"]
Modality = Literal["text", "embedding", "image", "audio"]
UnitKind = Literal["tokens", "image", "second", "character", "request"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True, kw_only=True)
class CallContext(ModelAttribution):
    """账本归因与选模型的提示。所有字段可缺省。"""

    is_key_act: bool = False
    model_override: str | None = None  # Agent 档案选的模型 id（D-057）；None = 按用途落到缺省槽位
    # 每次模型请求 / 工具执行前调用；抛出即取消（rehearsal 的 RunCoordinator.check）。不参与比较与哈希
    cancel_check: Callable[[], None] | None = field(default=None, compare=False, repr=False)

    def with_key_act(self, value: bool) -> CallContext:
        return replace(self, is_key_act=value)

    @classmethod
    def from_attribution(cls, attribution: ModelAttribution) -> CallContext:
        if isinstance(attribution, cls):
            return attribution
        return cls(
            world_id=attribution.world_id,
            channel_id=attribution.channel_id,
            branch_id=attribution.branch_id,
            act_id=attribution.act_id,
            run_id=attribution.run_id,
            seat_id=attribution.seat_id,
            job_id=attribution.job_id,
            trace_id=attribution.trace_id,
        )


@dataclass(frozen=True)
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    model: str = ""
    latency_ms: int = 0
    cost_unknown: bool = False

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            tokens_in=self.tokens_in + other.tokens_in,
            tokens_out=self.tokens_out + other.tokens_out,
            cost_usd_micros=self.cost_usd_micros + other.cost_usd_micros,
            model=other.model or self.model,
            latency_ms=self.latency_ms + other.latency_ms,
            cost_unknown=self.cost_unknown or other.cost_unknown,
        )


@dataclass(frozen=True, kw_only=True)
class UsageRecord(Usage):
    """账本一行（文本、嵌入、图像、音频共用；03-domain-model.md §9）。"""

    id: UsageId
    ts: datetime
    purpose: Purpose | str
    provider: str
    outcome: Outcome = "ok"
    modality: Modality = "text"
    units: int = 0
    unit_kind: UnitKind = "tokens"
    world_id: WorldId | None = None
    channel_id: ChannelId | None = None
    branch_id: BranchId | None = None
    act_id: ActId | None = None
    run_id: RunId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    trace_id: str | None = None  # Agent trace or request correlation ID.


@dataclass(frozen=True, kw_only=True)
class UsageQuery:
    """账本查询条件（全部可选，``None`` = 不限）。``since`` 含、``until`` 不含。"""

    world_id: WorldId | None = None
    channel_id: ChannelId | None = None
    branch_id: BranchId | None = None
    act_id: ActId | None = None
    run_id: RunId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    modality: Modality | None = None
    purpose: str | None = None
    outcome: Outcome | None = None
    since: datetime | None = None
    until: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class PurposeAggregate:
    purpose: str
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0


@dataclass(frozen=True, kw_only=True)
class ModalityAggregate:
    modality: str
    calls: int = 0
    units: int = 0
    cost_usd_micros: int = 0


@dataclass(frozen=True, kw_only=True)
class UsageAggregate:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    cost_unknown: bool = False
    by_purpose: tuple[PurposeAggregate, ...] = ()
    by_modality: tuple[ModalityAggregate, ...] = ()


# ---------------------------------------------------------------- 报价
@dataclass(frozen=True, kw_only=True)
class QuoteItem:
    purpose: Purpose | str
    count: int = 1
    est_tokens_in: int | None = None
    is_key_act: bool = False
    model: str | None = None  # Agent 选的模型（D-057）；None = 按用途的缺省槽位


@dataclass(frozen=True, kw_only=True)
class QuotePlan:
    items: tuple[QuoteItem, ...] = ()
    parallel_factor: int = 1


@dataclass(frozen=True, kw_only=True)
class QuoteLine:
    purpose: Purpose
    model: str
    count: int
    est_tokens_in: int
    est_tokens_out: int
    est_usd_micros: int
    cost_unknown: bool = False


@dataclass(frozen=True, kw_only=True)
class Quote:
    calls: tuple[QuoteLine, ...] = ()
    total_usd_micros: int = 0
    basis: Literal["history", "default"] = "default"
    parallel_factor: int = 1
    cost_unknown: bool = False
