"""MediaModelSpec / OptionSpec / PriceRule（18-mediagen.md §2）。"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from fireside_mediagen.purposes import Modality, Unit

logger = logging.getLogger(__name__)


def normalize_option_key(options: Mapping[str, Any]) -> str:
    """规范化选项串：``k=v;k2=v2``（键排序）。"""
    return ";".join(f"{k}={options[k]}" for k in sorted(options))


def _parse_option_key(key: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in key.split(";"):
        if "=" in part:
            k, _, v = part.partition("=")
            out[k.strip()] = v.strip()
    return out


@dataclass(frozen=True, kw_only=True)
class OptionSpec:
    kind: Literal["enum", "int", "float", "str"]
    values: tuple[Any, ...] | None = None
    min: float | None = None
    max: float | None = None
    default: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "values": list(self.values) if self.values is not None else None,
            "min": self.min,
            "max": self.max,
            "default": self.default,
        }


@dataclass(frozen=True, kw_only=True)
class PriceRule:
    unit: Unit
    usd_micros_per_unit: int | None = None  # None = 价格未知 → cost_unknown
    by_option: Mapping[str, int] = field(default_factory=dict)  # "quality=high;size=1024x1024" → 单价

    def unit_price(self, options: Mapping[str, Any]) -> int | None:
        best: tuple[int, int] | None = None  # (匹配键数, 单价)
        for key, price in self.by_option.items():
            want = _parse_option_key(key)
            if want and all(str(options.get(k)) == v for k, v in want.items()):
                if best is None or len(want) > best[0]:
                    best = (len(want), price)
        if best is not None:
            return best[1]
        return self.usd_micros_per_unit

    def units(self, count: int, duration_s: float | None, characters: int | None = None) -> int:
        if self.unit == Unit.second:
            return count * max(1, math.ceil(duration_s or 0))
        if self.unit == Unit.character:
            return count * max(0, characters or 0)
        if self.unit == Unit.request:
            return 1 if count > 0 else 0
        return count

    def estimate(
        self, options: Mapping[str, Any], count: int, duration_s: float | None, characters: int | None = None
    ) -> int | None:
        price = self.unit_price(options)
        if price is None:
            return None
        return price * self.units(count, duration_s, characters)

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit.value,
            "usd_micros_per_unit": self.usd_micros_per_unit,
            "by_option": dict(self.by_option),
        }


@dataclass(frozen=True, kw_only=True)
class MediaModelSpec:
    id: str
    provider: str  # openai | openrouter | stability | replicate | comfyui:<name> | elevenlabs | test
    modality: Modality
    capabilities: frozenset[str] = frozenset()
    options: Mapping[str, OptionSpec] = field(default_factory=dict)
    price: PriceRule = field(default_factory=lambda: PriceRule(unit=Unit.image))
    local: bool = False
    max_count: int = 1
    model_name: str = ""
    meta: Mapping[str, Any] = field(default_factory=dict)  # 适配器私有（如 ComfyUI 模板路径）

    @property
    def api_model(self) -> str:
        if self.model_name:
            return self.model_name
        prefix = self.provider + ":"
        return self.id[len(prefix) :] if self.id.startswith(prefix) else self.id.partition(":")[2] or self.id

    @property
    def free(self) -> bool:
        return self.local or self.provider == "test"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "modality": self.modality.value,
            "capabilities": sorted(self.capabilities),
            "options": {k: v.to_dict() for k, v in self.options.items()},
            "price": self.price.to_dict(),
            "local": self.local,
            "max_count": self.max_count,
        }
