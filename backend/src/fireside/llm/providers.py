"""Discover model-provider plugins."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata

import httpx
from pydantic_ai.models import Model

from fireside.llm._pai import get_current_metering
from fireside.llm._providers.base import ProviderAdapter
from fireside.llm.config import LlmConfig
from fireside.llm.secrets import SecretsStore
from fireside.models.llm import ModelSpec

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class ProviderContext:
    config: LlmConfig
    secrets: SecretsStore
    transport: httpx.BaseTransport | None = None


@dataclass(frozen=True, kw_only=True)
class ProviderPlugin:
    """Registered provider metadata and model factory.

    The gateway builds each of the provider's models once and shares it with every call. A model that needs the call
    it serves, such as its purpose, context or timeout, reads it from `get_current_metering()` during the request.
    """

    name: str
    adapter_factory: Callable[[ProviderContext], ProviderAdapter]
    model_factory: Callable[[ProviderContext, ModelSpec], Model]
    requires_key: bool = True


def discover_provider_plugins() -> dict[str, ProviderPlugin]:
    plugins: dict[str, ProviderPlugin] = {}
    for ep in sorted(metadata.entry_points(group="fireside.providers"), key=lambda item: (item.name, item.value)):
        try:
            loaded = ep.load()
            plugin = loaded() if callable(loaded) and not isinstance(loaded, ProviderPlugin) else loaded
            if not isinstance(plugin, ProviderPlugin) or plugin.name != ep.name:
                raise ValueError("Entry point must return a ProviderPlugin with the registered name")
            if plugin.name in {"anthropic", "openai", "test"} or ":" in plugin.name or not plugin.name:
                raise ValueError("Provider name conflicts with a built-in or configured endpoint")
            if plugin.name in plugins:
                raise ValueError("Duplicate provider name")
            plugins[plugin.name] = plugin
            logger.info("provider plugin discovered: %s", plugin.name)
        except Exception:  # noqa: BLE001 - Keep other providers available when plugin loading fails.
            logger.exception("provider plugin could not be loaded: %s", ep.name)
    return plugins


__all__ = ["ProviderContext", "ProviderPlugin", "discover_provider_plugins", "get_current_metering"]
