"""Authoring HTTP integration covers review, workspace isolation, permissions and concurrent edits."""

import json

import pytest
from fireside_agents.tool_host import ToolHost
from fireside_agents.loop import LoopResult
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_authoring.config import AuthoringConfig
from fireside_docs import document_from_markdown
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llm import Message
from fireside_llm.testing import TestProviderControl

API = "/api/v1"
pytestmark = pytest.mark.usefixtures("authoring_strategy")


def world(client, name="North"):
    response = client.post(f"{API}/worlds", json={"name": name, "description": "A port with long winters."})
    assert response.status_code == 201, response.text
    return response.json()


def entity(client, world_id, name="Lighthouse", **extra):
    body = extra.pop("body_markdown", "")
    response = client.post(f"{API}/worlds/{world_id}/entities", json={"name": name, "doc_type": "text", **extra})
    assert response.status_code == 201, response.text
    if body:
        edit_body(client, response.json()["id"], body)
    return response.json()


WS_HEADERS = {"host": "localhost", "origin": "http://localhost"}


def edit_body(client, entity_id, body):
    from fireside_docs.domain.collaboration import export_updates, open_body, replace_markdown

    with client.websocket_connect(f"{API}/entities/{entity_id}/body", headers=WS_HEADERS) as ws:
        ws.send_json({"type": "auth"})
        doc = open_body(ws.receive_bytes())
        vector = doc.oplog_vv
        replace_markdown(doc, body)
        ws.send_bytes(export_updates(doc, vector))
        ws.receive_bytes()


def generate(client, world_id, **body):
    response = client.post(f"{API}/worlds/{world_id}/authoring/generate", json=body)
    assert response.status_code in (200, 201), response.text
    return response.json()


def session(client, world_id):
    response = client.post(f"{API}/worlds/{world_id}/authoring/sessions", json={"title": "Harbor design"})
    assert response.status_code in (200, 201), response.text
    return response.json()


def apply(client, proposal_id, body=None):
    return client.post(f"{API}/authoring/proposals/{proposal_id}/apply", json=body or {})


def entities(client, world_id):
    return client.get(f"{API}/worlds/{world_id}/entities").json()


def create_op(name, **extra):
    return {"action": "create_entity", "doc_type": "text", "name": name, **extra}


@pytest.fixture(autouse=True)
def reset_test_model():
    TestProviderControl.reset()
    yield
    TestProviderControl.reset()


@pytest.fixture()
def scripted(client, monkeypatch):
    state = {"answer": "Review the proposed changes.", "operations": [], "citation_ids": [], "calls": []}

    async def run(self, request, capture):
        assert not write_transaction.get(), "A model call held the SQLite writer lock"
        messages = [
            Message(role="system", content=request.instructions),
            *request.history,
            Message(role="user", content=request.prompt),
        ]
        host = ToolHost.for_request(request)
        reads = [await host.call(name, args) for name, args in state.get("reads", ())]
        state["calls"].append({"purpose": request.purpose, "messages": messages, "ctx": request.ctx, "reads": reads})
        payload = {key: state[key] for key in ("answer", "operations", "citation_ids")}
        return LoopResult(
            output=request.output_type.model_validate(payload), requests=1, usage=None, messages_json=None
        )

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    return state


def test_test_provider_generates_reviewable_entry_and_apply_is_idempotent(client):
    w = world(client)
    proposal = generate(client, w["id"], prompt="Create a character")
    assert proposal["status"] == "pending" and proposal["operations"]
    assert entities(client, w["id"]) == []
    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "applied"
    after = entities(client, w["id"])
    assert after
    repeated = apply(client, proposal["id"])
    assert repeated.status_code == 200 and repeated.json()["status"] == "applied"
    assert entities(client, w["id"]) == after


