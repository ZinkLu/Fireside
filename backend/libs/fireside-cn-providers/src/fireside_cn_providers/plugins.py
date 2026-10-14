"""``fireside.media_providers`` entry point 工厂。

端点覆盖走 ``mediagen.providers.plugins.<name>``（``ProviderEndpoint``）；密钥统一走 ``SecretsStore``：
厂商专属环境变量已在 ``fireside_llm.secrets.ENV_ALIASES`` 登记（``DASHSCOPE_API_KEY`` /
``MINIMAX_API_KEY`` / ``ARK_API_KEY``；doubao 用通用 ``FIRESIDE_PROVIDER_DOUBAO_KEY``），
其次 ``$FIRESIDE_HOME/secrets.yaml`` 的 ``providers:<name>``。
"""

from __future__ import annotations

from fireside_llm.config import ProviderEndpoint
from fireside_mediagen.providers import KeyFn, MediaAdapter, MediaProviderContext, MediaProviderPlugin

from fireside_cn_providers.ark import ArkAdapter
from fireside_cn_providers.dashscope import DashScopeAdapter
from fireside_cn_providers.doubao import DoubaoTTSAdapter
from fireside_cn_providers.minimax import MiniMaxAdapter


def _endpoint(ctx: MediaProviderContext, name: str) -> ProviderEndpoint:
    return ctx.config.providers.plugins.get(name) or ProviderEndpoint()


def _key_fn(ctx: MediaProviderContext, name: str) -> KeyFn:
    return lambda: ctx.secrets.get(name)


def dashscope_plugin() -> MediaProviderPlugin:
    def adapter_factory(ctx: MediaProviderContext) -> MediaAdapter:
        return DashScopeAdapter(_endpoint(ctx, "dashscope"), _key_fn(ctx, "dashscope"), transport=ctx.transport)

    return MediaProviderPlugin(name="dashscope", adapter_factory=adapter_factory)


def minimax_plugin() -> MediaProviderPlugin:
    def adapter_factory(ctx: MediaProviderContext) -> MediaAdapter:
        return MiniMaxAdapter(_endpoint(ctx, "minimax"), _key_fn(ctx, "minimax"), transport=ctx.transport)

    return MediaProviderPlugin(name="minimax", adapter_factory=adapter_factory)


def doubao_plugin() -> MediaProviderPlugin:
    def adapter_factory(ctx: MediaProviderContext) -> MediaAdapter:
        return DoubaoTTSAdapter(_endpoint(ctx, "doubao"), _key_fn(ctx, "doubao"), transport=ctx.transport)

    return MediaProviderPlugin(name="doubao", adapter_factory=adapter_factory)


def ark_plugin() -> MediaProviderPlugin:
    def adapter_factory(ctx: MediaProviderContext) -> MediaAdapter:
        return ArkAdapter(_endpoint(ctx, "ark"), _key_fn(ctx, "ark"), transport=ctx.transport)

    return MediaProviderPlugin(name="ark", adapter_factory=adapter_factory)
