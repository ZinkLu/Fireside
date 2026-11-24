"""Provider-neutral messages, attribution and metered usage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.ids import GameId, SeatId, UsageId, WorldId

from fireside_llm.purposes import Purpose

Role = Literal["system", "user", "assistant"]
Outcome = Literal["ok", "repaired", "failed", "cancelled"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True, kw_only=True)
class CallContext(ModelAttribution):
    """Attribution and cancellation state passed to a model call."""

    model_override: str | None = None  # A missing template model delegates selection to the purpose's default slot.
    # Raise before a model request or tool call to cancel. Excluded from equality and hashing.
    cancel_check: Callable[[], None] | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cache_read: int = 0  # Cached input tokens are charged at the cache-read rate.
    tokens_cache_write: int = 0  # Cache writes form part of total input and currently use the input rate.
    cost_usd_micros: int = 0
    model: str = ""
    latency_ms: int = 0
    cost_unknown: bool = False

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            tokens_in=self.tokens_in + other.tokens_in,
            tokens_out=self.tokens_out + other.tokens_out,
            tokens_cache_read=self.tokens_cache_read + other.tokens_cache_read,
            tokens_cache_write=self.tokens_cache_write + other.tokens_cache_write,
            cost_usd_micros=self.cost_usd_micros + other.cost_usd_micros,
            model=other.model or self.model,
            latency_ms=self.latency_ms + other.latency_ms,
            cost_unknown=self.cost_unknown or other.cost_unknown,
        )


@dataclass(frozen=True, kw_only=True)
class UsageRecord(Usage):
    """Persisted outcome and token counts."""

    id: UsageId
    ts: datetime
    purpose: Purpose | str
    provider: str
    outcome: Outcome = "ok"
    world_id: WorldId | None = None
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    trace_id: str | None = None  # Agent trace or request correlation ID.


@dataclass(frozen=True, kw_only=True)
class UsageQuery:
    """Filters for usage and cost reporting."""

    world_id: WorldId | None = None
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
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
class UsageAggregate:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    cost_unknown: bool = False
    by_purpose: tuple[PurposeAggregate, ...] = ()


@dataclass(frozen=True, kw_only=True)
class QuoteItem:
    purpose: Purpose | str
    count: int = 1
    est_tokens_in: int | None = None
    model: str | None = None  # A missing agent model uses the purpose's default slot.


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
