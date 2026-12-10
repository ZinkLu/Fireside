"""Build a selectable catalog exclusively from explicit YAML entries."""

from __future__ import annotations

import asyncio
import builtins
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llmkit.errors import ProviderFailure
from fireside_llmkit.models_dev import MODELS_DEV_URL, SOURCE_NAME, ModelsDevData, text_model

from fireside.llm.config import TEST_MODEL_ID, LlmConfig, ModelConfig, ProviderConfig
from fireside.llm.models.models_dev import (
    BUILTIN_SOURCES,
    ModelsDevStore,
    bundled_snapshot,
    match_sources,
    to_spec,
)
from fireside.models.llm import Availability, ModelSpec, Tier

logger = logging.getLogger(__name__)

AdapterLookup = Callable[[str], Any]


@dataclass(frozen=True, kw_only=True)
class ModelsDevStatus:
    """Provenance and age of the external metadata catalog."""

    origin: str
    fetched_at: datetime | None
    url: str
    models: int


class ModelCatalog:
    def __init__(
        self,
        config: LlmConfig,
        *,
        adapter_for: AdapterLookup,
        has_key: Callable[[str], bool],
        clock: Clock | None = None,
        ttl_s: float = 60.0,
        models_dev: ModelsDevStore | None = None,
    ) -> None:
        self.config = config
        self._store = models_dev
        self._cache_checked = models_dev is None
        self._dev: ModelsDevData = bundled_snapshot()
        self._adapter_for = adapter_for
        self._has_key = has_key
        self.clock = clock or SystemClock()
        self.ttl_s = ttl_s
        self._avail: dict[str, Availability] = {}
        self._lock = threading.RLock()
        self._specs = self._build_specs()
        logger.info("model catalog loaded with %d explicitly configured model(s)", len(self._specs))

    def _test_selected(self) -> bool:
        if self.config.test_mode or any(entry.provider == "test" for entry in self.config.models.values()):
            return True
        references = [
            self.config.model,
            self.config.slots.default,
            self.config.slots.cheap,
            *self.config.purposes.values(),
        ]
        return TEST_MODEL_ID in references

    @staticmethod
    def _test_spec() -> ModelSpec:
        return ModelSpec(
            id=TEST_MODEL_ID,
            provider="test",
            tier=Tier.standard,
            context_window=200_000,
            price_in=0,
            price_out=0,
            capabilities=frozenset({"tools", "json_schema", "streaming"}),
            max_output_tokens=8192,
            auto=False,
        )

    def _dev_spec(self, model_id: str, provider_key: str, provider: ProviderConfig) -> ModelSpec | None:
        model = self.config.models[model_id]
        if provider.kind in ("anthropic", "openai"):
            source = self._dev.providers.get(BUILTIN_SOURCES[provider.kind])
            if source is not None:
                dev_model = source.models.get(model.model)
                if dev_model is not None and text_model(dev_model):
                    return to_spec(
                        dev_model, model_id=model_id, provider=provider.adapter_name(provider_key), source=source.id
                    )
            return None
        if provider.kind != "openai_compatible":
            return None
        for source in match_sources(self._dev, endpoint_name=provider_key, base_url=provider.base_url or ""):
            dev_model = source.models.get(model.model)
            if dev_model is not None and text_model(dev_model):
                return to_spec(
                    dev_model, model_id=model_id, provider=provider.adapter_name(provider_key), source=source.id
                )
        return None

    def _configured_spec(self, model_id: str, entry: ModelConfig) -> ModelSpec:
        if entry.provider == "test":
            provider = ProviderConfig(kind="plugin")
            dev = None
            provider_name = "test"
            local = False
        else:
            provider = self.config.providers[entry.provider]
            dev = self._dev_spec(model_id, entry.provider, provider)
            provider_name = provider.adapter_name(entry.provider)
            local = provider.is_local(entry.provider)
        local = entry.local if entry.local is not None else local
        capabilities = set(dev.capabilities if dev is not None else {"streaming"})
        if entry.tools is not None:
            capabilities.difference_update({"tools"})
            if entry.tools:
                capabilities.add("tools")
        if entry.json_schema is not None:
            capabilities.difference_update({"json_schema"})
            if entry.json_schema:
                capabilities.add("json_schema")
        capabilities.add("streaming")
        return ModelSpec(
            id=model_id,
            provider=provider_name,
            tier=entry.tier or (Tier.local if local else Tier.standard),
            context_window=entry.context_window or (dev.context_window if dev is not None else 128_000),
            price_in=0
            if local
            else (entry.price_in if entry.price_in is not None else (dev.price_in if dev else None)),
            price_out=0
            if local
            else (entry.price_out if entry.price_out is not None else (dev.price_out if dev else None)),
            capabilities=frozenset(capabilities),
            max_output_tokens=entry.max_output_tokens or (dev.max_output_tokens if dev is not None else 4096),
            model_name=entry.model,
            local=local,
            auto=False,
            info=dev.info if dev is not None else None,
            thinking=entry.thinking,
            prompt_cache=entry.prompt_cache,
        )

    def _build_specs(self) -> dict[str, ModelSpec]:
        specs = {model_id: self._configured_spec(model_id, entry) for model_id, entry in self.config.models.items()}
        if self._test_selected() and TEST_MODEL_ID not in specs:
            specs[TEST_MODEL_ID] = self._test_spec()
        return specs

    def models_dev_status(self) -> ModelsDevStatus:
        with self._lock:
            return ModelsDevStatus(
                origin=self._dev.origin,
                fetched_at=self._dev.fetched_at,
                url=self._store.url if self._store else MODELS_DEV_URL,
                models=len(self._specs),
            )

    def _apply_models_dev(self, data: ModelsDevData) -> None:
        with self._lock:
            self._dev = data
            self._specs = self._build_specs()
        logger.info("models.dev %s metadata applied to %d declared model(s)", data.origin, len(self._specs))

    async def load_models_dev_cache(self) -> None:
        if self._cache_checked or self._store is None:
            return
        self._cache_checked = True
        data = await asyncio.to_thread(self._store.load)
        if data.origin == "cache":
            self._apply_models_dev(data)

    async def refresh_models_dev(self) -> ModelsDevStatus:
        """Refresh metadata only; _build_specs still admits declared model IDs alone."""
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

    def get(self, model_id: str) -> ModelSpec | None:
        with self._lock:
            return self._specs.get(model_id)

    def require(self, model_id: str) -> ModelSpec:
        spec = self.get(model_id)
        if spec is None:
            logger.warning("unknown configured model requested: %s", model_id)
            raise ValidationError(
                f"Unknown configured model: {model_id}. "
                "Declare the provider and model in llm.providers and llm.models.",
                {"reason": "unknown_model", "model": model_id, "key": f"llm.models.{model_id}"},
            )
        return spec

    def specs(self) -> builtins.list[ModelSpec]:
        with self._lock:
            return list(self._specs.values())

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
        now = self.clock.now()
        adapter = self._adapter_for(provider)
        if adapter is None:
            av = Availability(ok=False, detail="unknown_provider", checked_at=now)
        elif provider == "test":
            av = Availability(ok=True, latency_ms=0, detail="ok", checked_at=now)
        elif provider.startswith("openai_compatible:"):
            if cached is not None and cached.ok:
                return cached
            av = Availability(ok=True, detail="unverified", checked_at=None)
        else:
            av = (
                Availability(ok=True, detail="unverified", checked_at=now)
                if self._has_key(provider)
                else Availability(ok=False, detail="missing_key", checked_at=now)
            )
        with self._lock:
            self._avail[provider] = av
        return av

    def availability(self, spec: ModelSpec) -> Availability:
        return self.provider_availability(spec.provider)

    async def refresh_availability(self, providers: builtins.list[str] | None = None) -> None:
        """Probe declared providers only; never discover or register model IDs."""
        await self.load_models_dev_cache()
        self.invalidate()
        for provider in providers or sorted({spec.provider for spec in self.specs()}):
            if provider.startswith("openai_compatible:"):
                adapter = self._adapter_for(provider)
                if adapter is not None:
                    av = await asyncio.to_thread(adapter.ping)
                    self.set_availability(
                        provider, Availability(ok=av.ok, latency_ms=av.latency_ms, detail=av.detail, extra=av.extra)
                    )
                    continue
            self.provider_availability(provider)

    def list(self) -> builtins.list[tuple[ModelSpec, Availability]]:
        return [(spec, self.availability(spec)) for spec in self.specs()]
