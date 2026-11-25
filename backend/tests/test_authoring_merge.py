"""HTTP and E2E regression tests for B2 per-document CRDT merge apply, conflict review, and PR #14 fixes."""

from __future__ import annotations

import base64
from dataclasses import replace

import pytest
from fireside_agents.loop import LoopResult
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_agents.tool_host import ToolHost
from fireside_authoring.domain.model import AuthoringAnswer
from fireside_docs.domain.collaboration import apply_update, export_updates, open_body, project, replace_markdown
from fireside_docs.domain.fork import import_update_and_project
from fireside_llm.testing import TestProviderControl
from fireside_world.application.bodies import WorldBodyService

API = "/api/v1"
WS_HEADERS = {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture(autouse=True)
def reset_test_model():
    TestProviderControl.reset()
    yield
    TestProviderControl.reset()


def world(client, name="North"):
    res = client.post(f"{API}/worlds", json={"name": name, "description": "A foggy coastal city."})
    assert res.status_code == 201, res.text
    return res.json()


def entity(client, world_id, name="Sage", **extra):
    body = extra.pop("body_markdown", "")
    res = client.post(f"{API}/worlds/{world_id}/entities", json={"name": name, "doc_type": "text", **extra})
    assert res.status_code == 201, res.text
    if body:
        edit_body(client, res.json()["id"], body)
    return res.json()


def edit_body(client, entity_id, body):
    with client.websocket_connect(f"{API}/entities/{entity_id}/body", headers=WS_HEADERS) as ws:
        ws.send_json({"type": "auth"})
        doc = open_body(ws.receive_bytes())
        vector = doc.oplog_vv
        replace_markdown(doc, body)
        ws.send_bytes(export_updates(doc, vector))
        ws.receive_bytes()


def generate(client, world_id, **body):
    res = client.post(f"{API}/worlds/{world_id}/authoring/generate", json=body)
    assert res.status_code in (200, 201), res.text
    return res.json()


def apply_proposal(client, proposal_id, body=None):
    return client.post(f"{API}/authoring/proposals/{proposal_id}/apply", json=body or {})


def get_entity(client, entity_id):
    res = client.get(f"{API}/entities/{entity_id}")
    assert res.status_code == 200, res.text
    return res.json()


def entities(client, world_id):
    return client.get(f"{API}/worlds/{world_id}/entities").json()


@pytest.fixture()
def staged(client, monkeypatch):
    client.container.config.authoring.context_strategy = "progressive"
    state: dict[str, object] = {"answer": "Review the proposed edits.", "writes": [], "citation_ids": [], "replies": []}

    async def run(self, request, capture):
        host = ToolHost.for_request(request)
        replies = [await host.call(name, args) for name, args in state["writes"]]  # type: ignore[union-attr]
        state["replies"] = replies
        output = AuthoringAnswer(answer=str(state["answer"]), citation_ids=tuple(state["citation_ids"]))  # type: ignore[arg-type]
        return LoopResult(output=output, requests=1, usage=None, messages_json=None)

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    return state


def test_merge_apply_concurrent_different_doc_and_different_paragraph_consumes_body_update(client, staged, monkeypatch):
    w = world(client)
    doc_a = entity(
        client,
        w["id"],
        "Sage",
        body_markdown="# Sage\n\nPara A about old maps.\n\nPara B about sealed scrolls.\n\nPara C about quiet towers.",
    )
    doc_b = entity(client, w["id"], "Watchtower", body_markdown="Original tower notes.")

    # Track real WorldBodyService.apply calls to verify body_update Loro delta is genuinely consumed.
    applied_deltas: list[tuple[str, int]] = []
    orig_apply = WorldBodyService.apply

    async def spy_apply(self, entity_id, update, **kwargs):
        applied_deltas.append((entity_id, len(update)))
        return await orig_apply(self, entity_id, update, **kwargs)

    monkeypatch.setattr(WorldBodyService, "apply", spy_apply)

    staged["writes"] = [
        ("read_document", {"doc": doc_a["id"]}),
        ("edit_document", {"doc": doc_a["id"], "old_string": "old maps", "new_string": "star charts"}),
    ]
    prop1 = generate(client, w["id"], entity_id=doc_a["id"], prompt="Update maps.")

    # Concurrent edit to a different document (doc_b).
    edit_body(client, doc_b["id"], "Author revised tower notes.")

    # Default strategy is strict -> 409 conflict!
    assert client.container.config.authoring.apply_strategy == "strict"
    strict_res = apply_proposal(client, prop1["id"])
    assert strict_res.status_code == 409 and strict_res.json()["code"] == "E_AUTHORING_CONFLICT"

    # Under merge strategy, concurrent edit to doc_b merges cleanly and consumes body_update!
    client.container.config.authoring.apply_strategy = "merge"
    merged1 = apply_proposal(client, prop1["id"])
    assert merged1.status_code == 200, merged1.text
    assert merged1.json()["status"] == "applied"
    assert "star charts" in get_entity(client, doc_a["id"])["body_markdown"]
    assert get_entity(client, doc_b["id"])["body_markdown"] == "Author revised tower notes."
    assert any(eid == doc_a["id"] and size > 0 for eid, size in applied_deltas)

    # Same document, different paragraph: AI edits Para A while human concurrently edits Para C over live WebSocket.
    applied_deltas.clear()
    staged["writes"] = [
        ("read_document", {"doc": doc_a["id"]}),
        ("edit_document", {"doc": doc_a["id"], "old_string": "star charts", "new_string": "celestial charts"}),
    ]
    prop2 = generate(client, w["id"], entity_id=doc_a["id"], prompt="Refine Para A.")

    with client.websocket_connect(f"{API}/entities/{doc_a['id']}/body", headers=WS_HEADERS) as ws:
        ws.send_json({"type": "auth"})
        live_doc = open_body(ws.receive_bytes())
        vv = live_doc.oplog_vv
        replace_markdown(live_doc, project(live_doc).replace("quiet towers", "windy stone towers"))
        ws.send_bytes(export_updates(live_doc, vv))
        ws.receive_bytes()

        # Apply proposal under merge strategy -> live editor receives incremental Loro update!
        merged2 = apply_proposal(client, prop2["id"])
        assert merged2.status_code == 200, merged2.text
        assert merged2.json()["status"] == "applied"
        pushed_delta = ws.receive_bytes()
        apply_update(live_doc, pushed_delta)
        live_md = project(live_doc)
        assert "celestial charts" in live_md and "windy stone towers" in live_md

    saved_md = get_entity(client, doc_a["id"])["body_markdown"]
    assert "celestial charts" in saved_md and "windy stone towers" in saved_md
    assert any(eid == doc_a["id"] and size > 0 for eid, size in applied_deltas)


def test_merge_apply_same_container_conflict_returns_needs_review_and_supports_all_resolutions(client, staged):
    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    doc_a = entity(
        client,
        w["id"],
        "Sage",
        body_markdown="# Sage\n\nPara A about old maps.\n\nPara B about sealed scrolls.",
    )
    doc_b = entity(client, w["id"], "CleanDoc", body_markdown="Initial clean note.")

    # Proposal edits both doc_a (Para B) and doc_b.
    staged["writes"] = [
        ("read_document", {"doc": doc_a["id"]}),
        ("read_document", {"doc": doc_b["id"]}),
        ("edit_document", {"doc": doc_a["id"], "old_string": "sealed scrolls", "new_string": "forbidden scrolls"}),
        (
            "edit_document",
            {"doc": doc_b["id"], "old_string": "Initial clean note.", "new_string": "Revised clean note."},
        ),
    ]
    prop = generate(client, w["id"], prompt="Edit both documents.")
    ops = prop["operations"]
    idx_a = next(i for i, op in enumerate(ops) if op["entity_id"] == doc_a["id"])
    idx_b = next(i for i, op in enumerate(ops) if op["entity_id"] == doc_b["id"])

    # Human concurrently edits the EXACT SAME paragraph (Para B) in doc_a -> LoroText container overlap!
    edit_body(
        client,
        doc_a["id"],
        "# Sage\n\nPara A about old maps.\n\nPara B about dusty scrolls.",
    )

    # First apply detects conflict on doc_a, leaves live docs untouched (no silent interleaving!), marks needs_review.
    review = apply_proposal(
        client, prop["id"], {"operation_indexes": [idx_a, idx_b], "expected_revision": prop["revision"]}
    )
    assert review.status_code == 200, review.text
    review_data = review.json()
    assert review_data["status"] == "pending"
    assert review_data["revision"] == prop["revision"] + 1
    assert review_data["operations"][idx_a]["merge_status"] == "needs_review"
    assert review_data["operations"][idx_b]["merge_status"] == "clean"
    conflict = review_data["operations"][idx_a]["conflict"]
    assert conflict["reason"] == "body_conflict"
    assert conflict["conflicting_fields"] == ["body_markdown"]
    assert "sealed scrolls" in conflict["base"]["body_markdown"]
    assert "forbidden scrolls" in conflict["ours"]["body_markdown"]
    assert "dusty scrolls" in conflict["theirs"]["body_markdown"]
    assert conflict["current_fingerprint"]
    # Live doc A must NOT be silently interleaved and doc B must NOT be mutated before confirmation.
    assert "dusty scrolls" in get_entity(client, doc_a["id"])["body_markdown"]
    assert "forbidden" not in get_entity(client, doc_a["id"])["body_markdown"]
    assert get_entity(client, doc_b["id"])["body_markdown"] == "Initial clean note."

    # Conflict state persists across GET reloads with zero DB migration.
    reloaded = client.get(f"{API}/authoring/proposals/{prop['id']}").json()
    assert reloaded["operations"][idx_a]["merge_status"] == "needs_review"
    assert reloaded["operations"][idx_a]["conflict"]["reason"] == "body_conflict"

    # 1. Partial apply ONLY the clean doc B -> succeeds cleanly, leaving doc A intact!
    partial = apply_proposal(
        client,
        prop["id"],
        {"operation_indexes": [idx_b], "expected_revision": review_data["revision"]},
    )
    assert partial.status_code == 200, partial.text
    assert partial.json()["status"] == "applied"
    assert partial.json()["applied_operation_indexes"] == [idx_b]
    assert get_entity(client, doc_b["id"])["body_markdown"] == "Revised clean note."
    assert "dusty scrolls" in get_entity(client, doc_a["id"])["body_markdown"]

    # 2. Test keep_current, use_proposal, manual, and stale expected_fingerprint on fresh conflicting proposals.
    for choice, expected_substring in (
        ("keep_current", "human variant"),
        ("use_proposal", "ai variant"),
        ("manual", "combined human and ai variant"),
    ):
        edit_body(client, doc_a["id"], "# Sage\n\nBase line here.")
        staged["writes"] = [
            ("read_document", {"doc": doc_a["id"]}),
            ("edit_document", {"doc": doc_a["id"], "old_string": "Base line here.", "new_string": "ai variant."}),
        ]
        p = generate(client, w["id"], entity_id=doc_a["id"], prompt=f"Test {choice}.")
        edit_body(client, doc_a["id"], "# Sage\n\nhuman variant.")
        flagged = apply_proposal(client, p["id"], {"expected_revision": p["revision"]}).json()
        assert flagged["status"] == "pending" and flagged["operations"][0]["merge_status"] == "needs_review"
        fp = flagged["operations"][0]["conflict"]["current_fingerprint"]

        if choice == "manual":
            # Stale expected_fingerprint must re-trigger needs_review instead of silently overwriting a newer edit!
            edit_body(client, doc_a["id"], "# Sage\n\nnewer human edit.")
            stale_try = apply_proposal(
                client,
                p["id"],
                {
                    "expected_revision": flagged["revision"],
                    "resolutions": [
                        {
                            "operation_index": 0,
                            "choice": "manual",
                            "expected_fingerprint": fp,
                            "body_markdown": "# Sage\n\ncombined human and ai variant.",
                        }
                    ],
                },
            ).json()
            assert stale_try["status"] == "pending"
            assert "newer human edit" in stale_try["operations"][0]["conflict"]["theirs"]["body_markdown"]
            flagged = stale_try
            fp = flagged["operations"][0]["conflict"]["current_fingerprint"]

        resolution = {"operation_index": 0, "choice": choice, "expected_fingerprint": fp}
        if choice == "manual":
            resolution["body_markdown"] = "# Sage\n\ncombined human and ai variant."
        resolved = apply_proposal(
            client,
            p["id"],
            {"expected_revision": flagged["revision"], "resolutions": [resolution]},
        )
        assert resolved.status_code == 200, resolved.text
        body_json = resolved.json()
        assert body_json["status"] == "applied"
        if choice == "keep_current":
            assert body_json["applied_operation_indexes"] == []
        else:
            assert body_json["applied_operation_indexes"] == [0]
        assert expected_substring in get_entity(client, doc_a["id"])["body_markdown"]


def test_merge_apply_metadata_fields_disjoint_merge_and_same_field_conflict(client, staged):
    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    doc = entity(
        client,
        w["id"],
        "Mara",
        summary="Original summary",
        aliases=["Captain"],
        attributes={"hp": 10, "role": "ally"},
    )

    # Disjoint field + attribute edits merge cleanly.
    staged["writes"] = [
        ("read_document", {"doc": doc["id"], "start_line": 1}),
        ("set_document_fields", {"doc": doc["id"], "summary": "AI summary", "attributes": {"hp": 14}}),
    ]
    prop1 = generate(client, w["id"], entity_id=doc["id"], prompt="Update summary and hp.")
    patch_live = client.patch(
        f"{API}/entities/{doc['id']}",
        json={"aliases": ["Harbor Captain"], "attributes": {"hp": 10, "role": "rival"}},
    )
    assert patch_live.status_code == 200, patch_live.text
    merged = apply_proposal(client, prop1["id"])
    assert merged.status_code == 200 and merged.json()["status"] == "applied"
    after = get_entity(client, doc["id"])
    assert after["summary"] == "AI summary"
    assert after["aliases"] == ["Harbor Captain"]
    assert after["attributes"] == {"hp": 14, "role": "rival"}

    # Same field + same attribute key modified by both sides -> needs_review conflict!
    staged["writes"] = [
        ("read_document", {"doc": doc["id"], "start_line": 1}),
        ("set_document_fields", {"doc": doc["id"], "summary": "AI v2", "attributes": {"hp": 20}}),
    ]
    prop2 = generate(client, w["id"], entity_id=doc["id"], prompt="Update summary and hp again.")
    assert (
        client.patch(
            f"{API}/entities/{doc['id']}",
            json={"summary": "Human v2", "attributes": {"hp": 18, "role": "rival"}},
        ).status_code
        == 200
    )
    flagged = apply_proposal(client, prop2["id"]).json()
    assert flagged["status"] == "pending" and flagged["operations"][0]["merge_status"] == "needs_review"
    conflict = flagged["operations"][0]["conflict"]
    assert conflict["reason"] == "field_conflict"
    assert set(conflict["conflicting_fields"]) == {"summary", "attributes"}
    assert conflict["base"]["summary"] == "AI summary"
    assert conflict["ours"]["summary"] == "AI v2"
    assert conflict["theirs"]["summary"] == "Human v2"

    resolved = apply_proposal(
        client,
        prop2["id"],
        {
            "expected_revision": flagged["revision"],
            "resolutions": [
                {
                    "operation_index": 0,
                    "choice": "manual",
                    "summary": "Merged summary",
                    "attributes": {"hp": 19, "role": "rival"},
                }
            ],
        },
    )
    assert resolved.status_code == 200 and resolved.json()["status"] == "applied"
    final_doc = get_entity(client, doc["id"])
    assert final_doc["summary"] == "Merged summary" and final_doc["attributes"] == {"hp": 19, "role": "rival"}


def test_merge_apply_tree_ops_disjoint_replay_and_same_node_conflict(client, staged):
    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    alpha = entity(client, w["id"], "Alpha", body_markdown="Alpha doc.")
    beta = entity(client, w["id"], "Beta", body_markdown="Beta doc.")

    # Disjoint tree merge: AI creates folder Orders and moves Alpha into it; human concurrently adds Harbor + Delta.
    staged["writes"] = [
        ("list_folder", {}),
        (
            "edit_tree",
            {
                "operations": [
                    {"op": "create_folder", "name": "Orders", "parent": ""},
                    {"op": "move", "items": [alpha["id"]], "to": "new_folder:1"},
                ]
            },
        ),
    ]
    prop1 = generate(client, w["id"], prompt="Move Alpha into Orders.")

    # Human adds folder Harbor and creates Delta inside Harbor concurrently.
    cur_tree = client.get(f"{API}/worlds/{w['id']}").json()["file_tree"]
    harbor_folder = {"id": "fld_harbor", "kind": "folder", "name": "Harbor", "parent_id": None}
    assert client.patch(f"{API}/worlds/{w['id']}", json={"file_tree": [*cur_tree, harbor_folder]}).status_code == 200
    delta = entity(client, w["id"], "Delta", parent_id="fld_harbor")

    merged = apply_proposal(client, prop1["id"])
    assert merged.status_code == 200 and merged.json()["status"] == "applied"
    world_after = client.get(f"{API}/worlds/{w['id']}").json()
    folders = {n["name"]: n["id"] for n in world_after["file_tree"] if n["kind"] == "folder"}
    parents = {n["id"]: n["parent_id"] for n in world_after["file_tree"] if n["kind"] == "file"}
    assert "Orders" in folders and "Harbor" in folders
    assert parents[alpha["id"]] == folders["Orders"]
    assert parents[delta["id"]] == folders["Harbor"]
    assert parents[beta["id"]] is None

    # Same-node tree conflict: AI moves Beta to Orders while human concurrently moves Beta to Harbor!
    staged["writes"] = [
        ("list_folder", {}),
        (
            "edit_tree",
            {
                "operations": [
                    {"op": "move", "items": [beta["id"]], "to": folders["Orders"]},
                ]
            },
        ),
    ]
    prop2 = generate(client, w["id"], prompt="Move Beta into Orders.")

    tree_before_human = client.get(f"{API}/worlds/{w['id']}").json()["file_tree"]
    human_moved = [{**n, "parent_id": folders["Harbor"]} if n["id"] == beta["id"] else n for n in tree_before_human]
    assert client.patch(f"{API}/worlds/{w['id']}", json={"file_tree": human_moved}).status_code == 200

    flagged = apply_proposal(client, prop2["id"]).json()
    assert flagged["status"] == "pending" and flagged["operations"][0]["merge_status"] == "needs_review"
    tree_conflict = flagged["operations"][0]["conflict"]
    assert tree_conflict["reason"] == "tree_conflict"
    assert tree_conflict["conflicting_fields"] == ["file_tree"]
    assert (
        tree_conflict["base"]["file_tree"]
        and tree_conflict["ours"]["file_tree"]
        and tree_conflict["theirs"]["file_tree"]
    )

    # Human also adds Echo concurrently, then chooses use_proposal on tree conflict -> Echo must NOT be dropped!
    echo = entity(client, w["id"], "Echo")
    resolved = apply_proposal(
        client,
        prop2["id"],
        {
            "expected_revision": flagged["revision"],
            "resolutions": [{"operation_index": 0, "choice": "use_proposal"}],
        },
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "applied"
    final_tree = client.get(f"{API}/worlds/{w['id']}").json()["file_tree"]
    final_parents = {n["id"]: n["parent_id"] for n in final_tree if n["kind"] == "file"}
    assert final_parents[beta["id"]] == folders["Orders"]
    assert echo["id"] in final_parents


def test_merge_apply_remaps_new_temp_id_links_in_body_update(client, staged):
    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    alpha = entity(client, w["id"], "Alpha", body_markdown="First paragraph.\n\nSecond paragraph.")

    staged["writes"] = [
        ("read_document", {"doc": alpha["id"]}),
        ("create_document", {"name": "Arcane Order", "doc_type": "text", "content": "Secret guild."}),
        ("insert_text", {"doc": alpha["id"], "text": "Allied with [[Arcane Order]].", "position": "end"}),
    ]
    prop = generate(client, w["id"], prompt="Create Arcane Order and link Alpha.")

    # Concurrently edit First paragraph of Alpha!
    edit_body(client, alpha["id"], "First paragraph revised.\n\nSecond paragraph.")

    merged = apply_proposal(client, prop["id"])
    assert merged.status_code == 200, merged.text
    assert merged.json()["status"] == "applied"

    all_docs = {d["name"]: d["id"] for d in entities(client, w["id"])}
    order_id = all_docs["Arcane Order"]
    alpha_body = get_entity(client, alpha["id"])["body_markdown"]
    assert "First paragraph revised." in alpha_body and "[[Arcane Order]]" in alpha_body

    # Verify the underlying Loro AST wikiReference entityId was remapped from "new:1" to the real order_id!
    from fireside_docs.domain.collaboration import read_document

    stored = client.portal.call(client.container.repos.document_bodies.load_body, alpha["id"])
    assert stored is not None
    ast = read_document(open_body(stored.snapshot, stored.updates))
    wiki_ids = []

    def walk(node):
        if node.type == "wikiReference":
            wiki_ids.append(node.attr("entityId"))
        for child in node.content:
            walk(child)

    walk(ast)
    assert wiki_ids == [order_id]


def test_patch_empty_stored_body_initializes_baseline_and_bad_frontiers_returns_conflict(client, staged):
    from fireside_store.orm.transaction import transaction_scope

    w = world(client)
    doc = entity(client, w["id"], "Unseeded", body_markdown="# Unseeded\n\nOriginal paragraph.")

    # Simulate a document row with no stored Loro snapshot (body_loro = b"").
    async def clear_loro():
        async with transaction_scope():
            await client.container.repos.document_bodies.save_snapshot(
                doc["id"], b"", "# Unseeded\n\nOriginal paragraph."
            )

    client.portal.call(clear_loro)
    stored_before = client.portal.call(client.container.repos.document_bodies.load_body, doc["id"])
    assert stored_before is not None and stored_before.snapshot == b"" and stored_before.updates == ()

    staged["writes"] = [
        ("read_document", {"doc": doc["id"]}),
        ("edit_document", {"doc": doc["id"], "old_string": "Original paragraph.", "new_string": "AI paragraph."}),
    ]
    prop = generate(client, w["id"], entity_id=doc["id"], prompt="Edit unseeded doc.")

    # PATCH the pending proposal -> must initialize baseline cleanly and return 200 (never raw 400)!
    edited_op = {**prop["operations"][0], "body_markdown": "# Unseeded\n\nAuthor revised paragraph."}
    patched = client.patch(
        f"{API}/authoring/proposals/{prop['id']}",
        json={"operations": [edited_op], "expected_revision": prop["revision"]},
    )
    assert patched.status_code == 200, patched.text

    stored_after = client.portal.call(client.container.repos.document_bodies.load_body, doc["id"])
    assert stored_after is not None and stored_after.snapshot
    reloaded = client.portal.call(client.container.repos.authoring_proposals.get, prop["id"])
    assert (
        import_update_and_project(
            stored_after.snapshot,
            stored_after.updates,
            base64.b64decode(reloaded.operations[0].body_update),
        )
        == "# Unseeded\n\nAuthor revised paragraph."
    )

    # Corrupt stored body_base with foreign frontiers -> PATCH returns actionable 409 conflict, never raw 400!
    foreign = open_body()
    foreign.peer_id = 777
    replace_markdown(foreign, "Foreign history")
    bad_base = base64.b64encode(foreign.oplog_frontiers.encode()).decode("ascii")

    async def corrupt_base():
        async with transaction_scope():
            cur = await client.container.repos.authoring_proposals.get(prop["id"])
            assert cur is not None
            broken_ops = (cur.operations[0].model_copy(update={"body_base": bad_base}),)
            await client.container.repos.authoring_proposals.update_pending(
                replace(cur, operations=broken_ops), expected_revision=cur.revision
            )

    client.portal.call(corrupt_base)
    bad_patch = client.patch(
        f"{API}/authoring/proposals/{prop['id']}",
        json={
            "operations": [{**patched.json()["operations"][0], "body_markdown": "# Unseeded\n\nAnother edit."}],
            "expected_revision": patched.json()["revision"],
        },
    )
    assert bad_patch.status_code == 409 and bad_patch.json()["code"] == "E_AUTHORING_CONFLICT"


def test_progressive_to_proposal_validation_failure_preserves_session_reply_answer(client, staged, monkeypatch):
    from fireside_authoring.application.staging import StagingArea
    from fireside_kernel.errors import ValidationError

    w = world(client)
    doc = entity(client, w["id"], "Notes", body_markdown="Original note.")
    s = client.post(f"{API}/worlds/{w['id']}/authoring/sessions", json={"title": "Keep answer"}).json()

    staged["answer"] = "Here is my full explanation even if proposal compilation fails."
    staged["writes"] = [
        ("read_document", {"doc": doc["id"]}),
        ("edit_document", {"doc": doc["id"], "old_string": "Original note.", "new_string": "Updated note."}),
    ]

    def fail_compile(self, *args, **kwargs):
        raise ValidationError("Injected post-loop compilation failure")

    monkeypatch.setattr(StagingArea, "to_proposal", fail_compile)
    res = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages",
        json={"content": "Revise notes", "mode": "edit", "entity_id": doc["id"]},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["proposal"] is None
    assert payload["message"]["content"] == "Here is my full explanation even if proposal compilation fails."


def test_srd_1169_progressive_edit_concurrent_human_edit_and_merge_apply_e2e(client):
    assert client.post(f"{API}/play/samples/sunken-belfry").status_code == 201
    wid = next(w["id"] for w in client.get(f"{API}/worlds").json() if w["rules"] == "dnd5e_srd")
    directory = client.get(f"{API}/worlds/{wid}/document-directory").json()
    assert len(directory) == 1169
    sage_id = next(doc["id"] for doc in directory if doc["name"] == "Sage")
    acolyte_id = next(doc["id"] for doc in directory if doc["name"] == "Acolyte")

    client.container.config.authoring.context_strategy = "progressive"
    client.container.config.authoring.apply_strategy = "strict"

    # Offline responder runs real progressive tools (read_document -> insert_text -> edit_document) on Sage!
    prop = generate(client, wid, entity_id=sage_id, prompt="Expand Sage background.")
    assert prop["status"] == "pending" and prop["operations"][0]["entity_id"] == sage_id

    # Concurrently edit an earlier paragraph of Sage AND edit another SRD document (Acolyte)!
    sage_before = get_entity(client, sage_id)["body_markdown"]
    sage_lines = sage_before.split("\n\n")
    assert len(sage_lines) >= 2
    sage_human = "\n\n".join([sage_lines[0], sage_lines[1] + " (Author concurrent note)", *sage_lines[2:]])
    edit_body(client, sage_id, sage_human)
    acolyte_before = get_entity(client, acolyte_id)["body_markdown"]
    edit_body(client, acolyte_id, acolyte_before + "\n\nAuthor note on Acolyte.")

    # Strict strategy rejects due to workspace revision drift.
    assert apply_proposal(client, prop["id"]).status_code == 409

    # Merge strategy merges Sage's body_update cleanly while keeping both human edits!
    client.container.config.authoring.apply_strategy = "merge"
    merged = apply_proposal(client, prop["id"])
    assert merged.status_code == 200, merged.text
    assert merged.json()["status"] == "applied"
    sage_after = get_entity(client, sage_id)["body_markdown"]
    assert "(Author concurrent note)" in sage_after
    assert "Local residents remember the incident." in sage_after
    assert "Author note on Acolyte." in get_entity(client, acolyte_id)["body_markdown"]


def test_use_proposal_conflict_resolution_preserves_non_conflicting_concurrent_edits(client, staged):
    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    base_md = "# Sage\n\nPara A about old maps.\n\nPara B about sealed scrolls.\n\nPara C about quiet towers."
    doc = entity(client, w["id"], "Sage", body_markdown=base_md)

    # Proposal modifies only Para B.
    staged["writes"] = [
        ("read_document", {"doc": doc["id"]}),
        ("edit_document", {"doc": doc["id"], "old_string": "sealed scrolls", "new_string": "forbidden scrolls"}),
    ]
    prop = generate(client, w["id"], entity_id=doc["id"], prompt="Revise Para B.")

    # Human concurrently edits Para A (non-conflicting), Para B (conflicting), AND appends Para D (non-conflicting).
    human_md = (
        "# Sage\n\nPara A about harbor charts.\n\nPara B about dusty scrolls.\n\n"
        "Para C about quiet towers.\n\nPara D added by author."
    )
    edit_body(client, doc["id"], human_md)

    flagged = apply_proposal(client, prop["id"], {"expected_revision": prop["revision"]}).json()
    assert flagged["status"] == "pending"
    assert flagged["operations"][0]["merge_status"] == "needs_review"
    fp = flagged["operations"][0]["conflict"]["current_fingerprint"]

    # Choose use_proposal -> Para B takes proposal version, while human edits in Para A and Para D MUST survive!
    resolved = apply_proposal(
        client,
        prop["id"],
        {
            "expected_revision": flagged["revision"],
            "resolutions": [{"operation_index": 0, "choice": "use_proposal", "expected_fingerprint": fp}],
        },
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "applied"
    final_md = get_entity(client, doc["id"])["body_markdown"]
    assert "Para A about harbor charts." in final_md
    assert "Para B about forbidden scrolls." in final_md
    assert "dusty scrolls" not in final_md
    assert "Para C about quiet towers." in final_md
    assert "Para D added by author." in final_md

    # Static fallback proposal (no body_base/body_update) with use_proposal also preserves non-conflicting paragraphs.
    from fireside_authoring.application import AuthoringService
    from fireside_authoring.domain.model import BeforeState, Operation, Proposal
    from fireside_kernel.ids import new_authoring_proposal_id
    from fireside_store.orm.transaction import transaction_scope

    edit_body(client, doc["id"], base_md)
    static_prop_id = new_authoring_proposal_id()
    static_op = Operation(
        action="update_entity",
        entity_id=doc["id"],
        body_markdown=base_md.replace("sealed scrolls", "static proposal scrolls"),
        before=BeforeState(name="Sage", body_markdown=base_md),
    )

    async def save_static():
        async with transaction_scope():
            svc = await client.container.load(AuthoringService)
            snap = await svc.snapshot(w["id"])
            await client.container.repos.authoring_proposals.add(
                Proposal(
                    id=static_prop_id,
                    world_id=w["id"],
                    module_id=None,
                    target=None,
                    session_id=None,
                    status="pending",
                    summary="Static body edit",
                    operations=(static_op,),
                    citations=(),
                    base_revision=snap.revision,
                    created_at=client.container.clock.now(),
                )
            )

    client.portal.call(save_static)
    edit_body(
        client, doc["id"], base_md.replace("old maps", "author static maps").replace("sealed scrolls", "author B")
    )
    static_flagged = apply_proposal(client, static_prop_id).json()
    assert static_flagged["status"] == "pending" and static_flagged["operations"][0]["merge_status"] == "needs_review"
    static_done = apply_proposal(
        client,
        static_prop_id,
        {
            "expected_revision": static_flagged["revision"],
            "resolutions": [{"operation_index": 0, "choice": "use_proposal"}],
        },
    )
    assert static_done.status_code == 200, static_done.text
    static_final = get_entity(client, doc["id"])["body_markdown"]
    assert "author static maps" in static_final
    assert "static proposal scrolls" in static_final
    assert "author B" not in static_final


def test_merge_apply_toctou_frontiers_mismatch_returns_conflict_without_interleaving(client, staged, monkeypatch):
    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    doc = entity(client, w["id"], "Tower", body_markdown="Para A base.\n\nPara B base.")

    staged["writes"] = [
        ("read_document", {"doc": doc["id"]}),
        ("edit_document", {"doc": doc["id"], "old_string": "Para A base.", "new_string": "Para A proposal."}),
    ]
    prop = generate(client, w["id"], entity_id=doc["id"], prompt="Edit Para A.")

    # Inject a concurrent write directly into the live Loro document AFTER plan_merge finishes, right before apply!
    orig_apply = WorldBodyService.apply
    injected = False

    async def race_apply(self, entity_id, update, **kwargs):
        nonlocal injected
        if not injected and entity_id == doc["id"]:
            injected = True
            await self.docs.replace(entity_id, "Para A concurrent race.\n\nPara B base.")
        return await orig_apply(self, entity_id, update, **kwargs)

    monkeypatch.setattr(WorldBodyService, "apply", race_apply)

    raced = apply_proposal(client, prop["id"])
    assert raced.status_code == 409, raced.text
    assert raced.json()["code"] == "E_AUTHORING_CONFLICT"
    # Transaction rolled back cleanly: proposal stays pending and body was NOT interleaved!
    reloaded = client.get(f"{API}/authoring/proposals/{prop['id']}").json()
    assert reloaded["status"] == "pending"
    assert "Para A proposal." not in get_entity(client, doc["id"])["body_markdown"]


def test_merge_apply_validates_malformed_operations_like_strict_mode(client):
    from fireside_authoring.application import AuthoringService
    from fireside_authoring.domain.model import Operation, Proposal
    from fireside_kernel.ids import new_authoring_proposal_id
    from fireside_store.orm.transaction import transaction_scope

    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    doc = entity(client, w["id"], "Guard", body_markdown="Base body.")

    bad_module_prop = new_authoring_proposal_id()
    bad_name_prop = new_authoring_proposal_id()

    async def seed_malformed():
        async with transaction_scope():
            svc = await client.container.load(AuthoringService)
            snap = await svc.snapshot(w["id"])
            await client.container.repos.authoring_proposals.add(
                Proposal(
                    id=bad_module_prop,
                    world_id=w["id"],
                    module_id=None,
                    target=None,
                    session_id=None,
                    status="pending",
                    summary="Malformed module op on world",
                    operations=(Operation(action="update_module", name="Wrong scope"),),
                    citations=(),
                    base_revision=snap.revision,
                    created_at=client.container.clock.now(),
                )
            )
            await client.container.repos.authoring_proposals.add(
                Proposal(
                    id=bad_name_prop,
                    world_id=w["id"],
                    module_id=None,
                    target=None,
                    session_id=None,
                    status="pending",
                    summary="Blank name",
                    operations=(Operation(action="update_entity", entity_id=doc["id"], name="   "),),
                    citations=(),
                    base_revision=snap.revision,
                    created_at=client.container.clock.now(),
                )
            )

    client.portal.call(seed_malformed)
    res1 = apply_proposal(client, bad_module_prop)
    assert res1.status_code == 400, res1.text
    res2 = apply_proposal(client, bad_name_prop)
    assert res2.status_code == 400, res2.text


def test_use_proposal_with_single_created_entity_binds_wiki_reference_to_real_id(client, staged):
    from fireside_docs.domain.collaboration import read_document

    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    alpha = entity(client, w["id"], "Alpha", body_markdown="Para A original.\n\nPara B mentions old guild.")

    staged["writes"] = [
        ("read_document", {"doc": alpha["id"]}),
        ("create_document", {"name": "Arcane Order", "doc_type": "text", "content": "Hidden guild."}),
        (
            "edit_document",
            {"doc": alpha["id"], "old_string": "old guild", "new_string": "[[Arcane Order]]"},
        ),
    ]
    prop = generate(client, w["id"], prompt="Create Arcane Order and link in Para B.")
    ops = prop["operations"]
    idx_update = next(i for i, op in enumerate(ops) if op["action"] == "update_entity")

    # Concurrently edit BOTH Para A (non-conflicting) and Para B (conflicting).
    edit_body(client, alpha["id"], "Para A human revised.\n\nPara B mentions northern guild.")

    flagged = apply_proposal(client, prop["id"]).json()
    assert flagged["status"] == "pending"
    assert flagged["operations"][idx_update]["merge_status"] == "needs_review"
    fp = flagged["operations"][idx_update]["conflict"]["current_fingerprint"]

    resolved = apply_proposal(
        client,
        prop["id"],
        {
            "expected_revision": flagged["revision"],
            "resolutions": [{"operation_index": idx_update, "choice": "use_proposal", "expected_fingerprint": fp}],
        },
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "applied"

    all_docs = {d["name"]: d["id"] for d in entities(client, w["id"])}
    order_id = all_docs["Arcane Order"]
    alpha_md = get_entity(client, alpha["id"])["body_markdown"]
    assert "Para A human revised." in alpha_md
    assert "[[Arcane Order]]" in alpha_md
    assert "northern guild" not in alpha_md

    stored = client.portal.call(client.container.repos.document_bodies.load_body, alpha["id"])
    assert stored is not None
    ast = read_document(open_body(stored.snapshot, stored.updates))
    wiki_ids: list[object] = []

    def walk(node):
        if node.type == "wikiReference":
            wiki_ids.append(node.attr("entityId"))
        for child in node.content:
            walk(child)

    walk(ast)
    assert wiki_ids == [order_id]


def test_merge_apply_rename_only_relaxes_toctou_for_rename_affected_documents(client, staged, monkeypatch):
    from fireside_world.application import EntityService

    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    doc_a = entity(client, w["id"], "OldGuild", body_markdown="Guild charter.")
    doc_b = entity(
        client,
        w["id"],
        "Referrer",
        body_markdown="Allied with [[OldGuild]].\n\nSecond paragraph.",
    )
    doc_c = entity(client, w["id"], "Unrelated", body_markdown="Para 1.\n\nPara 2.")

    # Proposal: 1) rename DocA -> NewGuild, 2) edit DocB (links to OldGuild), 3) edit DocC (unrelated).
    staged["writes"] = [
        ("read_document", {"doc": doc_a["id"], "start_line": 1}),
        ("read_document", {"doc": doc_b["id"]}),
        ("read_document", {"doc": doc_c["id"]}),
        ("set_document_fields", {"doc": doc_a["id"], "name": "NewGuild"}),
        ("edit_document", {"doc": doc_b["id"], "old_string": "Second paragraph.", "new_string": "Second revised."}),
        ("edit_document", {"doc": doc_c["id"], "old_string": "Para 2.", "new_string": "Para 2 revised."}),
    ]
    prop = generate(client, w["id"], prompt="Rename OldGuild and update Referrer and Unrelated.")

    # 1. Inject a concurrent Loro write on UNRELATED DocC right before DocC's delta apply.
    # Because DocC was NOT affected by DocA's rename propagation, its TOCTOU guard MUST still fire (409)!
    orig_body_apply = WorldBodyService.apply
    raced_delta = False

    async def race_unrelated_delta(self, entity_id, update, **kwargs):
        nonlocal raced_delta
        if not raced_delta and entity_id == doc_c["id"]:
            raced_delta = True
            await self.docs.replace(entity_id, "Para 1.\n\nPara 2 concurrent race.")
        return await orig_body_apply(self, entity_id, update, **kwargs)

    monkeypatch.setattr(WorldBodyService, "apply", race_unrelated_delta)
    raced = apply_proposal(client, prop["id"])
    assert raced.status_code == 409 and raced.json()["code"] == "E_AUTHORING_CONFLICT"
    # Whole transaction rolled back: DocA kept its old name, DocB kept [[OldGuild]], proposal stayed pending.
    assert get_entity(client, doc_a["id"])["name"] == "OldGuild"
    assert "[[OldGuild]]" in get_entity(client, doc_b["id"])["body_markdown"]
    assert client.get(f"{API}/authoring/proposals/{prop['id']}").json()["status"] == "pending"

    # 2. Without the race on DocC, apply succeeds: DocB's TOCTOU was relaxed because rename propagated to it,
    # keeping both [[NewGuild]] and DocB's body delta, while DocC applies cleanly with its guard intact.
    monkeypatch.setattr(WorldBodyService, "apply", orig_body_apply)
    applied = apply_proposal(client, prop["id"])
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied"
    assert get_entity(client, doc_a["id"])["name"] == "NewGuild"
    doc_b_after = get_entity(client, doc_b["id"])["body_markdown"]
    assert "[[NewGuild]]" in doc_b_after and "Second revised." in doc_b_after
    assert "Para 2 revised." in get_entity(client, doc_c["id"])["body_markdown"]

    # 3. Same scoped TOCTOU guarantee on replace/field update path (expected_fingerprint) for an unrelated doc.
    staged["writes"] = [
        ("read_document", {"doc": doc_a["id"], "start_line": 1}),
        ("read_document", {"doc": doc_c["id"], "start_line": 1}),
        ("set_document_fields", {"doc": doc_a["id"], "name": "FinalGuild"}),
        ("set_document_fields", {"doc": doc_c["id"], "summary": "AI summary"}),
    ]
    prop_fp = generate(client, w["id"], prompt="Rename again and update unrelated summary.")

    orig_update_entity = EntityService.update_entity
    raced_fp = False

    async def race_unrelated_fingerprint(self, entity_id, **kwargs):
        nonlocal raced_fp
        if not raced_fp and entity_id == doc_c["id"]:
            raced_fp = True
            current = await self.entities.get(entity_id)
            assert current is not None
            await self.entities.save(replace(current, summary="Concurrent live summary"))
        return await orig_update_entity(self, entity_id, **kwargs)

    monkeypatch.setattr(EntityService, "update_entity", race_unrelated_fingerprint)
    raced2 = apply_proposal(client, prop_fp["id"])
    assert raced2.status_code == 409 and raced2.json()["code"] == "E_AUTHORING_CONFLICT"
    assert get_entity(client, doc_a["id"])["name"] == "NewGuild"
    assert get_entity(client, doc_c["id"])["summary"] == ""


def test_merge_apply_rename_keeps_toctou_for_unrelated_unbound_links_and_rename_affected_docs(
    client, staged, monkeypatch
):
    from fireside_docs.domain.collaboration import initial_body_state

    client.container.config.authoring.apply_strategy = "merge"
    w = world(client)
    doc_a = entity(client, w["id"], "OldGuild", body_markdown="Guild charter.")
    doc_b = entity(
        client,
        w["id"],
        "Referrer",
        body_markdown="Allied with [[OldGuild]].\n\nSecond paragraph.",
    )
    # Create Unrelated with an UNBOUND wikiReference [[OtherTarget]] before OtherTarget exists.
    doc_c = entity(
        client,
        w["id"],
        "Unrelated",
        body_markdown="Mentions [[OtherTarget]].\n\nPara 2.",
    )
    # Create OtherTarget afterwards without running sync_container_links on doc_c so [[OtherTarget]] stays unbound.
    entity(client, w["id"], "OtherTarget", body_markdown="Target body.")

    # Force doc_c's stored Loro snapshot to contain the unbound wikiReference (no entityId attr).
    async def _seed_unbound():
        await client.container.repos.document_bodies.save_snapshot(
            doc_c["id"],
            initial_body_state("Mentions [[OtherTarget]].\n\nPara 2."),
            "Mentions [[OtherTarget]].\n\nPara 2.",
        )

    client.portal.call(_seed_unbound)

    staged["writes"] = [
        ("read_document", {"doc": doc_a["id"], "start_line": 1}),
        ("read_document", {"doc": doc_b["id"]}),
        ("read_document", {"doc": doc_c["id"]}),
        ("set_document_fields", {"doc": doc_a["id"], "name": "NewGuild"}),
        ("edit_document", {"doc": doc_b["id"], "old_string": "Second paragraph.", "new_string": "Second revised."}),
        ("edit_document", {"doc": doc_c["id"], "old_string": "Para 2.", "new_string": "Para 2 revised."}),
    ]
    prop = generate(client, w["id"], prompt="Rename OldGuild and update Referrer and Unrelated.")

    # 1. Renaming OldGuild must NOT rebind [[OtherTarget]] in Unrelated or relax Unrelated's TOCTOU guard!
    orig_body_apply = WorldBodyService.apply
    raced_c = False

    async def race_doc_c(self, entity_id, update, **kwargs):
        nonlocal raced_c
        if not raced_c and entity_id == doc_c["id"]:
            raced_c = True
            await self.docs.replace(entity_id, "Mentions [[OtherTarget]].\n\nPara 2 concurrent race.")
        return await orig_body_apply(self, entity_id, update, **kwargs)

    monkeypatch.setattr(WorldBodyService, "apply", race_doc_c)
    res_c = apply_proposal(client, prop["id"])
    assert res_c.status_code == 409 and res_c.json()["code"] == "E_AUTHORING_CONFLICT"
    assert get_entity(client, doc_a["id"])["name"] == "OldGuild"

    # 2. Even on rename-affected DocB, a concurrent race AFTER rename propagation is STILL caught (409)!
    raced_b = False

    async def race_doc_b(self, entity_id, update, **kwargs):
        nonlocal raced_b
        if not raced_b and entity_id == doc_b["id"]:
            raced_b = True
            await self.docs.replace(entity_id, "Allied with [[NewGuild]].\n\nSecond paragraph concurrent race.")
        return await orig_body_apply(self, entity_id, update, **kwargs)

    monkeypatch.setattr(WorldBodyService, "apply", race_doc_b)
    res_b = apply_proposal(client, prop["id"])
    assert res_b.status_code == 409 and res_b.json()["code"] == "E_AUTHORING_CONFLICT"
    assert get_entity(client, doc_a["id"])["name"] == "OldGuild"

    # 3. Without any race, applying succeeds cleanly with all TOCTOU guards enforced.
    monkeypatch.setattr(WorldBodyService, "apply", orig_body_apply)
    applied = apply_proposal(client, prop["id"])
    assert applied.status_code == 200, applied.text
    assert get_entity(client, doc_a["id"])["name"] == "NewGuild"
    assert "[[NewGuild]]" in get_entity(client, doc_b["id"])["body_markdown"]
    assert "Second revised." in get_entity(client, doc_b["id"])["body_markdown"]
    assert "Para 2 revised." in get_entity(client, doc_c["id"])["body_markdown"]
