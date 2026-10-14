"""Settings integration uses a temporary home, fake keys, and stubbed network probes."""

from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from fireside_llm.models.spec import Availability
from fireside_server import create_app, load_settings

API = "/api/v1/settings/providers"
OPENROUTER_URL = "https://openrouter.ai/api/v1"


@pytest.fixture(autouse=True)
def isolated_openrouter_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("FIRESIDE_PROVIDER_OPENROUTER_KEY", raising=False)


@pytest.mark.parametrize("modality", [None, "image", "audio"])
def test_media_model_catalog_is_not_interpreted_as_an_asset_id(client, modality):
    params = {"modality": modality} if modality is not None else {}
    response = client.get("/api/v1/media/models", params=params)

    assert response.status_code == 200
    models = response.json()
    expected_ids = {spec.id for spec, _ in client.container.media_gateway.catalog.list(modality)}
    assert expected_ids
    assert {model["id"] for model in models} == expected_ids
    if modality is not None:
        assert all(model["modality"] == modality for model in models)


def test_provider_update_persists_secret_and_returns_only_mask(client):
    secret = "test-only-provider-secret-123456"
    response = client.put(API, json={"providers": [{"name": "openai", "api_key": secret, "kinds": ["text", "media"]}]})
    assert response.status_code == 200
    provider = next(p for p in response.json()["providers"] if p["name"] == "openai")
    assert provider["has_key"] is True
    assert provider["key_masked"]
    assert secret not in response.text
    assert client.container.gateway.settings.secrets.get("openai") == secret
    assert client.container.media_gateway.settings.secrets.get("openai") == secret


def test_local_text_provider_does_not_also_create_comfyui(client):
    response = client.put(API, json={"providers": [{"name": "writing-desk", "base_url": "http://127.0.0.1:11434/v1"}]})
    assert response.status_code == 200
    provider = next(p for p in response.json()["providers"] if p["name"] == "writing-desk")
    assert provider["kinds"] == ["text"]
    assert provider["base_url"] == "http://127.0.0.1:11434/v1"
    assert not any(ep.name == "writing-desk" for ep in client.container.config.mediagen.providers.comfyui)


def test_local_media_provider_updates_the_media_gateway(client):
    response = client.put(
        API, json={"providers": [{"name": "drawing-desk", "base_url": "http://127.0.0.1:8188", "kinds": ["media"]}]}
    )
    assert response.status_code == 200
    provider = next(p for p in response.json()["providers"] if p["name"] == "drawing-desk")
    assert provider["kind"] == "comfyui"
    assert provider["kinds"] == ["media"]


def test_invalid_provider_update_is_not_reported_as_success(client):
    response = client.put(API, json={"providers": [{"name": "new-provider", "kinds": ["text"]}]})
    assert response.status_code == 400
    assert response.json()["code"] == "E_VALIDATION"


def test_invalid_secret_is_not_echoed_in_validation_response(client):
    response = client.put(API, json={"providers": [{"name": "openai", "api_key": {"secret": "never-echo-this"}}]})
    assert response.status_code == 400
    assert "never-echo-this" not in response.text


def test_provider_probe_is_awaited_and_reports_available_modality(client, monkeypatch):
    text_probe = AsyncMock(return_value=Availability(ok=True, latency_ms=12))
    media_probe = AsyncMock(return_value=Availability(ok=False, detail="missing_key"))
    monkeypatch.setattr(client.container.gateway.settings, "test", text_probe)
    monkeypatch.setattr(client.container.media_gateway.settings, "test", media_probe)
    response = client.post(f"{API}/openai/test")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["latency_ms"] == 12
    assert response.json()["kinds_tested"] == ["text", "media"]
    assert response.json()["results"]["text"]["ok"] is True
    assert response.json()["results"]["media"]["ok"] is False
    text_probe.assert_awaited_once_with("openai")
    media_probe.assert_awaited_once_with("openai")


def test_provider_probe_failure_is_reported(client, monkeypatch):
    monkeypatch.setattr(
        client.container.gateway.settings, "test", AsyncMock(return_value=Availability(ok=False, detail="unreachable"))
    )
    monkeypatch.setattr(
        client.container.media_gateway.settings,
        "test",
        AsyncMock(return_value=Availability(ok=False, detail="unreachable")),
    )
    response = client.post(f"{API}/openai/test")
    assert response.status_code == 503
    assert response.json()["code"] == "E_PROVIDER_UNAVAILABLE"