def test_srd_world_generates_workspace_and_document_proposals_within_default_budget(
    client, monkeypatch, authoring_strategy
):
    run = PydanticAiLoop.run

    async def check_prompt(self, request, capture):
        assert len(request.instructions) + len(request.prompt) <= AuthoringConfig().max_context_chars
        if authoring_strategy == "progressive":
            assert len(request.prompt) < 8000
            assert json.loads(request.prompt)["workspace"]["stats"]["documents"] == 1169
            assert not {"file_tree", "sources", "history", "proposal_history"}.intersection(json.loads(request.prompt))
            assert {t.name for t in request.tools} == {
                "list_folder",
                "find_documents",
                "read_document",
                "search_text",
                "get_proposal",
            }
        return await run(self, request, capture)

    monkeypatch.setattr(PydanticAiLoop, "run", check_prompt)
    assert client.post(f"{API}/play/samples/sunken-belfry").status_code == 201
    wid = next(w["id"] for w in client.get(f"{API}/worlds").json() if w["rules"] == "dnd5e_srd")
    path = f"{API}/worlds/{wid}"
    directory = client.get(f"{path}/document-directory").json()
    assert len(directory) == 1169
    sage = next(doc["id"] for doc in directory if doc["name"] == "Sage")
    original = client.get(f"{API}/entities/{sage}").json()["body_markdown"]

    response = client.post(f"{path}/authoring/generate", json={"prompt": "Create a character document."})
    assert response.status_code == 201, response.text
    proposal = response.json()
    assert proposal["status"] == "pending" and proposal["operations"][0]["action"] == "create_entity"
    sid = session(client, wid)["id"]
    reply = client.post(
        f"{API}/authoring/sessions/{sid}/messages", json={"content": "Expand this background.", "entity_id": sage}
    )
    assert reply.status_code == 200, reply.text
    edit = reply.json()["proposal"]
    op = edit["operations"][0]
    assert op["entity_id"] == sage and op["body_markdown"].startswith(original)
    assert {p["id"] for p in client.get(f"{path}/authoring/proposals").json()} == {proposal["id"], edit["id"]}
    assert apply(client, edit["id"]).status_code == 200
    saved = client.get(f"{API}/entities/{sage}").json()["body_markdown"]
    assert document_from_markdown(saved) == document_from_markdown(op["body_markdown"])
    if authoring_strategy == "progressive":
        # The real Warlock exceeds this static budget. Read every page before returning a complete replacement.
        client.container.config.authoring.max_context_chars = 4000
        warlock = next(doc["id"] for doc in directory if doc["name"] == "Warlock")
        original = client.get(f"{API}/entities/{warlock}").json()["body_markdown"]
        assert len(original) > 20000
        response = client.post(
            f"{path}/authoring/generate", json={"prompt": "Expand the ending.", "entity_id": warlock}
        )
        assert response.status_code == 201, response.text
        edit = response.json()
        assert edit["operations"][0]["body_markdown"].startswith(original)
        assert [c["excerpt"] for c in edit["citations"] if c["id"] == warlock] == [original[:200]]


def test_body_is_only_written_after_review_and_wiki_links_survive(client, scripted, authoring_strategy):
    w = world(client)
    original = "The [[Lighthouse]] opens and its lamp is lit nightly."
    item = entity(client, w["id"], body_markdown=original)
    changed = original + "\n\nThe oil comes from the [[North Shore]]."
    scripted["operations"] = [{"action": "update_entity", "entity_id": item["id"], "body_markdown": changed}]
    if authoring_strategy == "progressive":
        scripted["reads"] = [("read_document", {"doc": item["id"]})]
    proposal = generate(client, w["id"], entity_id=item["id"], prompt="Describe the source of the lamp oil")
    if authoring_strategy == "progressive":
        assert "lit nightly" not in scripted["calls"][-1]["messages"][-1].content
    assert "lit nightly" in str(scripted["calls"])
    assert proposal["operations"][0]["before"]["body_markdown"] == original
    assert entities(client, w["id"])[0]["body_markdown"] == original
    assert apply(client, proposal["id"]).status_code == 200
    assert entities(client, w["id"])[0]["body_markdown"] == changed


def test_offline_edit_keeps_existing_markdown(client):
    w = world(client)
    original = "Keep the [[Existing entry]] and **emphasis**."
    item = entity(client, w["id"], body_markdown=original)
    proposal = generate(client, w["id"], entity_id=item["id"], prompt="Describe the surroundings")
    assert proposal["operations"][0]["body_markdown"].startswith(original)
    assert apply(client, proposal["id"]).status_code == 200


