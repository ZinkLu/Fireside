"""生成模型目录（18-mediagen.md §4.2）：内置 media_catalog.json + 配置覆盖 + ComfyUI 工作流发现 + 可用性缓存。"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable, Mapping
from functools import lru_cache
from importlib import resources
from typing import Any

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import ValidationError
from fireside_llm.errors import ProviderFailure
from fireside_llm.models.catalog import ProviderLister
from fireside_llm.models.spec import Availability

from fireside_mediagen.config import MediaModelOverride
from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec, PriceRule
from fireside_mediagen.purposes import Modality, Unit

logger = logging.getLogger(__name__)


def option_from_dict(d: Mapping[str, Any]) -> OptionSpec:
    values = d.get("values")
    return OptionSpec(
        kind=d.get("kind", "str"),
        values=tuple(values) if values is not None else None,
        min=d.get("min"),
        max=d.get("max"),
        default=d.get("default"),
    )


def spec_from_dict(d: Mapping[str, Any]) -> MediaModelSpec:
    price = d.get("price") or {}
    return MediaModelSpec(
        id=d["id"],
        provider=d["provider"],
        modality=Modality(d["modality"]),
        capabilities=frozenset(d.get("capabilities", ())),
        options={k: option_from_dict(v) for k, v in (d.get("options") or {}).items()},
        price=PriceRule(
            unit=Unit(price.get("unit", "image")),
            usd_micros_per_unit=price.get("usd_micros_per_unit"),
            by_option=dict(price.get("by_option") or {}),
        ),
        local=bool(d.get("local", False)),
        max_count=int(d.get("max_count", 1)),
        model_name=d.get("model_name", ""),
        meta=dict(d.get("meta") or {}),
    )


@lru_cache(maxsize=1)
def builtin_media_catalog() -> tuple[str, tuple[MediaModelSpec, ...]]:
    raw = json.loads((resources.files("fireside_mediagen.models") / "media_catalog.json").read_text(encoding="utf-8"))
    return str(raw.get("version", "unknown")), tuple(spec_from_dict(d) for d in raw["models"])


def apply_override(base: MediaModelSpec | None, model_id: str, ov: MediaModelOverride) -> MediaModelSpec:
    if base is None:
        if not ov.modality:
            raise ValidationError(f"新增生成模型需要声明 modality：{model_id}", {"model": model_id})
        base = MediaModelSpec(
            id=model_id,
            provider=ov.provider or model_id.partition(":")[0],
            modality=Modality(ov.modality),
            price=PriceRule(unit=Unit(ov.unit or "image")),
        )
    price = base.price
    if ov.unit or ov.usd_micros_per_unit is not None or ov.price_by_option is not None:
        price = PriceRule(
            unit=Unit(ov.unit) if ov.unit else price.unit,
            usd_micros_per_unit=ov.usd_micros_per_unit
            if ov.usd_micros_per_unit is not None
            else price.usd_micros_per_unit,
            by_option=ov.price_by_option if ov.price_by_option is not None else price.by_option,
        )
    options = base.options
    if ov.options is not None:
        options = {k: option_from_dict(v.model_dump()) for k, v in ov.options.items()}
    return MediaModelSpec(
        id=model_id,
        provider=ov.provider or base.provider,
        modality=Modality(ov.modality) if ov.modality else base.modality,
        capabilities=frozenset(ov.capabilities) if ov.capabilities is not None else base.capabilities,
        options=options,
        price=price,
        local=ov.local if ov.local is not None else base.local,
        max_count=ov.max_count or base.max_count,
        model_name=ov.model_name or base.model_name,
        meta=base.meta,
    )


class MediaModelCatalog:
    def __init__(
        self,
        overrides: Mapping[str, MediaModelOverride] | None = None,
        *,
        adapter_for: Callable[[str], Any],
        has_key: Callable[[str], bool],
        key_name_for: Callable[[str], str],
        clock: Clock | None = None,
        ttl_s: float = 60.0,
    ) -> None:
        self.version, specs = builtin_media_catalog()
        self._specs: dict[str, MediaModelSpec] = {s.id: s for s in specs}
        for mid, ov in (overrides or {}).items():
            self._specs[mid] = apply_override(self._specs.get(mid), mid, ov)
            logger.info("media catalog entry %s overridden by config", mid)
        self._discovered: dict[str, MediaModelSpec] = {}
        self._adapter_for = adapter_for
        self._has_key = has_key
        self._key_name_for = key_name_for
        self.clock = clock or SystemClock()
        self.ttl_s = ttl_s
        self._avail: dict[str, Availability] = {}
        self._lock = threading.RLock()
        logger.info("media catalog %s loaded with %d model(s)", self.version, len(self._specs))

    def get(self, model_id: str) -> MediaModelSpec | None:
        with self._lock:
            return self._specs.get(model_id) or self._discovered.get(model_id)

    def require(self, model_id: str) -> MediaModelSpec:
        spec = self.get(model_id)
        if spec is None:
            logger.warning("unknown media model requested: %s", model_id)
            raise ValidationError(
                f"生成模型目录里没有这个模型：{model_id}", {"reason": "unknown_model", "model": model_id}
            )
        return spec

    def specs(self, modality: Modality | None = None) -> list[MediaModelSpec]:
        with self._lock:
            allspecs = [*self._specs.values(), *(s for k, s in self._discovered.items() if k not in self._specs)]
        return [s for s in allspecs if modality is None or s.modality == modality]

    def register(self, spec: MediaModelSpec) -> None:
        with self._lock:
            self._discovered[spec.id] = spec

    # ------------------------------------------------------------ 可用性
    def _fresh(self, av: Availability | None) -> bool:
        return (
            av is not None
            and av.checked_at is not None
            and (self.clock.now() - av.checked_at).total_seconds() < self.ttl_s
        )

    def set_availability(self, provider: str, av: Availability) -> None:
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
        elif provider.startswith("comfyui:"):
            # 热路径不打网络（同步路由在事件循环里跑）：没探测过就按"未验证、可用"处理；
            # 真正的探测在 ``refresh_availability()`` / ``settings.test()``（异步）。
            if cached is not None:
                return cached
            if not probe:
                return Availability(ok=False, detail="unverified")
            av = Availability(ok=True, detail="unverified", checked_at=None)
        else:
            av = (
                Availability(ok=True, detail="unverified", checked_at=now)
                if self._has_key(self._key_name_for(provider))
                else Availability(ok=False, detail="missing_key", checked_at=now)
            )
        if cached is None or cached.ok != av.ok:
            logger.info("media provider %s availability: ok=%s detail=%s", provider, av.ok, av.detail)
        with self._lock:
            self._avail[provider] = av
        return av

    def availability(self, spec: MediaModelSpec) -> Availability:
        return self.provider_availability(spec.provider)

    def discover(self, provider: str) -> list[MediaModelSpec]:
        adapter = self._adapter_for(provider)
        if adapter is None:
            return list[MediaModelSpec]()
        try:
            specs = adapter.list_models()
        except ProviderFailure as exc:
            logger.warning("media model discovery failed for %s: %s", provider, exc)
            self.set_availability(provider, Availability(ok=False, detail="unreachable"))
            return list[MediaModelSpec]()
        with self._lock:
            for s in specs:
                self._discovered[s.id] = s
        logger.info("discovered %d media model(s) on %s", len(specs), provider)
        return specs

    async def refresh_availability(self, providers: list[str] | None = None) -> None:
        """清缓存；对 ComfyUI 端点重新发现模板（文件 IO 在线程里）并异步探测。

        启动时与 ``/settings/models/refresh`` 调用。
        """
        self.invalidate()
        listed = self._adapter_for.providers() if isinstance(self._adapter_for, ProviderLister) else list[str]()
        names: list[str] = providers or sorted({s.provider for s in self.specs()} | set(listed))
        logger.info("refreshing media provider availability for %d provider(s)", len(names))
        for p in names:
            if p.startswith("comfyui:"):
                await asyncio.to_thread(self.discover, p)
                adapter = self._adapter_for(p)
                if adapter is not None:
                    av = await adapter.ping()
                    self.set_availability(p, av)
                    logger.info("media provider %s probed: ok=%s detail=%s", p, av.ok, av.detail)
                    continue
            self.provider_availability(p)

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    def list(self, modality: Modality | None = None) -> list[tuple[MediaModelSpec, Availability]]:
        return [(s, self.availability(s)) for s in self.specs(modality)]
