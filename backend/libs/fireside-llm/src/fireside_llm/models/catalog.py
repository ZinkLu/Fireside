"""模型目录（02-llm.md §4.2）：内置 catalog.json + 配置覆盖 + 本地端点发现 + 可用性缓存（60 秒）。"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable, Mapping
from datetime import datetime
from functools import lru_cache
from importlib import resources
from typing import Any, Protocol, runtime_checkable

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import ValidationError

from fireside_llm.config import ModelOverride
from fireside_llm.errors import ProviderFailure
from fireside_llm.models.spec import Availability, ModelSpec
from fireside_llm.purposes import Tier

logger = logging.getLogger(__name__)

AdapterLookup = Callable[[str], Any]  # provider name → adapter | None
KeyCheck = Callable[[str], bool]  # provider name → has key


@runtime_checkable
class ProviderLister(Protocol):
    """``adapter_for`` 若同时能列出已配置的提供方（如 ``AdapterRegistry``），刷新时用它补全本地端点。"""

    def providers(self) -> list[str]: ...


@lru_cache(maxsize=1)
def builtin_catalog() -> tuple[str, tuple[ModelSpec, ...]]:
    raw = json.loads((resources.files("fireside_llm.models") / "catalog.json").read_text(encoding="utf-8"))
    specs = tuple(spec_from_dict(d) for d in raw["models"])
    return str(raw.get("version", "unknown")), specs


def spec_from_dict(d: Mapping[str, Any]) -> ModelSpec:
    return ModelSpec(
        id=d["id"],
        provider=d["provider"],
        tier=Tier(d.get("tier", "standard")),
        context_window=int(d.get("context_window", 128_000)),
        price_in=d.get("price_in"),
        price_out=d.get("price_out"),
        capabilities=frozenset(d.get("capabilities", ())),
        max_output_tokens=int(d.get("max_output_tokens", 4096)),
        model_name=d.get("model_name", ""),
        local=bool(d.get("local", False)),
    )


def apply_override(base: ModelSpec | None, model_id: str, ov: ModelOverride) -> ModelSpec:
    if base is None:
        provider = ov.provider or model_id.partition(":")[0]
        base = ModelSpec(id=model_id, provider=provider, tier=Tier(ov.tier or "standard"))
    return ModelSpec(
        id=model_id,
        provider=ov.provider or base.provider,
        tier=Tier(ov.tier) if ov.tier else base.tier,
        context_window=ov.context_window or base.context_window,
        price_in=ov.price_in if ov.price_in is not None else base.price_in,
        price_out=ov.price_out if ov.price_out is not None else base.price_out,
        capabilities=frozenset(ov.capabilities) if ov.capabilities is not None else base.capabilities,
        max_output_tokens=ov.max_output_tokens or base.max_output_tokens,
        model_name=ov.model_name or base.model_name,
        local=ov.local if ov.local is not None else base.local,
    )


#: 目录外的模型 id 可以直接用的提供方（OpenAI 兼容端点的模型由发现机制登记）。
AD_HOC_PROVIDERS: frozenset[str] = frozenset({"anthropic", "openai"})


class ModelCatalog:
    def __init__(
        self,
        overrides: Mapping[str, ModelOverride] | None = None,
        *,
        adapter_for: AdapterLookup,
        has_key: KeyCheck,
        clock: Clock | None = None,
        ttl_s: float = 60.0,
    ) -> None:
        self.version, specs = builtin_catalog()
        self._specs: dict[str, ModelSpec] = {s.id: s for s in specs}
        for mid, ov in (overrides or {}).items():
            self._specs[mid] = apply_override(self._specs.get(mid), mid, ov)
            logger.info("model catalog entry %s overridden by config", mid)
        self._discovered: dict[str, ModelSpec] = {}
        self._adapter_for = adapter_for
        self._has_key = has_key
        self.clock = clock or SystemClock()
        self.ttl_s = ttl_s
        self._avail: dict[str, Availability] = {}  # provider → availability
        self._lock = threading.RLock()
        logger.info("model catalog %s loaded with %d built-in/configured model(s)", self.version, len(self._specs))

    # ------------------------------------------------------------ 规格
    def get(self, model_id: str) -> ModelSpec | None:
        with self._lock:
            return self._specs.get(model_id) or self._discovered.get(model_id)

    def require(self, model_id: str) -> ModelSpec:
        """目录里的规格；目录里没有、但提供方认识的模型按"价格未知"临时登记（用户可以选任意模型，D-057）。"""
        spec = self.get(model_id) or self._ad_hoc(model_id)
        if spec is None:
            logger.warning("unknown model id requested: %s", model_id)
            raise ValidationError(f"认不出这个模型：{model_id}", {"reason": "unknown_model", "model": model_id})
        return spec

    def _ad_hoc(self, model_id: str) -> ModelSpec | None:
        provider, sep, name = model_id.partition(":")
        if not sep or not name or provider not in AD_HOC_PROVIDERS or self._adapter_for(provider) is None:
            return None
        spec = ModelSpec(
            id=model_id,
            provider=provider,
            tier=Tier.standard,
            capabilities=frozenset({"tools", "json_schema", "streaming"}),
        )
        logger.info("model %s is not in the catalog; using it with unknown price and default limits", model_id)
        self.register(spec)
        return spec

    def specs(self) -> list[ModelSpec]:
        with self._lock:
            return [*self._specs.values(), *(s for k, s in self._discovered.items() if k not in self._specs)]

    def register(self, spec: ModelSpec) -> None:
        with self._lock:
            self._discovered[spec.id] = spec

    def local_specs(self) -> list[ModelSpec]:
        return [s for s in self.specs() if s.tier == Tier.local or s.local]

    # ------------------------------------------------------------ 可用性
    def _fresh(self, av: Availability | None) -> bool:
        if av is None or av.checked_at is None:
            return False
        return (self.clock.now() - av.checked_at).total_seconds() < self.ttl_s

    def set_availability(self, provider: str, av: Availability) -> None:
        if av.checked_at is None:
            av = Availability(
                ok=av.ok, latency_ms=av.latency_ms, detail=av.detail, checked_at=self.clock.now(), extra=av.extra
            )
        with self._lock:
            self._avail[provider] = av

    def invalidate(self, provider: str | None = None) -> None:
        with self._lock:
            if provider is None:
                self._avail.clear()
            else:
                self._avail.pop(provider, None)

    def provider_availability(self, provider: str, *, probe: bool = True) -> Availability:
        with self._lock:
            cached = self._avail.get(provider)
        if self._fresh(cached):
            return cached  # type: ignore[return-value]
        now: datetime = self.clock.now()
        adapter = self._adapter_for(provider)
        if adapter is None:
            av = Availability(ok=False, detail="unknown_provider", checked_at=now)
        elif provider == "test":
            av = Availability(ok=True, latency_ms=0, detail="ok", checked_at=now)
        elif provider.startswith("openai_compatible:"):
            # 热路径不打网络（会卡住事件循环）：没探测过就按"未验证、可用"处理，真正的探测在 refresh_availability()
            if cached is not None:
                return cached
            av = Availability(ok=True, detail="unverified", checked_at=None)
        else:
            # 云端提供方：热路径不打网络，只看 key；ProviderSettingsService.test() 才真正 ping
            av = (
                Availability(ok=True, detail="unverified", checked_at=now)
                if self._has_key(provider)
                else Availability(ok=False, detail="missing_key", checked_at=now)
            )
        if cached is None or cached.ok != av.ok:
            logger.info("provider %s availability: ok=%s detail=%s", provider, av.ok, av.detail)
        with self._lock:
            self._avail[provider] = av
        return av

    def availability(self, spec: ModelSpec) -> Availability:
        return self.provider_availability(spec.provider)

    def is_available(self, model_id: str) -> bool:
        spec = self.get(model_id)
        return spec is not None and self.availability(spec).ok

    async def refresh_availability(self, providers: list[str] | None = None) -> None:
        """清缓存、对本地端点做模型发现并探测（网络操作在线程里跑）。启动时与 ``/settings/models/refresh`` 调用。"""
        self.invalidate()
        names = providers or sorted({s.provider for s in self.specs()} | set(self._known_compatible()))
        for p in names:
            if p.startswith("openai_compatible:"):
                await asyncio.to_thread(self.discover, p)
                adapter = self._adapter_for(p)
                if adapter is not None:
                    av = await asyncio.to_thread(adapter.ping)
                    self.set_availability(
                        p, Availability(ok=av.ok, latency_ms=av.latency_ms, detail=av.detail, extra=av.extra)
                    )
                    logger.info("provider %s probed: ok=%s detail=%s", p, av.ok, av.detail)
                    continue
            self.provider_availability(p)

    def _known_compatible(self) -> list[str]:
        if not isinstance(self._adapter_for, ProviderLister):
            return []
        return [p for p in self._adapter_for.providers() if p.startswith("openai_compatible:")]

    def discover(self, provider: str) -> list[ModelSpec]:
        adapter = self._adapter_for(provider)
        if adapter is None:
            return []
        try:
            specs = adapter.list_models()
        except ProviderFailure as exc:
            logger.warning("model discovery failed for %s: %s", provider, exc)
            self.set_availability(provider, Availability(ok=False, detail="unreachable"))
            return []
        with self._lock:
            for s in specs:
                self._discovered[s.id] = s
        self.set_availability(provider, Availability(ok=True, detail="ok"))
        logger.info("discovered %d model(s) on %s", len(specs), provider)
        return specs

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    def list(self) -> list[tuple[ModelSpec, Availability]]:
        return [(s, self.availability(s)) for s in self.specs()]
