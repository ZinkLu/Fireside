"""Merge curated, configured and discovered models."""

from __future__ import annotations

import asyncio
import builtins
import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from importlib import resources
from typing import Any, Protocol, runtime_checkable

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llmkit.errors import ProviderFailure
from fireside_llmkit.models_dev import MODELS_DEV_URL, SOURCE_NAME, ModelsDevData, text_model

from fireside.llm.config import CompatibleEndpoint, ModelOverride
from fireside.llm.models.models_dev import ModelsDevStore, builtin_specs, bundled_snapshot, match_sources, to_spec
from fireside.models.llm import Availability, ModelSpec, Tier

logger = logging.getLogger(__name__)

AdapterLookup = Callable[[str], Any]  # provider name → adapter | None
KeyCheck = Callable[[str], bool]  # provider name → has key


@runtime_checkable
class ProviderLister(Protocol):
    """Provider interface for listing supported models."""

    def providers(self) -> list[str]: ...


@runtime_checkable
class EndpointLookup(Protocol):
    """Look up configured provider endpoints."""

    def compatible_endpoint(self, provider: str) -> CompatibleEndpoint | None: ...


@dataclass(frozen=True, kw_only=True)
class ModelsDevStatus:
    """Provenance and age of the external catalog."""

    origin: str  # Bundled snapshot or manually refreshed cache.
    fetched_at: datetime | None
    url: str
    models: int  # Number of models in the catalog.


@lru_cache(maxsize=1)
def builtin_catalog() -> tuple[str, tuple[ModelSpec, ...]]:
    raw = json.loads((resources.files("fireside.llm.models") / "catalog.json").read_text(encoding="utf-8"))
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
    return base.model_copy(
        update={
            "provider": ov.provider or base.provider,
            "tier": Tier(ov.tier) if ov.tier else base.tier,
            "context_window": ov.context_window or base.context_window,
            "price_in": ov.price_in if ov.price_in is not None else base.price_in,
            "price_out": ov.price_out if ov.price_out is not None else base.price_out,
            "capabilities": frozenset(ov.capabilities) if ov.capabilities is not None else base.capabilities,
            "max_output_tokens": ov.max_output_tokens or base.max_output_tokens,
            "model_name": ov.model_name or base.model_name,
            "local": ov.local if ov.local is not None else base.local,
            "auto": base.auto or ov.tier is not None,  # Explicitly configured tiers opt into automatic selection.
        }
    )


#: Providers that accept model IDs outside the catalog. Compatible endpoints use discovery.
AD_HOC_PROVIDERS: frozenset[str] = frozenset({"anthropic", "openai"})


