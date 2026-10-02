"""生成提供方设置：与 llm 的视图合并显示（``kinds: ["media"]``）。``openai`` 与 llm 共用一把密钥。"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from fireside_kernel.errors import ValidationError
from fireside_llm.models.spec import Availability
from fireside_llm.secrets import SecretsStore, mask
from fireside_llm.settings import ProviderSettingsUpdate, ProvidersView, ProviderView

from fireside_mediagen.config import ComfyUIEndpoint, MediagenConfig

if TYPE_CHECKING:
    from fireside_mediagen.gateway import MediaAdapterRegistry
    from fireside_mediagen.models.catalog import MediaModelCatalog

logger = logging.getLogger(__name__)

CLOUD = ("openai", "stability", "replicate", "elevenlabs")


class MediaProviderSettingsService:
    def __init__(
        self,
        config: MediagenConfig,
        *,
        secrets: SecretsStore,
        catalog: MediaModelCatalog,
        adapters: MediaAdapterRegistry,
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.catalog = catalog
        self.adapters = adapters

    def _view(self, name: str, kind: str, base_url: str | None, provider: str, key_name: str | None) -> ProviderView:
        key = self.secrets.get(key_name) if key_name else None
        try:
            av = self.catalog.provider_availability(provider, probe=False)
        except Exception:  # noqa: BLE001
            av = None
        return ProviderView(
            name=name,
            kind=kind,
            base_url=base_url,
            key_masked=mask(key),
            has_key=bool(key),
            key_source=self.secrets.source(key_name) if key and key_name else None,
            availability=av,
            kinds=("media",),
        )

    def get_masked(self) -> ProvidersView:
        p = self.config.providers
        views = [self._view(n, n, getattr(p, n).base_url, n, n) for n in CLOUD]
        views += [self._view(ep.name, "comfyui", ep.base_url, f"comfyui:{ep.name}", None) for ep in p.comfyui]
        return ProvidersView(providers=tuple(views))

    def put(self, update: ProviderSettingsUpdate | dict[str, Any]) -> None:
        upd = update if isinstance(update, ProviderSettingsUpdate) else ProviderSettingsUpdate.model_validate(update)
        for raw_name, pu in upd.providers.items():
            name = raw_name.partition(":")[2] if raw_name.startswith("comfyui:") else raw_name
            if name in CLOUD:
                provider = name
                if pu.base_url is not None:
                    getattr(self.config.providers, name).base_url = pu.base_url
                if pu.clear_key:
                    self.secrets.delete(name)
                elif pu.api_key:
                    self.secrets.set(name, pu.api_key)
            else:
                provider = f"comfyui:{name}"
                ep = next((e for e in self.config.providers.comfyui if e.name == name), None)
                if ep is None:
                    if not pu.base_url:
                        raise ValidationError("新的 ComfyUI 端点需要 base_url", {"provider": raw_name})
                    self.config.providers.comfyui.append(ComfyUIEndpoint(name=name, base_url=pu.base_url))
                elif pu.base_url is not None:
                    ep.base_url = pu.base_url
            self.adapters.invalidate(provider)
            self.catalog.invalidate(provider)
            logger.info("media provider settings updated: %s", provider)

    async def test(self, provider: str) -> Availability:
        """真正探测一次（网络在异步客户端上；ComfyUI 模板发现读本地文件，放线程里）。"""
        if provider not in CLOUD and provider != "test" and not provider.startswith("comfyui:"):
            provider = f"comfyui:{provider}"
        adapter = self.adapters(provider)
        if adapter is None:
            raise ValidationError(f"未配置的生成提供方：{provider}", {"provider": provider})
        av = await adapter.ping()
        if av.ok and provider.startswith("comfyui:"):
            await asyncio.to_thread(self.catalog.discover, provider)
        self.catalog.set_availability(provider, av)
        logger.info("media provider %s tested: ok=%s detail=%s", provider, av.ok, av.detail)
        return self.catalog.provider_availability(provider, probe=False)
