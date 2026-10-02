"""ModelSpec 与 Availability（02-llm.md §2 / §4.2）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fireside_llm.purposes import Tier


@dataclass(frozen=True, kw_only=True)
class ModelSpec:
    id: str  # 目录内唯一，形如 provider:model
    provider: str  # anthropic | openai | openai_compatible:<name> | test
    tier: Tier
    context_window: int = 128_000
    price_in: int | None = None  # 每 1M 输入 token，USD 微单位；None = 未知价格
    price_out: int | None = None
    capabilities: frozenset[str] = frozenset()
    max_output_tokens: int = 4096
    model_name: str = ""  # 提供方侧的模型名；缺省 = id 去掉 provider 前缀
    local: bool = False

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