@dataclass(frozen=True, kw_only=True)
class _External:
    """Metadata from an external catalog."""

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
        # Retain the discovered specs to rematch when the catalog changes.
        self._discovered_raw: dict[str, list[ModelSpec]] = {}
        self._adapter_for = adapter_for
        self._has_key = has_key
        self.clock = clock or SystemClock()
        self.ttl_s = ttl_s
        self._avail: dict[str, Availability] = {}  # provider → availability
        # Model namespaces resolved by external harnesses, with context windows and sources.
        self._external: dict[str, _External] = {}
        self._lock = threading.RLock()
        logger.info("model catalog %s loaded with %d built-in/configured model(s)", self.version, len(self._specs))

    def _build_specs(self) -> dict[str, ModelSpec]:
        """Construct the merged catalog in precedence order."""
        dev = {s.id: s for s in builtin_specs(self._dev)}
        specs: dict[str, ModelSpec] = {}
        for entry in self._curated:
            base = dev.pop(entry.id, None)
            specs[entry.id] = base.model_copy(update={"tier": entry.tier, "auto": True}) if base else entry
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
        """Load a local catalog snapshot."""
        if self._cache_checked or self._store is None:
            return
        self._cache_checked = True
        data = await asyncio.to_thread(self._store.load)
        if data.origin == "cache":
            self._apply_models_dev(data)

    async def refresh_models_dev(self) -> ModelsDevStatus:
        """Refresh external catalog metadata."""
        if self._store is None:
            raise ValidationError(
                "No models.dev source is configured for this catalog", {"reason": "models_dev_disabled"}
            )
        try:
            data = await asyncio.to_thread(self._store.fetch, self.clock.now())
        except (ProviderFailure, ValueError) as exc:
            logger.warning("models.dev refresh failed: %s", exc)
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                "Could not refresh the models.dev catalog",
                provider=SOURCE_NAME,
                reason="unreachable" if isinstance(exc, ProviderFailure) else "invalid_data",
            ) from exc
        self._cache_checked = True
        self._apply_models_dev(data)
        return self.models_dev_status()

    def _enrich(self, provider: str, spec: ModelSpec) -> ModelSpec:
        """Fill missing model metadata from matched sources."""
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
            capabilities = spec.capabilities - {"local"}
            if endpoint.tools is None and "tools" in dev.capabilities:
                # models.dev tool_call holds unless the endpoint declares its tool support itself.
                capabilities |= {"tools"}
            return spec.model_copy(
                update={
                    "tier": Tier.standard if spec.tier == Tier.local else spec.tier,
                    "local": False,
                    "price_in": dev.price_in,
                    "price_out": dev.price_out,
                    "context_window": spec.context_window if "context_window" in explicit else dev.context_window,
                    "max_output_tokens": spec.max_output_tokens
                    if "max_output_tokens" in explicit
                    else dev.max_output_tokens,
                    "capabilities": capabilities,
                    "info": dev.info,
                }
            )
        return spec

    def get(self, model_id: str) -> ModelSpec | None:
        with self._lock:
            return self._specs.get(model_id) or self._discovered.get(model_id)

    def require(self, model_id: str) -> ModelSpec:
        """Resolve a known model or raise a validation error."""
        spec = self.get(model_id) or self._ad_hoc(model_id)
        if spec is None:
            logger.warning("unknown model id requested: %s", model_id)
            raise ValidationError(f"Unknown item: {model_id}", {"reason": "unknown_model", "model": model_id})
        return spec

    def allow_external(self, namespace: str, *, context_window: int, source: str | None = None) -> None:
        """Make a named external model available for selection."""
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
                spec = to_spec(m, model_id=model_id, provider=provider, source=dev.id).model_copy(
                    update={"auto": False}
                )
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
            auto=False,  # Explicit selections do not enter the automatic pool.
        )
        logger.info("model %s is not in the catalog; using it with unknown price and default limits", model_id)
        self.register(spec)
        return spec

    def specs(self) -> builtins.list[ModelSpec]:
        with self._lock:
            return [*self._specs.values(), *(s for k, s in self._discovered.items() if k not in self._specs)]

    def register(self, spec: ModelSpec) -> None:
        with self._lock:
            self._discovered[spec.id] = spec

    def local_specs(self) -> builtins.list[ModelSpec]:
        return [s for s in self.specs() if s.tier == Tier.local or s.local]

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
            # Keep the hot path free of network calls. refresh_availability performs probes.
            # Once a failed probe expires, allow the endpoint to be tried again on the next refresh.
            if cached is not None and cached.ok:
                return cached
            av = Availability(ok=True, detail="unverified", checked_at=None)
        else:
            # Cloud providers check for credentials here. ProviderSettingsService.test performs the network probe.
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

    async def refresh_availability(self, providers: builtins.list[str] | None = None) -> None:
        """Refresh provider availability without blocking the event loop."""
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

    def _known_compatible(self) -> builtins.list[str]:
        if not isinstance(self._adapter_for, ProviderLister):
            return []
        return [p for p in self._adapter_for.providers() if p.startswith("openai_compatible:")]

    def discover(self, provider: str) -> builtins.list[ModelSpec]:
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

    # This method shadows the builtin in every annotation of the class body, wherever it is defined, so the
    # annotations of this class spell builtins.list.
    def list(self) -> builtins.list[tuple[ModelSpec, Availability]]:
        return [(s, self.availability(s)) for s in self.specs()]
