"""插件机制：entry point 发现、模型目录前缀约束、适配器工厂装配。"""

from __future__ import annotations

from fireside_llm import InMemorySecretsStore
from fireside_llm.retry import default_sleep
from fireside_mediagen.config import MediagenConfig
from fireside_mediagen.providers import MediaProviderContext, MediaProviderPlugin, discover_media_provider_plugins

EXPECTED = {"dashscope", "minimax", "doubao", "ark"}


def _ctx(name: str) -> MediaProviderContext:
    return MediaProviderContext(
        config=MediagenConfig(), secrets=InMemorySecretsStore({name: "offline-key"}), sleep=default_sleep
    )


def test_entry_points_are_discovered_with_matching_names():
    plugins = discover_media_provider_plugins()
    assert EXPECTED <= set(plugins)
    for name in EXPECTED:
        plugin = plugins[name]
        assert isinstance(plugin, MediaProviderPlugin)
        assert plugin.name == name and plugin.requires_key


def test_listed_models_satisfy_plugin_naming_contract():
    plugins = discover_media_provider_plugins()
    for name in EXPECTED:
        adapter = plugins[name].adapter_factory(_ctx(name))
        assert adapter.name == name
        specs = adapter.list_models()
        assert specs, name
        for spec in specs:
            assert spec.provider == name
            assert spec.id.startswith(f"{name}:")