def test_chat_persists_history_and_proposal_without_mutating_world(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [create_op("Fog Tower", body_markdown="A lighthouse by the harbor.")]
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages",
        json={"content": "Add a lighthouse to the harbor", "mode": "edit"},
    )
    assert response.status_code in (200, 201), response.text
    proposal = response.json()["proposal"]
    assert proposal["status"] == "pending" and entities(client, w["id"]) == []
    history = client.get(f"{API}/authoring/sessions/{s['id']}").json()
    assert [message["role"] for message in history["messages"]] == ["user", "assistant"]
    assert history["messages"][1]["proposal_id"] == proposal["id"]
    assert any(p["id"] == proposal["id"] for p in history["proposals"])
    assert scripted["calls"][0]["ctx"].world_id == w["id"]


def test_ask_mode_never_proposes(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [create_op("Unused lighthouse")]
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "What exists in this world?", "mode": "ask"}
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["proposal"] is None and entities(client, w["id"]) == []


def test_rejected_proposal_cannot_be_applied(client, scripted):
    w = world(client)
    scripted["operations"] = [create_op("Rejected tower")]
    proposal = generate(client, w["id"], prompt="Add a tower")
    rejected = client.post(f"{API}/authoring/proposals/{proposal['id']}/reject")
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert apply(client, proposal["id"]).status_code == 409
    assert entities(client, w["id"]) == []


def test_partial_apply_only_writes_selected_operations(client, scripted):
    w = world(client)
    scripted["operations"] = [create_op("Fog Tower"), create_op("Old Bridge")]
    proposal = generate(client, w["id"], prompt="Complete the locations")
    response = apply(client, proposal["id"], {"operation_indexes": [1]})
    assert response.status_code == 200, response.text
    assert response.json()["applied_operation_indexes"] == [1]
    assert [e["name"] for e in entities(client, w["id"])] == ["Old Bridge"]


@pytest.mark.parametrize("indexes", [[], [-1], [20]])
def test_invalid_selection_never_mutates_world(client, scripted, indexes):
    w = world(client)
    scripted["operations"] = [create_op("Lighthouse")]
    proposal = generate(client, w["id"], prompt="Complete the locations")
    assert apply(client, proposal["id"], {"operation_indexes": indexes}).status_code in (400, 422)
    assert entities(client, w["id"]) == []


def test_stale_proposal_does_not_overwrite_a_manual_edit(client, scripted):
    w = world(client)
    item = entity(client, w["id"], body_markdown="Old description")
    scripted["operations"] = [
        {"action": "update_entity", "entity_id": item["id"], "body_markdown": "Model description"}
    ]
    proposal = generate(client, w["id"], prompt="Revise the lighthouse", entity_id=item["id"])
    edit_body(client, item["id"], "The author's new description")
    response = apply(client, proposal["id"])
    assert response.status_code == 409 and response.json()["code"] == "E_AUTHORING_CONFLICT"
    assert client.get(f"{API}/entities/{item['id']}").json()["body_markdown"] == "The author's new description"


def test_model_cannot_modify_another_world(client, scripted):
    w, other = world(client), world(client, "South")
    foreign = entity(client, other["id"], body_markdown="A tower in the South.")
    scripted["operations"] = [
        {"action": "update_entity", "entity_id": foreign["id"], "body_markdown": "Change another world"}
    ]
    response = client.post(f"{API}/worlds/{w['id']}/authoring/generate", json={"prompt": "Develop the world"})
    assert response.status_code in (400, 404), response.text
    assert client.get(f"{API}/entities/{foreign['id']}").json()["body_markdown"] == "A tower in the South."


def test_foreign_selected_entity_is_rejected_before_model_call(client, scripted):
    w = world(client)
    foreign = entity(client, world(client, "South")["id"])
    response = client.post(
        f"{API}/worlds/{w['id']}/authoring/generate", json={"prompt": "Revise", "entity_id": foreign["id"]}
    )
    assert response.status_code in (400, 404), response.text
    assert scripted["calls"] == []


def test_failed_apply_rolls_back_earlier_operations(client, scripted, monkeypatch):
    from fireside_world.application import EntityService

    w = world(client)
    scripted["operations"] = [create_op("Fog Tower"), create_op("Old Bridge")]
    proposal = generate(client, w["id"], prompt="Complete the locations")
    original = EntityService.create_entity

    async def fail_second(self, world_id, **kwargs):
        if kwargs["name"] == "Old Bridge":
            raise ValidationError("Injected failure on second write")
        return await original(self, world_id, **kwargs)

    monkeypatch.setattr(EntityService, "create_entity", fail_second)
    assert apply(client, proposal["id"]).status_code == 400
    assert entities(client, w["id"]) == []
    monkeypatch.setattr(EntityService, "create_entity", original)
    assert apply(client, proposal["id"]).status_code == 200
    assert {e["name"] for e in entities(client, w["id"])} == {"Fog Tower", "Old Bridge"}


