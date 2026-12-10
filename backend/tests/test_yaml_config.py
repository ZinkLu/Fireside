"""YAML-only operational configuration and the deleted Settings API."""

from pathlib import Path

import pytest
from fireside_kernel.errors import ValidationError

from fireside.bootstrap.config import load_settings

API = "/api/v1"
EXAMPLE = Path(__file__).parents[1] / "config.example.yaml"


def test_annotated_example_supports_multiple_providers_models_roles_and_purposes(tmp_path):
    config = load_settings([EXAMPLE], home=tmp_path)
    assert set(config.llm.providers) == {"anthropic", "openai", "local"}
    assert len(config.llm.models) == 5
    assert config.llm.slots.default == "anthropic:claude-sonnet-5-5"
    assert config.llm.slots.cheap == "openai:gpt-6-luna"
    assert config.llm.purposes["channel_judge"] == "openai:gpt-6-luna"
    assert config.agents.roles["gm"].model == "anthropic:claude-sonnet-5-5"
    assert config.agents.roles["player"].compact_trigger_tokens == 100_000
    assert config.llm.providers["local"].base_url == "http://127.0.0.1:11434/v1"
    assert config.llm.models["openai:gpt-6.1-sol"].thinking is False
    assert config.llm.models["openai:gpt-6.1-sol"].prompt_cache is True


def test_real_execution_requires_an_explicit_default(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    with pytest.raises(ValidationError) as caught:
        load_settings([], home=tmp_path)
    assert "llm.slots.default" in str(caught.value.details)


@pytest.mark.parametrize(
    ("yaml", "path"),
    [
        (
            "llm:\n  slots: {default: openai:gpt-6.1-sol}\n  models:\n    openai:gpt-6.1-sol:\n      provider: missing\n      model: gpt-6.1-sol\n",
            "llm.models.openai:gpt-6.1-sol.provider",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    wrong:\n      provider: openai\n      model: gpt-6.1-sol\n  slots: {default: wrong}\n",
            "llm.models.wrong",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:typo}\n",
            "llm.slots.default",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol, cheap: openai:typo}\n",
            "llm.slots.cheap",
        ),
        (
            "llm:\n  model: openai:typo\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol}\n",
            "llm.model",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol}\n  purposes: {gm_turn: openai:typo}\n",
            "llm.purposes.gm_turn",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol}\nagents:\n  roles:\n    gm: {model: openai:typo}\n",
            "agents.roles.gm.model",
        ),
    ],
)
def test_unknown_references_fail_at_load_with_the_configuration_path(tmp_path, yaml, path):
    source = tmp_path / "config.yaml"
    source.write_text(yaml, encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    assert path in str(caught.value.details)


@pytest.mark.parametrize("entry", ["{model: gpt-6.1-sol}", "{provider: openai}"])
def test_incomplete_model_entry_fails_at_its_required_field(tmp_path, entry):
    source = tmp_path / "config.yaml"
    source.write_text(
        "llm:\n  providers: {openai: {kind: openai}}\n"
        f"  models:\n    openai:gpt-6.1-sol: {entry}\n"
        "  slots: {default: openai:gpt-6.1-sol}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    detail = str(caught.value.details)
    assert "Field required" in detail and "llm.models.openai:gpt-6.1-sol" in detail


def test_incomplete_compatible_provider_fails_before_gateway_construction(tmp_path):
    source = tmp_path / "config.yaml"
    source.write_text(
        "llm:\n  providers:\n    local: {kind: openai_compatible}\n"
        "  models:\n    local:qwen: {provider: local, model: qwen}\n"
        "  slots: {default: local:qwen}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    assert "base_url is required" in str(caught.value.details)


def test_legacy_provider_settings_file_is_not_a_configuration_source(tmp_path):
    (tmp_path / "provider-settings.yaml").write_text(
        "llm:\n  providers:\n    openai:\n      base_url: https://old.invalid/v1\n", encoding="utf-8"
    )
    config = load_settings([], home=tmp_path, overrides={"model": "test"})
    assert config.llm.test_mode and config.llm.providers == {}


def test_config_rejects_removed_agent_loop(tmp_path):
    source = tmp_path / "config.yaml"
    source.write_text("model: test\nagents:\n  loop: antigravity\n", encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    detail = str(caught.value.details)
    assert "agents.loop" in detail and "antigravity" in detail and "Unknown agent loop" in detail


def test_operational_configuration_routes_are_deleted(client):
    requests = [
        ("GET", "/settings/providers"),
        ("GET", "/settings/policy"),
        ("PUT", "/settings/providers"),
        ("POST", "/settings/providers/openai/test"),
        ("GET", "/settings/model-defaults"),
        ("PUT", "/settings/model-defaults"),
        ("GET", "/settings/model-catalog"),
        ("POST", "/settings/model-catalog/refresh"),
        ("GET", "/settings/preferences"),
        ("PUT", "/settings/preferences"),
        ("PUT", "/settings/agent-loop"),
        ("GET", "/agent-loops"),
        ("GET", "/agent-templates"),
        ("PUT", "/agent-templates/gm"),
        ("DELETE", "/agent-templates/gm"),
    ]
    for method, path in requests:
        response = client.request(method, API + path, json={})
        assert response.status_code == 404, (method, path, response.text)


def test_read_only_runtime_models_policy_and_usage(client):
    models = client.get(f"{API}/models")
    assert models.status_code == 200 and [m["id"] for m in models.json()] == ["test:default"]
    assert models.json()[0]["auto"] is False
    policy = client.get(f"{API}/runtime/policy").json()
    assert policy["test_model"] is True and policy["max_upload_mb"] > 0
    assert client.get(f"{API}/usage").json()["calls"] == 0
