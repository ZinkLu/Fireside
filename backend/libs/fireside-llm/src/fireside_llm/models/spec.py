"""Model capabilities, context limits and pricing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fireside_kernel.money import cost_from_tokens

from fireside_llm.purposes import Tier


@dataclass(frozen=True, kw_only=True)
class ModelInfo:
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


@dataclass(frozen=True, kw_only=True)
class ModelSpec:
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
    auto: bool = True  # Automatic selection includes curated, discovered and configured models.
    info: ModelInfo | None = None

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


@dataclass(frozen=True, kw_only=True)
class Availability:
    ok: bool
    latency_ms: int | None = None
    detail: str = ""  # ok | unverified | missing_key | unreachable | timeout | rejected | unknown_provider
    checked_at: datetime | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        from fireside_kernel.clock import iso

        return {"ok": self.ok, "latency_ms": self.latency_ms, "detail": self.detail, "checked_at": iso(self.checked_at)}