def test_sessions_are_scoped_to_their_world(client):
    a, b = world(client), world(client, "South")
    sa, sb = session(client, a["id"]), session(client, b["id"])
    for w, own, other in ((a, sa, sb), (b, sb, sa)):
        rows = {row["id"] for row in client.get(f"{API}/worlds/{w['id']}/authoring/sessions").json()}
        assert own["id"] in rows and other["id"] not in rows
        assert client.get(f"{API}/authoring/sessions/{own['id']}").json()["session"]["world_id"] == w["id"]


def test_world_deletion_cascades_authoring_state(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [create_op("Lighthouse")]
    proposal = generate(client, w["id"], prompt="Add a lighthouse")
    assert client.delete(f"{API}/worlds/{w['id']}").status_code == 204
    assert client.get(f"{API}/authoring/sessions/{s['id']}").status_code == 404
    assert apply(client, proposal["id"]).status_code == 404


def test_guest_cannot_reach_authoring_routes(client, scripted):
    version = client.post(f"{API}/play/samples/spring-pavilion").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    seats = [{"entity_id": seat["entity_id"], "occupant": "open"} for seat in lobby["seats"]]
    game = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats}).json()
    seat = next(s for s in game["seats"] if s["waiting_for_player"])
    url = client.post(f"{API}/games/{game['id']}/seats/{seat['id']}/invites", json={}).json()["url"]
    guest = client.post(f"{API}/invites/{url.rsplit('/', 1)[-1]}/claim", json={"display_name": "Guest"}).json()
    w = world(client)
    target = entity(client, w["id"])
    s = session(client, w["id"])
    scripted["operations"] = [create_op("New fog tower")]
    proposal = generate(client, w["id"], prompt="Add a lighthouse")
    from starlette.websockets import WebSocketDisconnect

    with client.websocket_connect(f"{API}/entities/{target['id']}/body", headers=WS_HEADERS) as ws:
        ws.send_json({"type": "auth", "token": guest["token"]})
        with pytest.raises(WebSocketDisconnect) as denied:
            ws.receive_bytes()
        assert denied.value.code == 4403
    routes = [
        ("GET", "/authoring/capabilities", None),
        ("GET", f"/worlds/{w['id']}/authoring/proposals", None),
        ("GET", f"/authoring/proposals/{proposal['id']}", None),
        ("GET", f"/worlds/{w['id']}/authoring/sessions", None),
        ("POST", f"/worlds/{w['id']}/authoring/sessions", {}),
        ("GET", f"/authoring/sessions/{s['id']}", None),
        ("POST", f"/authoring/sessions/{s['id']}/messages", {"content": "Tell me a secret"}),
        ("POST", f"/worlds/{w['id']}/authoring/generate", {"prompt": "Generate a secret"}),
        ("POST", f"/authoring/proposals/{proposal['id']}/apply", {}),
        ("POST", f"/authoring/proposals/{proposal['id']}/reject", None),
    ]
    headers = {"Authorization": f"Bearer {guest['token']}"}
    for method, path, body in routes:
        response = client.request(method, f"{API}{path}", json=body, headers=headers)
        assert response.status_code == 403, (method, path, response.text)
        assert response.json()["code"] == "E_VISIBILITY_DENIED"


def test_provider_failure_keeps_history_and_world_unchanged(client, monkeypatch):
    w = world(client)
    s = session(client, w["id"])

    async def unavailable(*args, **kwargs):
        raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "Temporarily unavailable", provider="test")

    monkeypatch.setattr(PydanticAiLoop, "run", unavailable)
    response = client.post(f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "Add a harbor"})
    assert response.status_code >= 400, response.text
    history = client.get(f"{API}/authoring/sessions/{s['id']}").json()
    assert history["messages"] == [] and history["proposals"] == []
    assert entities(client, w["id"]) == []


