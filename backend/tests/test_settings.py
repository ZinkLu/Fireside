"""Settings, masked provider credentials, role templates and agent loops."""

from unittest.mock import AsyncMock

import fireside.server.routers.agents as agents_router
import pytest
from fireside.models.agents import LoopStatus
from fireside_kernel.errors import ValidationError
from fireside.models.llm import Availability
from fireside.bootstrap.config import load_settings
from tests.support.models import tool_less_model

API = "/api/v1"
PROVIDERS = f"{API}/settings/providers"


@pytest.fixture(autouse=True)
def no_local_probe(monkeypatch):
    async def fake_probe(name, gateway):
        return LoopStatus(installed=True, ready=True, detail=name)

    monkeypatch.setattr(agents_router, "probe_loop", fake_probe)


def test_provider_update_persists_secret_and_returns_only_mask(client):
    secret = "test-only-provider-secret-123456"
    response = client.put(PROVIDERS, json={"providers": [{"name": "openai", "api_key": secret}]})
    assert response.status_code == 200, response.text
    provider = next(p for p in response.json()["providers"] if p["name"] == "openai")
    assert provider["has_key"] is True and provider["key_masked"]
    assert secret not in response.text
    assert client.container.gateway.settings.secrets.get("openai") == secret


def test_invalid_provider_update_is_refused_without_echoing_the_secret(client):
    missing = client.put(PROVIDERS, json={"providers": [{"name": "new-provider"}]})
    assert missing.status_code == 400 and missing.json()["code"] == "E_VALIDATION"
    bad = client.put(PROVIDERS, json={"providers": [{"name": "openai", "api_key": {"secret": "never-echo-this"}}]})
    assert bad.status_code == 400 and "never-echo-this" not in bad.text


def test_provider_probe_reports_success_and_failure(client, monkeypatch):
    ok = AsyncMock(return_value=Availability(ok=True, latency_ms=12))
    monkeypatch.setattr(client.container.gateway.settings, "test", ok)
    response = client.post(f"{PROVIDERS}/openai/test")
    assert response.status_code == 200 and response.json()["latency_ms"] == 12
    ok.assert_awaited_once_with("openai")
    down = AsyncMock(return_value=Availability(ok=False, detail="unreachable"))
    monkeypatch.setattr(client.container.gateway.settings, "test", down)
    failed = client.post(f"{PROVIDERS}/openai/test")
    assert failed.status_code == 503 and failed.json()["code"] == "E_PROVIDER_UNAVAILABLE"


def test_endpoints_reload_without_secret_in_yaml(client, monkeypatch):
    updates = [
        {"name": "openai", "base_url": "http://localhost:9100/v1", "api_key": "test-only-secret-abcdef"},
        {"name": "openai_compatible:local-new", "base_url": "http://localhost:9200/v1"},
    ]
    response = client.put(PROVIDERS, json={"providers": updates})
    assert response.status_code == 200, response.text
    home = client.container.home
    assert "test-only-secret" not in (home / "provider-settings.yaml").read_text()
    loaded = load_settings([], home=home)
    assert loaded.llm.providers.openai.base_url == "http://localhost:9100/v1"
    assert any(ep.name == "local-new" for ep in loaded.llm.providers.compatible)
    monkeypatch.setenv("FIRESIDE_LLM__PROVIDERS__OPENAI__BASE_URL", "http://localhost:9400/v1")
    assert load_settings([], home=home).llm.providers.openai.base_url == "http://localhost:9400/v1"


def test_model_defaults_have_two_slots(client):
    defaults = client.get(f"{API}/settings/model-defaults").json()
    assert defaults["forced"] == "test:default"
    assert defaults["configured"] == {"default": "", "cheap": ""}
    assert client.put(f"{API}/settings/model-defaults", json={"default": "nobody:x"}).status_code == 400
    saved = client.put(f"{API}/settings/model-defaults", json={"default": "test:default", "cheap": ""})
    assert saved.status_code == 200 and saved.json()["configured"]["default"] == "test:default"


def test_ai_hosting_model_selections_refuse_models_without_tool_calling(client):
    plain = tool_less_model(client)
    selections = [(f"{API}/settings/model-defaults", {"default": plain})]
    selections += [(f"{API}/agent-templates/{role}", {"model": plain}) for role in ("gm", "player", "npc")]
    selections += [(f"{API}/agent-templates/authoring_assistant", {"model": plain})]
    for path, body in selections:
        refused = client.put(path, json=body)
        assert refused.status_code == 400, refused.text
        assert refused.json()["details"] == {"reason": "tools_unsupported", "model": plain, "capability": "tools"}
    assert client.get(f"{API}/settings/model-defaults").json()["configured"] == {"default": "", "cheap": ""}
    assert all(template["model"] is None for template in client.get(f"{API}/agent-templates").json())
    # Judgments and summaries call no tools, so the cheap slot may name such a model.
    saved = client.put(f"{API}/settings/model-defaults", json={"default": "test:default", "cheap": plain})
    assert saved.status_code == 200, saved.text
    assert saved.json()["configured"] == {"default": "test:default", "cheap": plain}


