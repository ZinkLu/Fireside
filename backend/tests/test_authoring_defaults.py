"""Authoring defaults: strict apply, retired context settings, tool-less models refused upfront, and the SRD edit."""

from __future__ import annotations

import json

from fireside_agents.instance import AgentInstance
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_models.authoring import AuthoringAnswer
from fireside_docs import document_from_markdown, document_markdown
from fireside_bootstrap.config import load_settings

API = "/api/v1"


def _capture_traces(monkeypatch) -> list:
    traces = []
    record = AgentInstance._record

    async def capture(self, trace):
        traces.append(trace)
        await record(self, trace)

    monkeypatch.setattr(AgentInstance, "_record", capture)
    return traces


def test_default_settings_apply_strictly_and_ignore_the_retired_context_settings(client, tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.delenv("FIRESIDE_AUTHORING__APPLY_STRATEGY", raising=False)
    monkeypatch.setenv("FIRESIDE_MODEL", "test")
    assert client.container.config.authoring.apply_strategy == "strict"
    assert load_settings([], home=tmp_path).authoring.apply_strategy == "strict"

    # A workspace configured for the removed static context still starts; the retired settings are ignored.
    monkeypatch.setenv("FIRESIDE_AUTHORING__CONTEXT_STRATEGY", "static")
    yaml_dir = tmp_path / "retired"
    yaml_dir.mkdir()
    (yaml_dir / "config.yaml").write_text(
        "authoring:\n  context_strategy: static\n  max_context_chars: 60000\n", encoding="utf-8"
    )
    for cfg in (load_settings([], home=tmp_path), load_settings(home=yaml_dir)):
        assert cfg.authoring.apply_strategy == "strict"
        assert not {"context_strategy", "max_context_chars"} & cfg.authoring.model_dump().keys()


def test_a_model_without_tool_calling_is_refused_before_any_model_request(client, monkeypatch):
    router = client.container.gateway.router
    resolve = router.resolve
    monkeypatch.setattr(
        router, "resolve", lambda *args: resolve(*args).model_copy(update={"capabilities": frozenset()})
    )
    traces = _capture_traces(monkeypatch)
    world = client.post(f"{API}/worlds", json={"name": "Lamp Harbor"}).json()
    doc = client.post(
        f"{API}/worlds/{world['id']}/entities",
        json={"name": "Beacon", "doc_type": "text"},
    ).json()
    session = client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()
    refusals = [
        client.post(
            f"{API}/worlds/{world['id']}/authoring/generate",
            json={"prompt": "Expand this document.", "entity_id": doc["id"]},
        ),
        *(
            client.post(
                f"{API}/authoring/sessions/{session['id']}/messages",
                json={"content": "Expand Beacon.", "mode": mode, "web_search": True, "search_query": "beacons"},
            )
            for mode in ("ask", "edit")
        ),
    ]
    for refused in refusals:
        assert refused.status_code == 400, refused.text
        problem = refused.json()
        assert problem["code"] == "E_VALIDATION" and problem["details"]["reason"] == "tools_unsupported"
        assert "tools capability" in problem["detail"]
    assert traces == []
    assert client.get(f"{API}/usage", params={"world": world["id"]}).json()["records"] == []
    detail = client.get(f"{API}/authoring/sessions/{session['id']}").json()
    assert detail["messages"] == [] and detail["proposals"] == []
    assert client.get(f"{API}/worlds/{world['id']}/authoring/proposals").json() == []


def test_default_srd_1163_edit_reads_a_large_document_on_demand_and_applies_strictly(client, monkeypatch):
    assert client.container.config.authoring.apply_strategy == "strict"
    observed_briefs: list[dict[str, object]] = []
    run = PydanticAiLoop.run

    async def spy_run(self, request, capture):
        assert request.output_type is AuthoringAnswer
        assert len(request.prompt) < 8000
        observed_briefs.append(json.loads(request.prompt))
        return await run(self, request, capture)

    monkeypatch.setattr(PydanticAiLoop, "run", spy_run)
    traces = _capture_traces(monkeypatch)

    assert client.post(f"{API}/play/samples/sunken-belfry").status_code == 201
    wid = next(w["id"] for w in client.get(f"{API}/worlds").json() if w["rules"] == "dnd5e_srd")
    directory = client.get(f"{API}/worlds/{wid}/document-directory").json()
    assert len(directory) == 1163
    warlock = next(doc["id"] for doc in directory if doc["name"] == "Warlock")
    sage = next(doc["id"] for doc in directory if doc["name"] == "Sage")
    warlock_before = client.get(f"{API}/entities/{warlock}").json()["body_markdown"]
    assert len(warlock_before) > 20000

    # 1. A targeted edit on the 23.6k-character Warlock succeeds and applies cleanly.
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

    # 2. The brief stayed a fixed-size overview, and the trace records its size.
    assert observed_briefs[-1]["workspace"]["stats"]["documents"] == 1163  # type: ignore[index]
    detail = client.get(f"{API}/agent-traces/{traces[-1].id}").json()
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
