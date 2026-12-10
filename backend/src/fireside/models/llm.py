"""Provider-neutral messages, attribution and metered usage."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from typing import Any, Final, Literal, override

from fireside_kernel.money import cost_from_tokens
from pydantic import Field

from fireside.models.base import FrozenModel
from fireside.models.ids import AgentTraceId, GameId, SeatId, UsageId, WorldId


class ModelAttribution(FrozenModel):
    """Attribute model usage to the originating game, seat or workspace."""

    world_id: WorldId | None = None
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    trace_id: AgentTraceId | None = None


Role = Literal["system", "user", "assistant"]
Outcome = Literal["ok", "repaired", "failed", "cancelled"]


class Message(FrozenModel):
    role: Role
    content: str


class CallContext(ModelAttribution):
    """Attribution and cancellation state passed to a model call."""

    model_override: str | None = None  # A missing template model delegates selection to the purpose's default slot.
    # Raise before a model request or tool call to cancel. Excluded from equality and hashing.
    cancel_check: Callable[[], None] | None = Field(default=None, repr=False)

    def _compared(self) -> tuple[object, ...]:
        return tuple(getattr(self, name) for name in type(self).model_fields if name != "cancel_check")

    @override
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CallContext) or type(other) is not type(self):
            return NotImplemented
        return self._compared() == other._compared()

    @override
    def __hash__(self) -> int:
        return hash(self._compared())


class Usage(FrozenModel):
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


class UsageQuery(FrozenModel):
    """Filters for usage and cost reporting."""

    world_id: WorldId | None = None
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    job_id: str | None = None
    purpose: str | None = None
    outcome: Outcome | None = None
    since: datetime | None = None
    until: datetime | None = None


class PurposeAggregate(FrozenModel):
    purpose: str
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0


class UsageAggregate(FrozenModel):
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    cost_unknown: bool = False
    by_purpose: tuple[PurposeAggregate, ...] = ()


class QuoteItem(FrozenModel):
    purpose: Purpose | str
    count: int = 1
    est_tokens_in: int | None = None
    model: str | None = None  # A missing agent model uses the purpose's default slot.


class QuotePlan(FrozenModel):
    items: tuple[QuoteItem, ...] = ()
    parallel_factor: int = 1


class QuoteLine(FrozenModel):
    purpose: Purpose
    model: str
    count: int
    est_tokens_in: int
    est_tokens_out: int
    est_usd_micros: int
    cost_unknown: bool = False


class Quote(FrozenModel):
    calls: tuple[QuoteLine, ...] = ()
    total_usd_micros: int = 0
    basis: Literal["history", "default"] = "default"
    parallel_factor: int = 1
    cost_unknown: bool = False


class ModelInfo(FrozenModel):
    """Public model catalog entry."""

    name: str = ""
    family: str = ""
    release_date: str = ""  # YYYY-MM-DD
    knowledge: str = ""  # Knowledge cutoff in YYYY-MM or YYYY-MM-DD format.
    reasoning: bool = False
    tool_call: bool = False
    structured_output: bool = False
    open_weights: bool = False
    input_modalities: tuple[str, ...] = ()
    output_modalities: tuple[str, ...] = ()
    price_cache_read: int | None = None  # Micro-USD per million cached input tokens.
    price_cache_write: int | None = None
    status: str = ""  # Empty, alpha, beta or deprecated.
    source: str = ""  # Provider identifier on models.dev.

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "family": self.family,
            "release_date": self.release_date,
            "knowledge": self.knowledge,
            "reasoning": self.reasoning,
            "tool_call": self.tool_call,
            "structured_output": self.structured_output,
            "open_weights": self.open_weights,
            "input_modalities": list(self.input_modalities),
            "output_modalities": list(self.output_modalities),
            "price_cache_read": self.price_cache_read,
            "price_cache_write": self.price_cache_write,
            "status": self.status,
            "source": self.source,
        }


class ModelSpec(FrozenModel):
    id: str  # Unique catalog identifier in provider:model format.
    provider: str  # anthropic | openai | openai_compatible:<name> | test
    tier: Tier
    context_window: int = 128_000
    price_in: int | None = None  # Micro-USD per million input tokens. None means unknown.
    price_out: int | None = None
    capabilities: frozenset[str] = frozenset()
    max_output_tokens: int = 4096
    model_name: str = ""  # Provider-side model name. Defaults to the model ID without its provider prefix.
    local: bool = False
    auto: bool = False  # Retained in the public model view; explicit configuration never auto-selects.
    info: ModelInfo | None = None
    thinking: bool | None = None
    prompt_cache: bool | None = None

    @property
    def api_model(self) -> str:
        if self.model_name:
            return self.model_name
        prefix = self.provider + ":"
        return self.id[len(prefix) :] if self.id.startswith(prefix) else self.id.partition(":")[2] or self.id

    @property
    def free(self) -> bool:
        return self.provider == "test" or self.local

    @property
    def price_known(self) -> bool:
        return self.free or (self.price_in is not None and self.price_out is not None)

    def call_cost(self, tokens_in: int, tokens_out: int, cache_read: int = 0, cache_write: int = 0) -> int:
        """Compute the price including discounted cached input."""
        hit_read = min(cache_read, tokens_in)
        hit_write = min(cache_write, tokens_in - hit_read)
        info_read = self.info.price_cache_read if self.info is not None else None
        info_write = self.info.price_cache_write if self.info is not None else None
        read_price = self.price_in if info_read is None else info_read
        write_price = self.price_in if info_write is None else info_write
        return (
            cost_from_tokens(tokens_in - hit_read - hit_write, self.price_in)
            + cost_from_tokens(hit_read, read_price)
            + cost_from_tokens(hit_write, write_price)
            + cost_from_tokens(tokens_out, self.price_out)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "tier": self.tier.value,
            "context_window": self.context_window,
            "price_in": self.price_in,
            "price_out": self.price_out,
            "capabilities": sorted(self.capabilities),
            "max_output_tokens": self.max_output_tokens,
            "local": self.local,
            "auto": self.auto,
            "info": self.info.to_dict() if self.info else None,
        }


class Availability(FrozenModel):
    ok: bool
    latency_ms: int | None = None
    detail: str = ""  # ok | unverified | missing_key | unreachable | timeout | rejected | unknown_provider
    checked_at: datetime | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        from fireside_kernel.clock import iso

        return {"ok": self.ok, "latency_ms": self.latency_ms, "detail": self.detail, "checked_at": iso(self.checked_at)}


class Purpose(StrEnum):
    authoring_chat = "authoring_chat"
    authoring_generate = "authoring_generate"
    rule_sandbox = "rule_sandbox"
    wiki_rewrite = "wiki_rewrite"
    summary_draft = "summary_draft"  # Draft a document summary from the body.
    gm_turn = "gm_turn"  # One AI GM turn.
    gm_voice = "gm_voice"  # One unseated figure's line, voiced by a discarded fork of the AI GM's session.
    gm_prep = "gm_prep"  # One backstage Director run: opening preparation and later brief refreshes.
    seat_turn = "seat_turn"  # One AI player or NPC turn.
    channel_judge = "channel_judge"  # Decide whether the GM takes the floor in a speaking queue; a decision model only.
    compact = "compact"  # Summarize a seat's agent session in the background; it uses the seat's turn model.


class Tier(StrEnum):
    """Catalog tier used for automatic model selection."""

    strong = "strong"
    standard = "standard"
    cheap = "cheap"
    local = "local"


class ModelSlot(StrEnum):
    """Default model slot for a call without an explicit selection."""

    default = "default"
    cheap = "cheap"


#: Lightweight tasks use the cheap model unless the agent specifies a model.
CHEAP_PURPOSES: Final[frozenset[Purpose]] = frozenset({Purpose.summary_draft})
#: Purposes answered through ``Gateway.decide``: a decision model (`llm.decision_models`), or the language model
#: chosen when the gateway is assembled. The router resolves no text model for them.
DECISION_PURPOSES: Final[frozenset[Purpose]] = frozenset({Purpose.channel_judge})
#: Where a decision's scores come from: a decision model's own probabilities and confidence, or a language model's
#: self-assessment, which is not calibrated like a decision model's.
DecisionScores = Literal["decision_model", "self_reported"]


class DecisionQuestion(FrozenModel):
    """A predefined Choice question for a decision model, which picks one option and gives each a probability.

    ``options`` maps each option name to the description the model weighs it by, in the order offered.
    """

    instructions: str
    options: dict[str, str]


class DecisionRequest(FrozenModel):
    """The state a decision model evaluates, and the named questions it answers about that state together."""

    state: dict[str, Any]
    questions: dict[str, DecisionQuestion]


class DecisionAnswer(FrozenModel):
    """A validated answer to one Choice question.

    ``probabilities`` holds every option's probability and ``confidence`` the provider's own measure of how
    concentrated they are. Both are kept as reported; neither is derived from the other or from the choice here. A
    decision model always reports both. A language model may leave them out (an empty map, None) and add a short
    ``reason``; its numbers are self-assessed, not calibrated.
    """

    choice: str
    confidence: float | None
    probabilities: dict[str, float]
    reason: str = ""


class DecisionResult(FrozenModel):
    """Validated answers, attributed to the model that actually answered."""

    provider: str
    #: Canonical ``<provider>:<model>`` of the model that answered, as the provider reported it.
    model: str
    #: Canonical ID of the model or alias the configuration named.
    requested_model: str
    answers: dict[str, DecisionAnswer]
    usage: Usage
    #: Provider requests made, retries included.
    attempts: int = 1
    scores: DecisionScores = "decision_model"
