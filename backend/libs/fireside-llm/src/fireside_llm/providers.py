"""第三方提供方协议：fireside.providers 入口返回 ProviderPlugin（或无参数工厂）。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata
from typing import TYPE_CHECKING

import httpx
from pydantic_ai.models import Model

from fireside_llm._providers.base import ProviderAdapter
from fireside_llm.config import LlmConfig
from fireside_llm.models.spec import ModelSpec
from fireside_llm.secrets import SecretsStore

if TYPE_CHECKING:
    from fireside_llm._pai import Metering

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class ProviderContext:
    config: LlmConfig
    secrets: SecretsStore
    transport: httpx.BaseTransport | None = None


@dataclass(frozen=True, kw_only=True)
class ProviderPlugin:
    """模型工厂必须返回 pydantic-ai Model；网关的计量、限流与账本仍包裹每次请求。

    工厂拥有的异步客户端可通过 metering._closers 注册收尾。adapter.list_models 只读目录，
    不做付费补全；密钥名与 name 一致，离线提供方可用 local=True 的 ModelSpec。
    """

    name: str
    adapter_factory: Callable[[ProviderContext], ProviderAdapter]
    model_factory: Callable[[ProviderContext, ModelSpec, Metering], Model]
    requires_key: bool = True


def discover_provider_plugins() -> dict[str, ProviderPlugin]:
    plugins: dict[str, ProviderPlugin] = {}
    for ep in sorted(metadata.entry_points(group="fireside.providers"), key=lambda item: (item.name, item.value)):
        try:
            loaded = ep.load()
            plugin = loaded() if callable(loaded) and not isinstance(loaded, ProviderPlugin) else loaded
            if not isinstance(plugin, ProviderPlugin) or plugin.name != ep.name:
                raise ValueError("入口必须返回同名 ProviderPlugin")
            if plugin.name in {"anthropic", "openai", "test"} or ":" in plugin.name or not plugin.name:
                raise ValueError("提供方名称与内建或配置端点冲突")
            if plugin.name in plugins:
                raise ValueError("提供方名称重复")
            plugins[plugin.name] = plugin
            logger.info("provider plugin discovered: %s", plugin.name)
        except Exception:  # noqa: BLE001 - 一个损坏插件不阻止其余提供方启动
            logger.exception("provider plugin could not be loaded: %s", ep.name)
    return plugins
