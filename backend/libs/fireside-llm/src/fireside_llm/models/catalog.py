"""模型目录（02-llm.md §4.2）：models.dev 资料 + 精选 catalog.json + 配置覆盖 + 本地端点发现 + 可用性缓存（60 秒）。

层次（后者压前者）：

1. models.dev：内建提供方（anthropic / openai）的全部文本模型——价格、上下文、能力、资料；不参与自动挑选；
2. ``catalog.json`` 精选：给其中一部分定档位并纳入自动挑选；models.dev 没有的条目用这里写的事实兜底；
3. 配置 ``llm.models``：逐项覆盖或新增。

OpenAI 兼容服务发现的模型，服务地址对得上 models.dev 的某个云端提供方时补上价格与上限（不再按本地免费处理）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from importlib import resources
from typing import Any, Protocol, runtime_checkable

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError

from fireside_llm.config import CompatibleEndpoint, ModelOverride
from fireside_llm.errors import ProviderFailure
from fireside_llm.models.models_dev import (
    MODELS_DEV_URL,
    SOURCE_NAME,
    ModelsDevData,
    ModelsDevStore,
    builtin_specs,
    bundled_snapshot,
    match_sources,
    text_model,
    to_spec,
)
from fireside_llm.models.spec import Availability, ModelSpec
from fireside_llm.purposes import Tier

logger = logging.getLogger(__name__)

AdapterLookup = Callable[[str], Any]  # provider name → adapter | None
KeyCheck = Callable[[str], bool]  # provider name → has key


@runtime_checkable
class ProviderLister(Protocol):
    """``adapter_for`` 若同时能列出已配置的提供方（如 ``AdapterRegistry``），刷新时用它补全本地端点。"""

    def providers(self) -> list[str]: ...


@runtime_checkable
class EndpointLookup(Protocol):
    """``adapter_for`` 若能给出兼容服务的配置（如 ``AdapterRegistry``），发现的模型按服务地址匹配 models.dev。"""

    def compatible_endpoint(self, provider: str) -> CompatibleEndpoint | None: ...


@dataclass(frozen=True, kw_only=True)
class ModelsDevStatus:
    """目录里 models.dev 资料的来历（设置页展示）。"""

    origin: str  # snapshot（随发行版）| cache（手动更新过）
    fetched_at: datetime | None
    url: str
    models: int  # 目录里的模型数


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
    return replace(
        base,
        provider=ov.provider or base.provider,
        tier=Tier(ov.tier) if ov.tier else base.tier,
        context_window=ov.context_window or base.context_window,
        price_in=ov.price_in if ov.price_in is not None else base.price_in,
        price_out=ov.price_out if ov.price_out is not None else base.price_out,
        capabilities=frozenset(ov.capabilities) if ov.capabilities is not None else base.capabilities,
        max_output_tokens=ov.max_output_tokens or base.max_output_tokens,
        model_name=ov.model_name or base.model_name,
        local=ov.local if ov.local is not None else base.local,
        auto=base.auto or ov.tier is not None,  # 配置里给了档位 = 愿意让它参与自动挑选
    )


#: 目录外的模型 id 可以直接用的提供方（OpenAI 兼容端点的模型由发现机制登记）。
AD_HOC_PROVIDERS: frozenset[str] = frozenset({"anthropic", "openai"})


@dataclass(frozen=True, kw_only=True)
class _External:
    """外部 harness 登记的模型命名空间：缺省窗口，以及可选的 models.dev 资料来源。"""

    context_window: int
    source: str | None = None


class ModelCatalog:
    def __init__(
        self,
        overrides: Mapping[str, ModelOverride] | None = None,
        *,
        adapter_for: AdapterLookup,
        has_key: KeyCheck,
        clock: Clock | None = None,
        ttl_s: float = 60.0,
        models_dev: ModelsDevStore | None = None,
    ) -> None:
        self.version, self._curated = builtin_catalog()
        self._overrides: dict[str, ModelOverride] = dict(overrides or {})
        for mid in self._overrides:
            logger.info("model catalog entry %s overridden by config", mid)
        self._store = models_dev
        self._cache_checked = models_dev is None
        self._dev: ModelsDevData = bundled_snapshot()
        self._specs: dict[str, ModelSpec] = self._build_specs()
        self._discovered: dict[str, ModelSpec] = {}
        self._discovered_raw: dict[str, list[ModelSpec]] = {}  # 兼容服务 → 发现时的原始规格（换资料后重新匹配）
        self._adapter_for = adapter_for
        self._has_key = has_key
        self.clock = clock or SystemClock()
        self.ttl_s = ttl_s
        self._avail: dict[str, Availability] = {}  # provider → availability
        self._external: dict[str, _External] = {}  # 外部 harness 自己解析的模型命名空间 → 窗口与资料来源
        self._lock = threading.RLock()
        logger.info("model catalog %s loaded with %d built-in/configured model(s)", self.version, len(self._specs))

    def _build_specs(self) -> dict[str, ModelSpec]:
        """精选条目在前（按 catalog.json 顺序，自动挑选按这个顺序找），其余 models.dev 模型在后。"""
        dev = {s.id: s for s in builtin_specs(self._dev)}
        specs: dict[str, ModelSpec] = {}
        for entry in self._curated:
            base = dev.pop(entry.id, None)
            specs[entry.id] = replace(base, tier=entry.tier, auto=True) if base else entry
        specs.update(dev)
        for mid, ov in self._overrides.items():
            specs[mid] = apply_override(specs.get(mid), mid, ov)
        return specs

    # ------------------------------------------------------------ models.dev
    def models_dev_status(self) -> ModelsDevStatus:
        with self._lock:
            return ModelsDevStatus(
                origin=self._dev.origin,
                fetched_at=self._dev.fetched_at,
                url=self._store.url if self._store else MODELS_DEV_URL,
                models=len(self.specs()),
            )

    def _apply_models_dev(self, data: ModelsDevData) -> None:
        with self._lock:
            self._dev = data
            self._specs = self._build_specs()
            for provider, raw in self._discovered_raw.items():
                for spec in raw:
                    self._discovered[spec.id] = self._enrich(provider, spec)
        logger.info("model catalog now uses models.dev %s data (%d model(s))", data.origin, len(self._specs))

    async def load_models_dev_cache(self) -> None:
        """启动时读一次 ``$FIRESIDE_HOME`` 里手动更新过的缓存（比快照新才用）。只读本地文件，不联网。"""
        if self._cache_checked or self._store is None:
            return
        self._cache_checked = True
        data = await asyncio.to_thread(self._store.load)
        if data.origin == "cache":
            self._apply_models_dev(data)

    async def refresh_models_dev(self) -> ModelsDevStatus:
        """设置页"从 models.dev 更新"：拉取、写缓存、重建目录。失败时目录保持不变。"""
        if self._store is None:
            raise ValidationError("这个目录没有配置 models.dev 来源", {"reason": "models_dev_disabled"})
        try:
            data = await asyncio.to_thread(self._store.fetch, self.clock.now())
        except (ProviderFailure, ValueError) as exc:
            logger.warning("models.dev refresh failed: %s", exc)
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                "暂时没能从 models.dev 更新，目录保持不变",
                provider=SOURCE_NAME,
                reason="unreachable" if isinstance(exc, ProviderFailure) else "invalid_data",
            ) from exc
        self._cache_checked = True
        self._apply_models_dev(data)
        return self.models_dev_status()

    def _enrich(self, provider: str, spec: ModelSpec) -> ModelSpec:
        """兼容服务发现的模型：服务地址对得上 models.dev 的云端提供方时，补价格、上限与资料（不再按本地免费）。

        能力仍按服务配置（``json_schema`` / ``embeddings`` / ``llm.models``），不自动打开工具等输出模式。
        """
        endpoint = (
            self._adapter_for.compatible_endpoint(provider) if isinstance(self._adapter_for, EndpointLookup) else None
        )
        if endpoint is None:
            return spec
        for source in match_sources(self._dev, endpoint_name=endpoint.name, base_url=endpoint.base_url):
            m = source.models.get(spec.api_model)
            if m is None or not text_model(m):
                continue
            dev = to_spec(m, model_id=spec.id, provider=provider, source=source.id)
            explicit = endpoint.model_fields_set
            return replace(
                spec,
                tier=Tier.standard if spec.tier == Tier.local else spec.tier,
                local=False,
                price_in=dev.price_in,
                price_out=dev.price_out,
                context_window=spec.context_window if "context_window" in explicit else dev.context_window,
                max_output_tokens=spec.max_output_tokens if "max_output_tokens" in explicit else dev.max_output_tokens,
                capabilities=spec.capabilities - {"local"},
                info=dev.info,
            )
        return spec

    # ------------------------------------------------------------ 规格
    def get(self, model_id: str) -> ModelSpec | None:
        with self._lock:
            return self._specs.get(model_id) or self._discovered.get(model_id)

    def require(self, model_id: str) -> ModelSpec:
        """目录里的规格；目录里没有、但提供方认识的模型按"价格未知"临时登记（用户可以选任意模型，D-057）。"""
        spec = self.get(model_id) or self._ad_hoc(model_id)
        if spec is None:
            logger.warning("unknown model id requested: %s", model_id)
            raise ValidationError(f"认不出这一项：{model_id}", {"reason": "unknown_model", "model": model_id})
        return spec

    def allow_external(self, namespace: str, *, context_window: int, source: str | None = None) -> None:
        """登记一个由外部 harness 自己解析的模型命名空间（如 ``kimi:``、``opencode:``、``google:``）。

        这类 id 不再报「认不出」：按网关调不了的模型临时登记（提供方即命名空间，可用性恒为 ``unknown_provider``，
        所以网关调用照旧报不可用），窗口取该 harness 登记的值、价格未知。给了 ``source``（models.dev 的提供方 id，
        如 ``google``）时，那里认得的文本模型改用 models.dev 的价格、窗口与资料，harness 据此估算费用。
        """
        with self._lock:
            self._external[namespace] = _External(context_window=context_window, source=source)

    def _ad_hoc(self, model_id: str) -> ModelSpec | None:
        provider, sep, name = model_id.partition(":")
        if not sep or not name:
            return None
        with self._lock:
            external = self._external.get(provider)
            dev = self._dev.providers.get(external.source) if external and external.source else None
        if external is not None:
            m = dev.models.get(name) if dev else None
            if m is not None and dev is not None and text_model(m):
                spec = replace(to_spec(m, model_id=model_id, provider=provider, source=dev.id), auto=False)
            else:
                spec = ModelSpec(
                    id=model_id,
                    provider=provider,
                    tier=Tier.standard,
                    context_window=external.context_window,
                    auto=False,
                )
            logger.info("model %s is resolved by an external harness; the gateway cannot call it", model_id)
            self.register(spec)
            return spec
        if provider not in AD_HOC_PROVIDERS or self._adapter_for(provider) is None:
            return None
        spec = ModelSpec(
            id=model_id,
            provider=provider,
            tier=Tier.standard,
            capabilities=frozenset({"tools", "json_schema", "streaming"}),
            auto=False,  # 用户点名用的，不参与自动挑选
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
        """清缓存、对本地端点做模型发现并探测（网络操作在线程里跑）。启动时与 ``/settings/models/refresh`` 调用。

        首次调用顺带读入手动更新过的 models.dev 缓存（只读本地文件）。
        """
        await self.load_models_dev_cache()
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
            self._discovered_raw[provider] = specs
            enriched = [self._enrich(provider, s) for s in specs]
            for s in enriched:
                self._discovered[s.id] = s
        self.set_availability(provider, Availability(ok=True, detail="ok"))
        logger.info("discovered %d model(s) on %s", len(specs), provider)
        return enriched

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    def list(self) -> list[tuple[ModelSpec, Availability]]:
        return [(s, self.availability(s)) for s in self.specs()]