def test_author_can_edit_pending_proposal_before_accepting(client, scripted):
    w = world(client)
    scripted["operations"] = [create_op("Model name", body_markdown="Model draft")]
    proposal = generate(client, w["id"], prompt="Create a location")
    edited = {**proposal["operations"][0], "name": "Author name", "body_markdown": "Author edit"}
    response = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [edited], "expected_revision": proposal["revision"]},
    )
    assert response.status_code == 200, response.text
    accepted = apply(client, proposal["id"], {"expected_revision": response.json()["revision"]})
    assert accepted.status_code == 200, accepted.text
    created = entities(client, w["id"])[0]
    assert created["name"] == "Author name" and created["body_markdown"] == "Author edit"


def test_editing_a_proposal_cannot_retarget_or_forge_the_before_preview(client, scripted):
    w = world(client)
    first = entity(client, w["id"], "Lighthouse", body_markdown="Original description")
    second = entity(client, w["id"], "Old Bridge")
    scripted["operations"] = [{"action": "update_entity", "entity_id": first["id"], "body_markdown": "New description"}]
    proposal = generate(client, w["id"], prompt="Revise the lighthouse")
    wrong_target = {**proposal["operations"][0], "entity_id": second["id"]}
    denied = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [wrong_target], "expected_revision": proposal["revision"]},
    )
    assert denied.status_code == 400, denied.text
    forged = {
        **proposal["operations"][0],
        "body_markdown": "Author edit",
        "before": {"body_markdown": "Forged original"},
    }
    response = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [forged], "expected_revision": proposal["revision"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["operations"][0]["before"]["body_markdown"] == "Original description"


def test_proposal_revision_stops_another_tab_accepting_unseen_edits(client, scripted):
    w = world(client)
    scripted["operations"] = [create_op("Initial name")]
    proposal = generate(client, w["id"], prompt="Create a location")
    edited = {**proposal["operations"][0], "name": "Name from another tab"}
    response = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [edited], "expected_revision": proposal["revision"]},
    )
    assert response.status_code == 200 and response.json()["revision"] == proposal["revision"] + 1
    assert apply(client, proposal["id"], {"expected_revision": proposal["revision"]}).status_code == 409
    assert apply(client, proposal["id"]).status_code == 409
    assert entities(client, w["id"]) == []


def test_proposals_survive_reload_and_are_scoped_to_the_world(client, scripted):
    w, other = world(client), world(client, "Another world")
    scripted["operations"] = [create_op("Lighthouse")]
    proposal = generate(client, w["id"], prompt="Create a location")
    assert proposal["id"] in {row["id"] for row in client.get(f"{API}/worlds/{w['id']}/authoring/proposals").json()}
    assert client.get(f"{API}/worlds/{other['id']}/authoring/proposals").json() == []
    restored = client.get(f"{API}/authoring/proposals/{proposal['id']}").json()
    assert restored["operations"] == proposal["operations"] and restored["status"] == "pending"


def test_followup_sees_previous_proposal_and_its_review_status(client, scripted, authoring_strategy):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [create_op("Proposal-only fog tower", body_markdown="A tidal-powered lighthouse")]
    first = client.post(f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "Design a lighthouse"})
    assert first.status_code == 200, first.text
    assert client.post(f"{API}/authoring/proposals/{first.json()['proposal']['id']}/reject").status_code == 200
    scripted["operations"] = []
    scripted["reads"] = [("get_proposal", {"id": first.json()["proposal"]["id"]})]
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "Explain its power supply", "mode": "ask"}
    )
    assert response.status_code == 200, response.text
    previous = scripted["calls"][-1]["messages"][-1].content
    assert "Proposal-only fog tower" in previous and "rejected" in previous
    assert "A tidal-powered lighthouse" in scripted["calls"][-1]["reads"][0].text
    if authoring_strategy == "progressive":
        assert "A tidal-powered lighthouse" not in previous
        messages = scripted["calls"][-1]["messages"]
        assert [(m.role, m.content) for m in messages[1:-1]] == [
            ("user", "Design a lighthouse"),
            ("assistant", first.json()["message"]["content"]),
        ]
    else:
        assert "A tidal-powered lighthouse" in previous


