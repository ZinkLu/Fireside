"""fireside.media_providers 入口返回 MediaProviderPlugin（或无参数工厂）。

本模块是插件作者面对的公共面：适配器协议与工具（``MediaAdapter`` / ``AdapterOutput`` / ``KeyFn`` /
``sniff_mime`` / ``aguarded`` / ``make_async_client`` 等）从这里再导出，插件包无需触碰包内私有的
``_providers``。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata

import httpx
from fireside_llm.retry import Sleep
from fireside_llm.secrets import SecretsStore

from fireside_mediagen._providers.base import (
    AdapterOutput,
    KeyFn,
    MediaAdapter,
    MediaGenerationCancelled,
    MediaResponseRejected,
    ProgressFn,
    emit,
    sniff_mime,
)
from fireside_mediagen._providers.http import aguarded, make_async_client
from fireside_mediagen.config import MediagenConfig

__all__ = [
    "AdapterOutput",
    "KeyFn",
    "MediaAdapter",
    "MediaGenerationCancelled",
    "MediaProviderContext",
    "MediaProviderPlugin",
    "MediaResponseRejected",
    "ProgressFn",
    "aguarded",
    "discover_media_provider_plugins",
    "emit",
    "make_async_client",
    "sniff_mime",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class MediaProviderContext:
    config: MediagenConfig
    secrets: SecretsStore
    sleep: Sleep
    transport: httpx.AsyncBaseTransport | None = None


@dataclass(frozen=True, kw_only=True)
class MediaProviderPlugin:
    name: str
    adapter_factory: Callable[[MediaProviderContext], MediaAdapter]
    requires_key: bool = True


def discover_media_provider_plugins() -> dict[str, MediaProviderPlugin]:
    plugins: dict[str, MediaProviderPlugin] = {}
    entries = metadata.entry_points(group="fireside.media_providers")
    for ep in sorted(entries, key=lambda item: (item.name, item.value)):
        try:
            loaded = ep.load()
            plugin = loaded() if callable(loaded) and not isinstance(loaded, MediaProviderPlugin) else loaded
            if not isinstance(plugin, MediaProviderPlugin) or plugin.name != ep.name:
                raise ValueError("入口必须返回同名 MediaProviderPlugin")
            if (
                plugin.name in {"test", "openai", "openrouter", "stability", "replicate", "elevenlabs"}
                or ":" in plugin.name
            ):
                raise ValueError("提供方名称与内建或配置端点冲突")
            if not plugin.name or plugin.name in plugins:
                raise ValueError("提供方名称为空或重复")
            plugins[plugin.name] = plugin
            logger.info("media provider plugin discovered: %s", plugin.name)
        except Exception:  # noqa: BLE001 - 插件失效不影响内建提供方
            logger.exception("media provider plugin could not be loaded: %s", ep.name)
    return plugins
