"""Settings integration uses a temporary home, fake keys, and stubbed network probes."""

from unittest.mock import AsyncMock

import pytest
from fireside_llm.models.spec import Availability

API = "/api/v1/settings/providers"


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
