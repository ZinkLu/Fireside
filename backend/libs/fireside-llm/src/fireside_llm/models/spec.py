"""ModelSpec 与 Availability（02-llm.md §2 / §4.2）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fireside_llm.purposes import Tier


@dataclass(frozen=True, kw_only=True)
class ModelInfo:
    """模型资料（来自 models.dev，02-llm.md §4.2）：设置页展示用，不参与选路与记账。"""

    name: str = ""  # 显示名
    family: str = ""
    release_date: str = ""  # YYYY-MM-DD
    knowledge: str = ""  # 知识截止，YYYY-MM 或 YYYY-MM-DD
    reasoning: bool = False
    tool_call: bool = False
    structured_output: bool = False
    open_weights: bool = False
    input_modalities: tuple[str, ...] = ()
    output_modalities: tuple[str, ...] = ()
    price_cache_read: int | None = None  # 每 1M 缓存读取 token，USD 微单位
    price_cache_write: int | None = None
    status: str = ""  # 空 | alpha | beta | deprecated
    source: str = ""  # models.dev 里的提供方 id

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
    auto: bool = True  # 空槽位自动挑选时是否考虑：精选目录 / 本地发现 / 配置新增 = 是；models.dev 补齐的其余模型 = 否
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
