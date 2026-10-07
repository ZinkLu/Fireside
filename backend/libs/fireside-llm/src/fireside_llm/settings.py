"""提供方设置（02-llm.md §3.2 ProviderSettingsService）：掩码视图、写端点与密钥、实测可用性。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import ValidationError
from pydantic import BaseModel, Field

from fireside_llm.config import CompatibleEndpoint, LlmConfig, ProviderEndpoint
from fireside_llm.models.spec import Availability
from fireside_llm.secrets import SecretsStore, mask

if TYPE_CHECKING:
    from fireside_llm.gateway import AdapterRegistry
    from fireside_llm.models.catalog import ModelCatalog

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class ProviderView:
    name: str
    kind: str  # anthropic | openai | openai_compatible | test
    base_url: str | None
    key_masked: str
    has_key: bool
    key_source: str | None  # env | file | None
    availability: Availability | None
    kinds: tuple[str, ...] = ("text",)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "base_url": self.base_url,
            "key_masked": self.key_masked,
            "has_key": self.has_key,
            "key_source": self.key_source,
            "availability": self.availability.to_dict() if self.availability else None,
            "kinds": list(self.kinds),
        }


@dataclass(frozen=True, kw_only=True)
class ProvidersView:
    providers: tuple[ProviderView, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"providers": [p.to_dict() for p in self.providers]}


class ProviderUpdate(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    clear_key: bool = False


class ProviderSettingsUpdate(BaseModel):
    """PUT /settings/providers 的载荷：``{providers: {name: {base_url?, api_key?, clear_key?}}}``。

    名字 ``openai_compatible:<n>`` 或 ``<n>``（已配置的兼容端点）可新增 / 修改兼容端点。
    """

    providers: dict[str, ProviderUpdate] = Field(default_factory=dict)


class ProviderSettingsService:
    def __init__(
        self, config: LlmConfig, *, secrets: SecretsStore, catalog: ModelCatalog, adapters: AdapterRegistry
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.catalog = catalog
        self.adapters = adapters

    def _compatible(self, name: str) -> CompatibleEndpoint | None:
        for ep in self.config.providers.compatible:
            if ep.name == name:
                return ep
        return None

    def _view(self, name: str, kind: str, base_url: str | None, provider: str) -> ProviderView:
        key = self.secrets.get(name)
        av = None
        try:
            av = self.catalog.provider_availability(provider, probe=False)
        except Exception:  # noqa: BLE001
            logger.debug("availability lookup failed for %s", provider)
        return ProviderView(
            name=name,
            kind=kind,
            base_url=base_url,
            key_masked=mask(key),
            has_key=bool(key),
            key_source=self.secrets.source(name) if key else None,
            availability=av,
        )

    def get_masked(self) -> ProvidersView:
        p = self.config.providers
        views = [
            self._view("anthropic", "anthropic", p.anthropic.base_url, "anthropic"),
            self._view("openai", "openai", p.openai.base_url, "openai"),
        ]
        for ep in p.compatible:
            views.append(self._view(ep.name, "openai_compatible", ep.base_url, f"openai_compatible:{ep.name}"))
        for name in self.adapters.plugins:
            endpoint = p.plugins.get(name)
            views.append(self._view(name, "plugin", endpoint.base_url if endpoint else None, name))
        return ProvidersView(providers=tuple(views))

    def _apply_endpoint(self, name: str, raw_name: str, update: ProviderUpdate) -> str:
        if name in ("anthropic", "openai"):
            if update.base_url is not None:
                getattr(self.config.providers, name).base_url = update.base_url
            return name
        if name in self.adapters.plugins:
            if update.base_url is not None:
                self.config.providers.plugins.setdefault(name, ProviderEndpoint()).base_url = update.base_url
            return name
        if name == "test":
            raise ValidationError("test 提供方没有可设置项", {"provider": name})
        endpoint = self._compatible(name)
        if endpoint is None:
            if not update.base_url:
                raise ValidationError("新的本地端点需要 base_url", {"provider": raw_name})
            self.config.providers.compatible.append(CompatibleEndpoint(name=name, base_url=update.base_url))
        elif update.base_url is not None:
            endpoint.base_url = update.base_url
        return f"openai_compatible:{name}"

    def put(self, update: ProviderSettingsUpdate | dict[str, Any]) -> None:
        upd = update if isinstance(update, ProviderSettingsUpdate) else ProviderSettingsUpdate.model_validate(update)
        for raw_name, provider_update in upd.providers.items():
            name = raw_name.partition(":")[2] if raw_name.startswith("openai_compatible:") else raw_name
            provider = self._apply_endpoint(name, raw_name, provider_update)
            if provider_update.clear_key:
                self.secrets.delete(name)
            elif provider_update.api_key:
                self.secrets.set(name, provider_update.api_key)
            self.adapters.invalidate(provider)
            self.catalog.invalidate(provider)
            logger.info("provider settings updated: %s", provider)

    async def test(self, provider: str) -> Availability:
        if (
            provider not in ("anthropic", "openai", "test")
            and provider not in self.adapters.plugins
            and not provider.startswith("openai_compatible:")
        ):
            provider = f"openai_compatible:{provider}"
        adapter = self.adapters(provider)
        if adapter is None:
            raise ValidationError(
                f"未配置的模型提供方：{provider}", {"provider": provider, "reason": "unknown_provider"}
            )
        av = await asyncio.to_thread(adapter.ping)
        if av.ok and provider.startswith("openai_compatible:"):
            await asyncio.to_thread(self.catalog.discover, provider)
        self.catalog.set_availability(
            provider, Availability(ok=av.ok, latency_ms=av.latency_ms, detail=av.detail, extra=av.extra)
        )
        logger.info("provider %s tested: ok=%s detail=%s latency=%s", provider, av.ok, av.detail, av.latency_ms)
        return self.catalog.provider_availability(provider, probe=False)