def test_builtin_openrouter_media_provider_is_visible_without_creating_text_provider(client):
    response = client.get(API)
    assert response.status_code == 200
    providers = [provider for provider in response.json()["providers"] if provider["name"] == "openrouter"]
    assert len(providers) == 1
    assert providers[0]["kinds"] == ["media"]
    assert providers[0]["kind"] == "openrouter"
    assert providers[0]["base_url"] == OPENROUTER_URL
    assert providers[0]["has_key"] is False
    assert not any(endpoint.name == "openrouter" for endpoint in client.container.config.llm.providers.compatible)


def test_same_endpoint_openrouter_merges_modalities_and_default_update_reaches_both(client):
    response = client.put(
        API, json={"providers": [{"name": "openrouter", "kinds": ["text"], "base_url": OPENROUTER_URL}]}
    )
    assert response.status_code == 200
    providers = [provider for provider in response.json()["providers"] if provider["name"] == "openrouter"]
    assert len(providers) == 1
    assert providers[0]["kinds"] == ["text", "media"]
    assert providers[0]["kind"] == "openrouter"  # A cloud key must not be described as optional/local.
    endpoint = "https://router-proxy.example/api/v1"
    response = client.put(API, json={"providers": [{"name": "openrouter", "base_url": endpoint}]})
    assert response.status_code == 200
    assert (
        next(ep for ep in client.container.config.llm.providers.compatible if ep.name == "openrouter").base_url
        == endpoint
    )
    assert client.container.config.mediagen.providers.openrouter.base_url == endpoint
    assert not any(ep.name == "openrouter" for ep in client.container.config.mediagen.providers.comfyui)


@pytest.mark.parametrize("text_url", [OPENROUTER_URL, "https://text-router.example/api/v1"])
def test_openrouter_key_and_independent_endpoints_survive_a_real_server_restart(tmp_path, monkeypatch, text_url):
    home = tmp_path / "openrouter-restart"
    overrides = {"model": "test", "memory": {"prewarm": False}}
    fake_key = "test-only-openrouter-secret-123456"
    app = create_app(load_settings([], home=home, overrides=overrides))
    with TestClient(app) as first:
        response = first.put(API, json={"providers": [{"name": "openrouter", "kinds": ["text"], "base_url": text_url}]})
        assert response.status_code == 200
        text_settings = app.state.container.gateway.settings
        refresh_text_adapter = Mock(wraps=text_settings.adapters.invalidate)
        monkeypatch.setattr(text_settings.adapters, "invalidate", refresh_text_adapter)
        response = first.put(
            API,
            json={
                "providers": [
                    {"name": "openrouter", "kinds": ["media"], "base_url": OPENROUTER_URL, "api_key": fake_key}
                ]
            },
        )
        assert response.status_code == 200
        refresh_text_adapter.assert_called_once_with("openai_compatible:openrouter")
        assert fake_key not in response.text
        assert fake_key not in (home / "provider-settings.yaml").read_text()
    restored = create_app(load_settings([], home=home, overrides=overrides))
    with TestClient(restored) as second:
        response = second.get(API)
        assert response.status_code == 200
        assert fake_key not in response.text
        providers = [provider for provider in response.json()["providers"] if provider["name"] == "openrouter"]
        assert all(
            provider["has_key"] and provider["key_masked"] and provider["key_source"] == "file"
            for provider in providers
        )
        if text_url == OPENROUTER_URL:
            assert len(providers) == 1
            assert providers[0]["kinds"] == ["text", "media"]
        else:
            assert len(providers) == 2
            assert next(provider for provider in providers if provider["kinds"] == ["text"])["base_url"] == text_url
            assert (
                next(provider for provider in providers if provider["kinds"] == ["media"])["base_url"] == OPENROUTER_URL
            )
        container = restored.state.container
        assert (
            next(ep for ep in container.config.llm.providers.compatible if ep.name == "openrouter").base_url == text_url
        )
        assert container.config.mediagen.providers.openrouter.base_url == OPENROUTER_URL
        assert container.gateway.settings.secrets.get("openrouter") == fake_key
        assert container.media_gateway.settings.secrets.get("openrouter") == fake_key
        assert not any(ep.name == "openrouter" for ep in container.config.mediagen.providers.comfyui)


