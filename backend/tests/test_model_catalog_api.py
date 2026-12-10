"""The read-only runtime model view is a projection of explicit YAML entries."""

from fastapi.testclient import TestClient

from fireside.bootstrap.config import load_settings
from fireside.server.app import create_app


def test_models_carry_metadata_but_no_discovered_or_automatic_entries(tmp_path):
    config = load_settings(
        [],
        home=tmp_path,
        overrides={
            "llm": {
                "providers": {"anthropic": {"kind": "anthropic"}, "openai": {"kind": "openai"}},
                "models": {
                    "anthropic:claude-sonnet-5-5": {
                        "provider": "anthropic",
                        "model": "claude-sonnet-5-5",
                    },
                    "openai:gpt-6-luna": {"provider": "openai", "model": "gpt-6-luna"},
                },
                "slots": {"default": "anthropic:claude-sonnet-5-5", "cheap": "openai:gpt-6-luna"},
            }
        },
    )
    with TestClient(create_app(config), base_url="http://localhost") as client:
        response = client.get("/api/v1/models")
        assert response.status_code == 200
        models = response.json()
        assert {m["id"] for m in models} == {"anthropic:claude-sonnet-5-5", "openai:gpt-6-luna"}
        assert all(m["auto"] is False for m in models)
        sonnet = next(m for m in models if m["id"] == "anthropic:claude-sonnet-5-5")
        assert sonnet["tier"] == "standard" and sonnet["price_in"] > 0
        assert sonnet["info"]["name"] and sonnet["info"]["release_date"]
        assert "tools" in sonnet["capabilities"]


def test_offline_registry_exposes_only_the_offline_entry(client):
    response = client.get("/api/v1/models")
    assert [m["id"] for m in response.json()] == ["test:default"]
    assert response.json()[0]["info"] is None
