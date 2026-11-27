"""Default strategy assertions: progressive context default, static(fallback), strict apply, and SRD E2E."""

from __future__ import annotations

import json
from dataclasses import replace

from fireside.agents.instance import AgentInstance
from fireside.agents.loops.pydantic_ai import PydanticAiLoop
from fireside_models.authoring import AuthoringAnswer
from fireside_docs import document_from_markdown, document_markdown
from fireside.bootstrap.config import load_settings

API = "/api/v1"


def test_default_settings_use_progressive_context_and_strict_apply_with_static_override(client, tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.delenv("FIRESIDE_AUTHORING__CONTEXT_STRATEGY", raising=False)
    monkeypatch.delenv("FIRESIDE_AUTHORING__APPLY_STRATEGY", raising=False)

    # Fresh TestClient uses progressive context + strict apply out of the box.
    assert client.container.config.authoring.context_strategy == "progressive"
    assert client.container.config.authoring.apply_strategy == "strict"

    default_cfg = load_settings([], home=tmp_path)
    assert default_cfg.authoring.context_strategy == "progressive"
    assert default_cfg.authoring.apply_strategy == "strict"

    # Environment variable can override back to static while keeping apply_strategy strict.
    monkeypatch.setenv("FIRESIDE_AUTHORING__CONTEXT_STRATEGY", "static")
    env_cfg = load_settings([], home=tmp_path)
    assert env_cfg.authoring.context_strategy == "static"
    assert env_cfg.authoring.apply_strategy == "strict"
    monkeypatch.delenv("FIRESIDE_AUTHORING__CONTEXT_STRATEGY")

    # YAML configuration can also override back to static.
    yaml_dir = tmp_path / "yaml_override"
    yaml_dir.mkdir()
    (yaml_dir / "config.yaml").write_text("authoring:\n  context_strategy: static\n", encoding="utf-8")
    yaml_cfg = load_settings(home=yaml_dir)
    assert yaml_cfg.authoring.context_strategy == "static"
    assert yaml_cfg.authoring.apply_strategy == "strict"


def test_default_progressive_falls_back_to_static_when_model_does_not_support_tools(client, monkeypatch):
    assert client.container.config.authoring.context_strategy == "progressive"
    assert client.container.config.authoring.apply_strategy == "strict"

    router = client.container.gateway.router
    resolve = router.resolve
    monkeypatch.setattr(
        router, "resolve", lambda *args: resolve(*args).model_copy(update={"capabilities": frozenset()})
    )

    traces = []
    record = AgentInstance._record

    async def capture(self, trace):
        traces.append(trace)
        await record(self, trace)

    monkeypatch.setattr(AgentInstance, "_record", capture)

    world = client.post(f"{API}/worlds", json={"name": "Fallback Harbor"}).json()
    doc = client.post(
        f"{API}/worlds/{world['id']}/entities",
        json={"name": "Beacon", "doc_type": "text"},
    ).json()
    response = client.post(
        f"{API}/worlds/{world['id']}/authoring/generate",
        json={"prompt": "Expand this document.", "entity_id": doc["id"]},
    )
    assert response.status_code == 201, response.text
    proposal = response.json()
    assert proposal["operations"][0]["action"] == "update_entity"
    assert client.post(f"{API}/authoring/proposals/{proposal['id']}/apply", json={}).status_code == 200

    [trace] = traces
    detail = client.get(f"{API}/agent-traces/{trace.id}").json()
    assert detail["tool_calls"] == []
    assert detail["output"]["_context"]["context_strategy"] == "static(fallback)"
    assert detail["output"]["_context"]["brief_chars"] > 0


def test_default_progressive_srd_1169_e2e_unbounded_by_max_context_chars_and_strict_apply(client, monkeypatch):
    assert client.container.config.authoring.context_strategy == "progressive"
    assert client.container.config.authoring.apply_strategy == "strict"

    # Tighten max_context_chars to prove the default progressive strategy is unaffected by it.
    client.container.config.authoring.max_context_chars = 4000

    observed_briefs: list[dict[str, object]] = []
    run = PydanticAiLoop.run

    async def spy_run(self, request, capture):
        assert request.output_type is AuthoringAnswer
        assert len(request.prompt) < 8000
        observed_briefs.append(json.loads(request.prompt))
        return await run(self, request, capture)

    monkeypatch.setattr(PydanticAiLoop, "run", spy_run)

    traces = []
    record = AgentInstance._record

    async def capture(self, trace):
        traces.append(trace)
        await record(self, trace)

    monkeypatch.setattr(AgentInstance, "_record", capture)

    assert client.post(f"{API}/play/samples/sunken-belfry").status_code == 201
    wid = next(w["id"] for w in client.get(f"{API}/worlds").json() if w["rules"] == "dnd5e_srd")
    directory = client.get(f"{API}/worlds/{wid}/document-directory").json()
    assert len(directory) == 1169
    warlock = next(doc["id"] for doc in directory if doc["name"] == "Warlock")
    sage = next(doc["id"] for doc in directory if doc["name"] == "Sage")
    warlock_before = client.get(f"{API}/entities/{warlock}").json()["body_markdown"]
    assert len(warlock_before) > 20000

    # 1. Targeted edit on Warlock (23.6k > max_context_chars=4000) succeeds and applies cleanly.
    prop = client.post(
        f"{API}/worlds/{wid}/authoring/generate",
        json={"prompt": "Add a brief note at the end.", "entity_id": warlock},
    )
    assert prop.status_code == 201, prop.text
    proposal = prop.json()
    op = proposal["operations"][0]
    assert op["entity_id"] == warlock
    canonical_before = document_markdown(document_from_markdown(warlock_before))
    assert op["body_markdown"].startswith(canonical_before)
    assert "Local residents remember the incident." in op["body_markdown"]
    assert client.post(f"{API}/authoring/proposals/{proposal['id']}/apply", json={}).status_code == 200
    warlock_after = client.get(f"{API}/entities/{warlock}").json()["body_markdown"]
    assert document_from_markdown(warlock_after) == document_from_markdown(op["body_markdown"])

    # 2. Verify trace recorded progressive and brief stayed fixed-size.
    assert observed_briefs[-1]["workspace"]["stats"]["documents"] == 1169  # type: ignore[index]
    detail = client.get(f"{API}/agent-traces/{traces[-1].id}").json()
    assert detail["output"]["_context"]["context_strategy"] == "progressive"
    assert detail["output"]["_context"]["brief_chars"] < 8000

    # 3. Strict apply default still rejects workspace revision drift with 409.
    prop2 = client.post(
        f"{API}/worlds/{wid}/authoring/generate",
        json={"prompt": "Expand Sage.", "entity_id": sage},
    )
    assert prop2.status_code == 201, prop2.text
    assert client.patch(f"{API}/entities/{warlock}", json={"summary": "Concurrent edit"}).status_code == 200
    conflict = client.post(f"{API}/authoring/proposals/{prop2.json()['id']}/apply", json={})
    assert conflict.status_code == 409 and conflict.json()["code"] == "E_AUTHORING_CONFLICT"