def test_module_assistant_applies_opening_as_a_text_document(client):
    workspace = client.post(
        f"{API}/modules", json={"title": "Lighthouse Night", "seed": "The lighthouse went dark."}
    ).json()
    module_id = workspace["module"]["id"]
    response = client.post(f"{API}/modules/{module_id}/authoring/generate", json={"prompt": "Draft an opening"})
    assert response.status_code in (200, 201), response.text
    proposal = response.json()
    assert proposal["operations"][0]["action"] == "create_entity"
    assert entities(client, workspace["world"]["id"]) == []
    assert apply(client, proposal["id"]).status_code == 200
    opened = client.get(f"{API}/modules/{module_id}").json()
    assert [(e["name"], e["doc_type"]) for e in entities(client, opened["world"]["id"])] == [("First Meeting", "text")]


def test_written_config_template_can_be_loaded_on_next_start(tmp_path, monkeypatch):
    from fireside_server.config import load_settings, write_template

    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    target = write_template(tmp_path)
    assert target == tmp_path / "config.yaml"
    reloaded = load_settings([], home=tmp_path)
    assert reloaded.llm.providers is not None
    assert reloaded.authoring.web_search.provider == "wikipedia"
    assert write_template(tmp_path) is None


def test_reviewed_proposal_and_live_editor_share_the_same_document(client, scripted):
    from fireside_docs.domain.collaboration import apply_update, export_updates, open_body, project, replace_markdown

    w = world(client)
    item = entity(client, w["id"], body_markdown="Old lighthouse")
    url = f"{API}/entities/{item['id']}"
    scripted["operations"] = [{"action": "update_entity", "entity_id": item["id"], "body_markdown": "White lighthouse"}]
    proposal = generate(client, w["id"], prompt="Change the color", entity_id=item["id"])
    with client.websocket_connect(url + "/body", headers=WS_HEADERS) as ws:
        ws.send_json({"type": "auth"})
        doc = open_body(ws.receive_bytes())
        assert project(doc) == "Old lighthouse"
        assert apply(client, proposal["id"]).status_code == 200
        apply_update(doc, ws.receive_bytes())
        assert project(doc) == "White lighthouse"
        scripted["operations"][0]["body_markdown"] = "Red lighthouse"
        proposal = generate(client, w["id"], prompt="Change the color again", entity_id=item["id"])
        vector = doc.oplog_vv
        replace_markdown(doc, "Seaside White lighthouse")
        ws.send_bytes(export_updates(doc, vector))
        ws.receive_bytes()
        rejected = apply(client, proposal["id"])
        assert rejected.status_code == 409 and rejected.json()["code"] == "E_AUTHORING_CONFLICT"
    assert client.get(url).json()["body_markdown"] == "Seaside White lighthouse"


def test_citations_only_cover_this_rounds_sources(client, scripted, authoring_strategy):
    w = world(client)
    first = entity(client, w["id"], "Pilot", body_markdown="Intro\n\nRead this exact line.")
    second = entity(client, w["id"], "Log", body_markdown="The red signal")
    third = entity(client, w["id"], "Charts", body_markdown="Hidden shoals")
    sid = session(client, w["id"])["id"]
    scripted["reads"] = [
        ("list_folder", {}),
        ("find_documents", {"query": "Charts"}),
        ("read_document", {"doc": first["id"], "start_line": 3}),
        ("read_document", {"doc": first["id"]}),
        ("search_text", {"query": "signal"}),
    ]
    scripted["citation_ids"] = [w["id"], first["id"], first["id"], second["id"], third["id"], "ent_foreign"]
    path = f"{API}/authoring/sessions/{sid}/messages"
    response = client.post(path, json={"content": "Which records did you consult?", "mode": "ask"})
    assert response.status_code == 200, response.text
    citations = response.json()["message"]["citations"]
    assert len(citations) == len({c["id"] for c in citations}) and all(len(c["excerpt"]) <= 200 for c in citations)
    cited = {c["id"]: c["excerpt"] for c in citations}
    assert {w["id"], first["id"], second["id"]} <= cited.keys() and "ent_foreign" not in cited
    if authoring_strategy == "progressive":
        assert third["id"] not in cited and cited[first["id"]] == "Read this exact line."
        scripted["reads"] = []
        response = client.post(path, json={"content": "Check the charts.", "entity_id": first["id"], "mode": "ask"})
        assert response.status_code == 200, response.text
        assert [c["id"] for c in response.json()["message"]["citations"]] == [w["id"]]


