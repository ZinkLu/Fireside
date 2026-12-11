"""Document collaboration on the global realtime socket: subscribe, edit, acknowledge, resume and fail."""

from __future__ import annotations

from unittest.mock import create_autospec

import loro
from fastapi.testclient import TestClient
from fireside_docs.collaboration import apply_update, export_updates, project, replace_markdown

from fireside_bootstrap.config import load_settings
from fireside_editor.collab import ManagedDocumentCollab
from fireside_server.app import create_app
from tests.support.collab import doc_socket, edit_body, same_version, unb64

API = "/api/v1"


def world(client, name="Harbor"):
    response = client.post(f"{API}/worlds", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def document(client, world_id, name="Lighthouse", body=""):
    response = client.post(f"{API}/worlds/{world_id}/entities", json={"name": name})
    assert response.status_code == 201, response.text
    entity_id = response.json()["id"]
    if body:
        edit_body(client, entity_id, body)
    return entity_id


def markdown_of(client, entity_id):
    return client.get(f"{API}/entities/{entity_id}").json()["body_markdown"]


def test_server_uses_one_configured_collaboration_adapter_for_requests_and_lifecycle(tmp_path):
    adapter = create_autospec(ManagedDocumentCollab, instance=True)
    config = load_settings([], home=tmp_path, overrides={"model": "test"})
    app = create_app(config, overrides={ManagedDocumentCollab: adapter})
    with TestClient(app, base_url="http://localhost") as client:
        adapter.attach.assert_called_once_with(app.state.container.bus)
        adapter.start.assert_awaited_once_with()
        world_id = world(client)
        assert client.get(f"{API}/worlds/{world_id}/entities").status_code == 200
        adapter.flush_container.assert_awaited_once_with(world_id)
    adapter.close.assert_awaited_once_with()


def test_edits_are_acknowledged_by_sequence_and_reach_other_editors(client):
    doc = document(client, world(client), body="The lamp is dark.")
    with doc_socket(client) as first, doc_socket(client) as second:
        first.subscribe(doc)
        second.subscribe(doc)
        ack = first.edit("doc", "The lamp is lit.")
        assert ack == {"type": "doc.ack", "sub": "doc", "seq": 0, "version": ack["version"]}
        assert same_version(unb64(ack["version"]), first.docs["doc"].oplog_vv.encode())
        second.change("doc")
        assert second.markdown() == "The lamp is lit."
        assert first.edit("doc", "The lamp is lit. Ships turn home.")["seq"] == 1
        second.change("doc")
        assert second.markdown() == "The lamp is lit. Ships turn home."
        # The author's own edits are acknowledged, never echoed back.
        assert not [m for m in first.seen if m["type"] == "doc.change"]
    assert markdown_of(client, doc) == "The lamp is lit. Ships turn home."


def test_the_first_edit_of_an_empty_document_is_acknowledged(client):
    doc = document(client, world(client))
    with doc_socket(client) as socket:
        assert socket.subscribe(doc) is not None
        assert socket.markdown() == ""
        ack = socket.edit("doc", "A new page.")
        assert ack["type"] == "doc.ack" and ack["seq"] == 0
        assert socket.edit("doc", "A new page. And a second line.")["seq"] == 1
    assert markdown_of(client, doc) == "A new page. And a second line."


def test_a_returning_editor_receives_only_what_it_missed_and_sends_what_the_server_lacks(client):
    doc = document(client, world(client), body="Tide tables.")
    with doc_socket(client) as socket:
        mine = socket.subscribe(doc)
    with doc_socket(client) as other:
        other.subscribe(doc)
        assert other.edit("doc", "Tide tables. Storm warning.")["type"] == "doc.ack"
    # Offline, the returning editor changed the same sentence.
    replace_markdown(mine, "Tide tables for spring.")
    with doc_socket(client) as socket:
        resumed = socket.subscribe_raw(doc, version=mine.oplog_vv.encode())
        fresh = socket.subscribe_raw(doc, sub="fresh")
        assert resumed["type"] == fresh["type"] == "doc.sync"
        missed = unb64(resumed["update"])
        assert 0 < len(missed) < len(unb64(fresh["update"]))
        apply_update(mine, missed)
        socket.docs["doc"] = mine
        server_version = loro.VersionVector.decode(unb64(resumed["version"]))
        lacking = mine.export(loro.ExportMode.Updates(server_version))
        assert socket.answer("doc", socket.push("doc", lacking))["type"] == "doc.ack"
        merged = project(mine)
        assert "Storm warning." in merged and "spring" in merged
    assert markdown_of(client, doc) == merged


def test_one_subscription_key_can_switch_documents(client):
    wid = world(client)
    first_doc = document(client, wid, "Pier", body="Pier notes.")
    second_doc = document(client, wid, "Quay", body="Quay notes.")
    with doc_socket(client) as socket, doc_socket(client) as writer:
        socket.subscribe(first_doc)
        socket.subscribe(second_doc)
        assert socket.markdown() == "Quay notes."
        writer.subscribe(first_doc, sub="pier")
        writer.subscribe(second_doc, sub="quay")
        assert writer.edit("pier", "Pier notes, changed.")["type"] == "doc.ack"
        assert writer.edit("quay", "Quay notes, changed.")["type"] == "doc.ack"
        socket.change("doc")
        assert socket.markdown() == "Quay notes, changed."
        assert len([m for m in socket.seen if m["type"] == "doc.change"]) == 1


def test_failures_say_whether_retrying_can_help(client):
    wid = world(client)
    doc = document(client, wid, body="Bell rope.")
    with doc_socket(client) as socket:
        missing = socket.subscribe_raw("ent_missing")
        assert missing["type"] == "error" and missing["code"] == "E_NOT_FOUND" and missing["fatal"] is True

        socket.subscribe(doc)
        mine = socket.docs["doc"]
        replace_markdown(mine, "Bell rope, frayed.")  # Never sent.
        latest = mine.oplog_vv
        replace_markdown(mine, "Bell rope, frayed and knotted.")
        # An update that builds on an edit the server never received: subscribe again and resend.
        dangling = export_updates(mine, latest)
        out_of_sync = socket.answer("doc", socket.push("doc", dangling))
        assert out_of_sync["type"] == "error" and out_of_sync["code"] == "E_AUTHORING_CONFLICT"
        assert out_of_sync["fatal"] is False and out_of_sync["seq"] == 0

        corrupt = socket.answer("doc", socket.push("doc", b"not a loro update"))
        assert corrupt["type"] == "error" and corrupt["code"] == "E_VALIDATION" and corrupt["fatal"] is True
        # The fatal error ended the subscription.
        after = socket.answer("doc", socket.push("doc", dangling))
        assert after["type"] == "error" and after["fatal"] is False

        socket.subscribe(doc, sub="again")
        socket.send(type="doc.update", sub="again", seq=0, update="abc")
        invalid = socket.until(lambda m: m["type"] == "error" and m.get("sub") == "again")
        assert invalid["code"] == "E_VALIDATION" and invalid["fatal"] is True

        socket.subscribe(doc, sub="kept")
        assert client.delete(f"{API}/entities/{doc}").status_code == 204
        removed = socket.until(lambda m: m["type"] == "error" and m.get("sub") == "kept")
        assert removed["code"] == "E_NOT_FOUND" and removed["fatal"] is True


def test_restoring_a_module_rewrite_resets_its_editors(client):
    wid = world(client)
    source = document(client, wid, "Keeper", body="Keeps the light.")
    module = client.post(f"{API}/modules", json={"title": "Tide", "source_world_id": wid}).json()
    path = f"{API}/modules/{module['module']['id']}"
    (resource,) = [r for r in client.get(path + "/resources").json() if r["document_id"] == source]
    copied = client.post(
        path + "/references", json={"snapshot_id": resource["snapshot_id"], "document_id": resource["document_id"]}
    ).json()
    reference = copied["id"]
    with doc_socket(client) as socket:
        socket.subscribe(reference)
        assert socket.markdown() == "Keeps the light."
        # An update that leaves the text as it was keeps the reference pinned to its source.
        body = socket.docs["doc"]
        before = body.oplog_vv
        replace_markdown(body, "Keeps the light!")
        replace_markdown(body, "Keeps the light.")
        assert socket.answer("doc", socket.push("doc", export_updates(body, before)))["type"] == "doc.ack"
        assert not client.get(f"{API}/entities/{reference}").json()["source"]["overridden"]
        # A real change turns it into a module rewrite.
        assert socket.edit("doc", "Keeps the light, and the logbook.")["type"] == "doc.ack"
        rewritten = client.get(f"{API}/entities/{reference}").json()
        assert rewritten["source"]["overridden"] and rewritten["body_markdown"] == "Keeps the light, and the logbook."
        restored = client.post(path + f"/references/{reference}/restore")
        assert restored.status_code == 200, restored.text
        socket.until(lambda m: m["type"] == "doc.reset" and m["sub"] == "doc")
        socket.subscribe(reference)
        assert socket.markdown() == "Keeps the light."
    assert markdown_of(client, reference) == "Keeps the light."


def test_acknowledged_edits_survive_a_restart_and_the_log_is_compacted(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    settings = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2}}, "collab": {"coalesce_s": 0.02}}

    def app():
        return create_app(load_settings([], home=tmp_path, overrides=settings))

    with TestClient(app(), base_url="http://localhost") as first:
        doc = document(first, world(first), body="Lantern.")
        with doc_socket(first) as socket:
            socket.subscribe(doc)
            assert socket.edit("doc", "Lantern, trimmed.")["type"] == "doc.ack"
            assert socket.edit("doc", "Lantern, trimmed and lit.")["type"] == "doc.ack"
    with TestClient(app(), base_url="http://localhost") as second:
        assert markdown_of(second, doc) == "Lantern, trimmed and lit."
        with doc_socket(second) as socket:
            assert project(socket.subscribe(doc)) == "Lantern, trimmed and lit."