@pytest.mark.parametrize("kind", ["text", "media"])
def test_same_name_provider_probe_only_uses_the_selected_modality(client, monkeypatch, kind):
    text_probe = AsyncMock(return_value=Availability(ok=True, latency_ms=10))
    media_probe = AsyncMock(return_value=Availability(ok=False, detail="missing_key"))
    monkeypatch.setattr(client.container.gateway.settings, "test", text_probe)
    monkeypatch.setattr(client.container.media_gateway.settings, "test", media_probe)
    response = client.post(f"{API}/openrouter/test", params={"kind": kind})
    if kind == "text":
        assert response.status_code == 200
        assert response.json()["kinds_tested"] == ["text"]
        assert set(response.json()["results"]) == {"text"}
        text_probe.assert_awaited_once_with("openrouter")
        media_probe.assert_not_awaited()
    else:
        assert response.status_code == 503
        assert response.json()["code"] == "E_PROVIDER_UNAVAILABLE"
        media_probe.assert_awaited_once_with("openrouter")
        text_probe.assert_not_awaited()


CN_PLUGINS = ("dashscope", "minimax", "doubao", "ark")
CN_ENV_VARS = ("DASHSCOPE_API_KEY", "MINIMAX_API_KEY", "ARK_API_KEY", "FIRESIDE_PROVIDER_DOUBAO_KEY")


@pytest.fixture()
def clean_cn_env(monkeypatch):
    for var in CN_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def test_cn_plugin_providers_are_listed_as_media_plugins(client, clean_cn_env):
    response = client.get(API)
    assert response.status_code == 200
    providers = {p["name"]: p for p in response.json()["providers"]}
    for name in CN_PLUGINS:
        assert name in providers, name
        provider = providers[name]
        assert provider["kind"] == "plugin" and provider["kinds"] == ["media"]
        assert provider["has_key"] is False
        assert provider["availability"]["detail"] == "missing_key"


def test_cn_plugin_models_are_in_media_catalog(client, clean_cn_env):
    response = client.get("/api/v1/media/models")
    assert response.status_code == 200
    models = {m["id"]: m for m in response.json()}
    for model_id in (
        "dashscope:qwen3-tts-flash",
        "dashscope:qwen-image-2.0-pro",
        "minimax:speech-2.8-hd",
        "minimax:image-01",
        "doubao:seed-tts-2.0",
        "ark:doubao-seedream-4-0-250828",
    ):
        assert model_id in models, model_id
    assert models["dashscope:qwen3-tts-flash"]["provider"] == "dashscope"
    assert models["ark:doubao-seedream-4-0-250828"]["modality"] == "image"
    # 无 key 时目录里可见但标记 missing_key
    assert models["doubao:seed-tts-2.0"]["availability"]["detail"] == "missing_key"


def test_cn_plugin_key_update_roundtrip_via_settings_api(client, clean_cn_env):
    secret = "test-only-dashscope-secret-123456"
    # 不带 kinds：提供方已在 GET 里登记为 media，按既有 kinds 分发
    response = client.put(API, json={"providers": [{"name": "dashscope", "api_key": secret}]})
    assert response.status_code == 200
    provider = next(p for p in response.json()["providers"] if p["name"] == "dashscope")
    assert provider["has_key"] is True and provider["key_masked"] and provider["kinds"] == ["media"]
    assert secret not in response.text
    assert client.container.media_gateway.settings.secrets.get("dashscope") == secret
    assert client.container.gateway.settings.secrets.get("dashscope") == secret  # 同一个 SecretsStore


def test_cn_plugin_test_endpoint_pings_adapter(client, clean_cn_env):
    # 无 key：ping 不发 HTTP，直接 missing_key → 503
    response = client.post(f"{API}/doubao/test", params={"kind": "media"})
    assert response.status_code == 503
    assert response.json()["code"] == "E_PROVIDER_UNAVAILABLE"
    # 有 key：插件适配器的 ping 是「有 key 即 unverified」，仍不打网络
    client.put(API, json={"providers": [{"name": "doubao", "api_key": "test-only-doubao-secret-123456"}]})
    response = client.post(f"{API}/doubao/test", params={"kind": "media"})
    assert response.status_code == 200
    assert response.json()["ok"] is True and response.json()["detail"] == "unverified"
    assert response.json()["kinds_tested"] == ["media"]