def test_model_without_tools_uses_static_context_and_records_the_effective_strategy(
    client, authoring_strategy, monkeypatch
):
    from dataclasses import replace
    from fireside_agents.instance import AgentInstance

    router = client.container.gateway.router
    resolve = router.resolve
    monkeypatch.setattr(router, "resolve", lambda *args: replace(resolve(*args), capabilities=frozenset()))
    traces = []
    record = AgentInstance._record

    async def capture(self, trace):
        traces.append(trace)
        await record(self, trace)

    monkeypatch.setattr(AgentInstance, "_record", capture)
    w = world(client)
    item = entity(client, w["id"], body_markdown="Fallback retains this body.")
    response = client.post(
        f"{API}/worlds/{w['id']}/authoring/generate", json={"prompt": "Expand this document", "entity_id": item["id"]}
    )
    assert response.status_code == 201, response.text
    assert response.json()["operations"][0]["body_markdown"].startswith("Fallback retains this body.")
    [trace] = traces
    detail = client.get(f"{API}/agent-traces/{trace.id}").json()
    assert detail["tool_calls"] == []
    assert detail["output"]["_context"]["context_strategy"] == (
        "static(fallback)" if authoring_strategy == "progressive" else "static"
    )
    assert detail["output"]["_context"]["brief_chars"] > 0


def test_small_harness_spill_threshold_preserves_visible_read_evidence(client):
    response = client.put(
        f"{API}/agent-templates/authoring_assistant",
        json={"harness": {"spill_over_chars": 500, "spill_preview_chars": 100}},
    )
    assert response.status_code == 200, response.text
    w = world(client)
    original = "Opening" + "🍵🙂" * 1600 + "Hidden on the last page"
    doc = entity(client, w["id"], "Chronicle", body_markdown=original)
    # Drive the real harness with a deliberately curious test responder. Its second request inspects what
    # actually survived the spill capability instead of trusting the application's tool return value.
    from fireside_authoring import AuthoringOutput
    from fireside_llm import Purpose
    from fireside_authoring.offline import respond

    page = []

    def reader(messages, seed):
        returned = [
            m.content.removeprefix("[read_document] ") for m in messages if m.content.startswith("[read_document] ")
        ]
        if not returned:
            return json.dumps({"tool_name": "read_document", "arguments": {"doc": doc["id"]}})
        page.append(returned[-1])
        return AuthoringOutput(answer="Read the first page.", citation_ids=(doc["id"],)).model_dump_json()

    sid = session(client, w["id"])["id"]
    TestProviderControl.register_responder(Purpose.authoring_chat, reader)
    try:
        result = client.post(f"{API}/authoring/sessions/{sid}/messages", json={"mode": "ask", "content": "Read it."})
    finally:
        TestProviderControl.register_responder(Purpose.authoring_chat, respond)
    assert result.status_code == 200, result.text
    [shown] = page
    assert len(shown) < 500 and "Opening" in shown and "Hidden on the last page" not in shown and "Continue at" in shown
    [cite] = result.json()["message"]["citations"]
    assert cite["id"] == doc["id"] and len(cite["excerpt"]) <= 200
    assert cite["excerpt"] in shown


def test_standalone_reads_prior_proposals_beyond_the_recent_summaries(client, scripted):
    w = world(client)
    other = world(client, "Another workspace")
    scripted["operations"] = [create_op("Foreign proposal")]
    foreign = generate(client, other["id"])
    proposals = []
    for n in range(7):
        scripted["operations"] = [create_op(f"Location {n}", body_markdown=f"Original draft {n}")]
        proposals.append(generate(client, w["id"]))
    assert client.post(f"{API}/authoring/proposals/{proposals[0]['id']}/reject").status_code == 200
    scripted["reads"] = [("get_proposal", {"id": p["id"]}) for p in (proposals[0], proposals[1], foreign)]
    generate(client, w["id"], prompt="Check both earlier drafts before adding the new location.")
    request = scripted["calls"][-1]
    assert "Original draft 0" not in request["messages"][-1].content
    archived, pending, outside = request["reads"]
    assert not archived.is_error and json.loads(archived.text)["status"] == "rejected"
    assert "+Original draft 0" in archived.text
    assert not pending.is_error and "+Original draft 1" in pending.text
    assert outside.is_error