def test_agent_templates_cover_every_table_role(client):
    templates = {t["role"]: t for t in client.get(f"{API}/agent-templates").json()}
    assert set(templates) == {"gm", "player", "npc", "authoring_assistant"}
    assert client.put(f"{API}/agent-templates/gm", json={"model": "nobody:x"}).status_code == 400
    assert client.put(f"{API}/agent-templates/gm", json={"tools": ["nope"]}).status_code == 400
    updated = client.put(
        f"{API}/agent-templates/gm", json={"model": "test:default", "system_prompt": "Pick up the pace."}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["model"] == "test:default" and updated.json()["system_prompt"] == "Pick up the pace."
    assert client.put(f"{API}/agent-templates/gm", json={"loop": "pydantic_ai"}).json()["loop"] == "pydantic_ai"
    assert client.put(f"{API}/agent-templates/gm", json={"loop": ""}).json()["loop"] is None
    assert client.delete(f"{API}/agent-templates/gm").json()["system_prompt"] == ""


def test_agent_template_compaction_trigger_can_be_set_kept_and_cleared(client):
    base = f"{API}/agent-templates/player"
    configured = client.put(base, json={"harness": {"compact_trigger_tokens": 60_000, "compact_target_fraction": 0.6}})
    assert configured.status_code == 200, configured.text
    harness = configured.json()["harness"]
    assert (harness["compact_trigger_tokens"], harness["compact_target_fraction"]) == (60_000, 0.6)
    # Omitted fields keep their values; null clears only the absolute trigger.
    kept = client.put(base, json={"harness": {"compact_keep_messages": 8}}).json()["harness"]
    assert (kept["compact_trigger_tokens"], kept["compact_keep_messages"]) == (60_000, 8)
    cleared = client.put(base, json={"harness": {"compact_trigger_tokens": None, "compact_target_fraction": None}})
    harness = cleared.json()["harness"]
    assert (harness["compact_trigger_tokens"], harness["compact_target_fraction"]) == (None, 0.6)
    assert client.put(base, json={"harness": {"compact_trigger_tokens": 10}}).status_code == 400


def test_global_loop_switch_rejects_unknown_engines(client, monkeypatch):
    loops = {item["name"]: item for item in client.get(f"{API}/agent-loops").json()}
    assert list(loops) == ["pydantic_ai"] and loops["pydantic_ai"]["active"] is True
    assert client.put(f"{API}/settings/agent-loop", json={"loop": "claude_code"}).status_code in (400, 422)
    monkeypatch.setattr(
        agents_router, "missing_requirement", lambda name: "Engine is unavailable" if name == "pydantic_ai" else None
    )
    assert client.put(f"{API}/settings/agent-loop", json={"loop": "pydantic_ai"}).status_code == 400
    monkeypatch.setattr(agents_router, "missing_requirement", lambda name: None)
    switched = client.put(f"{API}/settings/agent-loop", json={"loop": "pydantic_ai"})
    assert [item["name"] for item in switched.json() if item["active"]] == ["pydantic_ai"]
    assert client.container.config.agents.loop == "pydantic_ai"


def test_config_rejects_removed_agent_loop(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("agents:\n  loop: antigravity\n", encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([config], home=tmp_path)
    detail = str(caught.value.details)
    assert "agents.loop" in detail and "antigravity" in detail and "Unknown agent loop" in detail


def test_preferences_and_policy(client):
    policy = client.get(f"{API}/settings/policy").json()
    assert policy["test_model"] is True and policy["max_upload_mb"] > 0
    prefs = client.get(f"{API}/settings/preferences").json()
    assert prefs["display_name"] == ""
    assert client.get(f"{API}/me").json()["principal"]["display_name"] == ""
    saved = client.put(f"{API}/settings/preferences", json=prefs)
    assert saved.status_code == 200
    for explicit in ("Owner", "Me", "Captain Lin"):
        updated = client.put(f"{API}/settings/preferences", json={"display_name": explicit})
        assert updated.status_code == 200 and updated.json()["display_name"] == explicit
        assert client.get(f"{API}/me").json()["principal"]["display_name"] == explicit
    cleared = client.put(f"{API}/settings/preferences", json={"display_name": ""})
    assert cleared.status_code == 200 and cleared.json()["display_name"] == ""
    assert client.get(f"{API}/me").json()["principal"]["display_name"] == ""


def test_usage_starts_empty(client):
    assert client.get(f"{API}/usage").json()["calls"] == 0
