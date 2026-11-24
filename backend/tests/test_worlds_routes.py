import io
import zipfile
from fireside_docs.domain.collaboration import apply_update, export_updates, open_body, project, replace_markdown

API = "/api/v1"


def world(client, name="North"):
    r = client.post(API + "/worlds", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def entry(client, wid, name, **extra):
    r = client.post(f"{API}/worlds/{wid}/entities", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_world_crud_unique_names_fork_and_revision(client):
    w = world(client)
    tower = entry(client, w["id"], "Tower", aliases=["Keep"])
    # Same name in the same folder is rejected; aliases no longer block distinct document names.
    assert client.post(f"{API}/worlds/{w['id']}/entities", json={"name": "tower"}).status_code == 400
    assert client.post(f"{API}/worlds/{w['id']}/entities", json={"name": "keep"}).status_code == 201
    patch = f"{API}/entities/{tower['id']}"
    assert (
        client.patch(patch, json={"expected_fingerprint": tower["fingerprint"], "summary": "A ruin"}).status_code == 200
    )
    assert (
        client.patch(patch, json={"expected_fingerprint": tower["fingerprint"], "summary": "Stale"}).status_code == 409
    )
    fork = client.post(f"{API}/worlds/{w['id']}/fork", json={}).json()
    copied = next(e for e in client.get(f"{API}/worlds/{fork['id']}/entities").json() if e["name"] == "Tower")
    assert copied["id"] != tower["id"] and copied["summary"] == "A ruin"
    assert client.delete(patch).status_code == 204
    assert client.get(f"{API}/entities/{copied['id']}").status_code == 200


def test_folder_scoped_names_entity_id_links_rename_isolation_and_fork_remap(client):
    w = world(client, "Archipelago")
    wid = w["id"]
    route = f"{API}/worlds/{wid}/entries/markdown"
    files = {
        "files": [
            {"filename": "Chapter 1/Map.md", "text": "North reef."},
            {"filename": "Chapter 2/Map.md", "text": "South shoal."},
            {"filename": "Journal.md", "text": "See [[Chapter 1/Map]] and [[Chapter 2/Map|South]]."},
        ]
    }
    preview = client.post(route + "/preview", json=files)
    assert preview.status_code == 200, preview.text
    imported = client.post(route, json=files)
    assert imported.status_code == 200, imported.text
    ch1_id, ch2_id, journal_id = imported.json()["created"]

    # Reject moving Chapter 2/Map into Chapter 1 (same folder collision).
    world_detail = client.get(f"{API}/worlds/{wid}").json()
    tree = world_detail["file_tree"]
    ch1_folder = next(n["parent_id"] for n in tree if n["id"] == ch1_id)
    bad_tree = [({**n, "parent_id": ch1_folder} if n["id"] == ch2_id else n) for n in tree]
    assert client.patch(f"{API}/worlds/{wid}", json={"file_tree": bad_tree}).status_code == 400

    # Verify both wikiReferences bound their exact entityIds in Loro.
    headers = {"host": "localhost", "origin": "http://localhost"}
    with client.websocket_connect(f"{API}/entities/{journal_id}/body", headers=headers) as ws:
        ws.send_json({"type": "auth"})
        from fireside_docs.domain.collaboration import read_document

        doc = open_body(ws.receive_bytes())
        refs = [n for n in read_document(doc).content[0].content if n.type == "wikiReference"]
        assert [r.attr("entityId") for r in refs] == [ch1_id, ch2_id]

    # Forking remaps bound entityIds in Loro to the forked world's entity IDs.
    fork = client.post(f"{API}/worlds/{wid}/fork", json={"name": "Archipelago Fork"}).json()
    fork_entities = client.get(f"{API}/worlds/{fork['id']}/entities").json()
    fork_journal = next(e for e in fork_entities if e["name"] == "Journal")
    fork_map_ids = {e["id"] for e in fork_entities if e["name"] == "Map"}
    with client.websocket_connect(f"{API}/entities/{fork_journal['id']}/body", headers=headers) as ws:
        ws.send_json({"type": "auth"})
        from fireside_docs.domain.collaboration import read_document

        fork_doc = open_body(ws.receive_bytes())
        fork_refs = [n for n in read_document(fork_doc).content[0].content if n.type == "wikiReference"]
        assert {r.attr("entityId") for r in fork_refs} == fork_map_ids
        assert fork_map_ids.isdisjoint({ch1_id, ch2_id})

    # Renaming Chapter 1/Map -> Chart only rewrites ent_ch1 link, leaving Chapter 2/Map untouched.
    assert client.patch(f"{API}/entities/{ch1_id}", json={"name": "Chart"}).status_code == 200
    assert client.get(f"{API}/entities/{journal_id}").json()["body_markdown"] == "See [[Chart]] and [[Map|South]]."

    # Exporting ZIP keeps both folders clean.
    exported = client.get(route + ".zip")
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        names = set(archive.namelist())
        assert "Chapter 1/Chart.md" in names and "Chapter 2/Map.md" in names


def test_markdown_import_export_and_rename_push_updates_to_two_editors(client):
    w = world(client)
    wid = w["id"]
    target = entry(client, wid, "Bell")
    route = f"{API}/worlds/{wid}/entries/markdown"
    files = {"files": [{"filename": "Crypt.md", "text": "Under [[Bell|the tower]]."}]}
    assert client.post(route + "/preview", json=files).status_code == 200
    result = client.post(route, json=files)
    assert result.status_code == 200, result.text
    eid = result.json()["created"][0]
    headers = {"host": "localhost", "origin": "http://localhost"}
    with (
        client.websocket_connect(f"{API}/entities/{eid}/body", headers=headers) as first,
        client.websocket_connect(f"{API}/entities/{eid}/body", headers=headers) as second,
    ):
        clients = []
        for ws in (first, second):
            ws.send_json({"type": "auth"})
            doc = open_body(ws.receive_bytes())
            clients.append(doc)
            assert project(doc) == "Under [[Bell|the tower]]."
        doc = clients[0]
        vector = doc.oplog_vv
        replace_markdown(doc, "Under [[Bell|the tower]]. A key!")
        update = export_updates(doc, vector)
        first.send_bytes(update)
        assert first.receive_bytes() == update
        apply_update(clients[1], second.receive_bytes())
        assert project(clients[1]).endswith("A key!")
        assert client.patch(f"{API}/entities/{target['id']}", json={"name": "Belfry"}).status_code == 200
        for doc, ws in zip(clients, (first, second), strict=True):
            apply_update(doc, ws.receive_bytes())
            assert project(doc) == "Under [[Belfry|the tower]]. A key!"
    assert client.get(f"{API}/entities/{eid}").json()["body_markdown"] == project(clients[0])
    exported = client.get(route + ".zip")
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert "[[Belfry|the tower]]" in archive.read("Crypt.md").decode()


def test_explicit_summary_is_the_only_public_character_text(client):
    wid = world(client)["id"]
    files = {"files": [{"filename": "Scout.md", "text": "---\ntype: character\n---\nI stole the map."}]}
    eid = client.post(f"{API}/worlds/{wid}/entries/markdown", json=files).json()["created"][0]
    assert client.get(f"{API}/entities/{eid}").json()["summary"] == ""
    assert (
        client.get(f"{API}/worlds/{wid}/knowledge-preview", params={"entity_id": eid}).json()[0]["text"]
        == "I stole the map."
    )
