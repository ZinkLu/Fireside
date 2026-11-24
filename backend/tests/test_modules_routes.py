import io
import json
import zipfile

from sqlalchemy import event

API = "/api/v1"


def create(client, title="Towers"):
    response = client.post(f"{API}/modules", json={"title": title, "seed": "The beacon is dark."})
    assert response.status_code == 201, response.text
    return response.json()


def character(client, world_id, name="Keeper"):
    response = client.post(f"{API}/worlds/{world_id}/entities", json={"name": name, "doc_type": "character"})
    assert response.status_code == 201, response.text
    return response.json()


def ready(client, workspace):
    """Add a playable character."""
    keeper = character(client, workspace["world"]["id"])
    response = client.patch(
        f"{API}/modules/{workspace['module']['id']}",
        json={
            "expected_revision": workspace["module"]["revision"],
            "cast": [{"entity_id": keeper["id"], "role": "player", "goal": "Light the beacon"}],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_module_owns_a_world_and_lists_what_is_missing(client):
    workspace = create(client)
    assert workspace["world"]["id"] and workspace["latest_version"] is None
    assert workspace["missing"], "Show requirements for a new module"
    refused = client.post(f"{API}/modules/{workspace['module']['id']}/versions", json={"label": "v1"})
    assert refused.status_code == 400
    assert client.get(f"{API}/worlds").json() == [], "Module containers are separate from worlds"


def test_workspace_and_directory_do_not_select_body_columns(client):
    workspace = create(client)
    wid = workspace["world"]["id"]
    directory = f"{API}/worlds/{wid}/document-directory"
    first = character(client, wid, name="A")
    sample = client.post(f"{API}/worlds/{wid}/entities", json={"name": "Z", "attributes": {"hp": 12}}).json()
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = client.container.db.engine.sync_engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        assert client.get(f"{API}/modules/{workspace['module']['id']}").json()["missing"] == [
            "Choose a character for the cast"
        ]
        assert [doc["id"] for doc in client.get(directory).json()] == [first["id"], sample["id"]]
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    sql = " ".join(statements)
    assert "documents.name" in sql
    assert all(column not in sql for column in ("body_markdown", "body_loro", "document_json", "attributes_json"))
    assert client.get(directory, params={"attributes_first": True}).json()[0]["id"] == sample["id"]


def test_stale_revision_cannot_overwrite(client):
    workspace = create(client)
    module = workspace["module"]
    first = client.patch(f"{API}/modules/{module['id']}", json={"expected_revision": module["revision"], "title": "A"})
    assert first.status_code == 200, first.text
    stale = client.patch(f"{API}/modules/{module['id']}", json={"expected_revision": module["revision"], "title": "B"})
    assert stale.status_code == 409
    assert client.get(f"{API}/modules/{module['id']}").json()["module"]["title"] == "A"


def test_saved_version_is_frozen_while_the_module_keeps_changing(client):
    workspace = ready(client, create(client))
    module_id = workspace["module"]["id"]
    version = client.post(f"{API}/modules/{module_id}/versions", json={"label": "First"})
    assert version.status_code == 201, version.text
    version_id = version.json()["id"]
    latest = client.get(f"{API}/modules/{module_id}").json()
    assert latest["missing"] == [] and latest["latest_version"]["id"] == version_id
    patched = client.patch(
        f"{API}/modules/{module_id}",
        json={"expected_revision": latest["module"]["revision"], "seed": "New premise"},
    )
    assert patched.status_code == 200 and patched.json()["module"]["seed"] == "New premise"
    lobby = client.get(f"{API}/module-versions/{version_id}/lobby").json()
    assert lobby["seed"] == "The beacon is dark.", "A frozen version retains its premise"
    assert [v["id"] for v in client.get(f"{API}/modules/{module_id}/versions").json()] == [version_id]


def test_module_with_games_cannot_be_deleted(client):
    workspace = ready(client, create(client))
    module_id = workspace["module"]["id"]
    version = client.post(f"{API}/modules/{module_id}/versions", json={}).json()
    lobby = client.get(f"{API}/module-versions/{version['id']}/lobby").json()
    seats = [{"entity_id": seat["entity_id"], "occupant": "me"} for seat in lobby["seats"]]
    game = client.post(f"{API}/module-versions/{version['id']}/games", json={"seats": seats}).json()
    refused = client.delete(f"{API}/modules/{module_id}")
    assert refused.status_code == 409 and refused.json()["code"] == "E_MODULE_IN_USE"
    assert client.delete(f"{API}/games/{game['id']}").status_code == 204
    assert client.delete(f"{API}/modules/{module_id}").status_code == 204


def test_package_round_trip_carries_content_and_remaps_local_ids(client):
    ws = ready(client, create(client))
    mid = ws["module"]["id"]
    version = client.post(f"{API}/modules/{mid}/versions", json={}).json()
    package = client.get(f"{API}/module-versions/{version['id']}/package")
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        assert "module.md" in archive.namelist()
        assert "Keeper" in archive.read("Keeper.md").decode()
    uploaded = client.post(f"{API}/modules/import", files={"file": ("module.zip", package.content, "application/zip")})
    assert uploaded.status_code == 201, uploaded.text
    new = uploaded.json()
    assert new["module"]["id"] != mid and not new["missing"]
    assert new["module"]["cast"][0]["entity_id"] != ws["module"]["cast"][0]["entity_id"]


def test_markdown_zip_accepts_tree_and_rejects_invalid_source(client):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("Chapel/module.md", "---\ntitle: Chapel\n---\nLost bell.")
        z.writestr("Chapel/Cast/Mara.md", "---\ntype: character\nseat: player\n---\nShe heard a toll.")
    response = client.post(
        f"{API}/modules/import", files={"file": ("chapel.zip", buffer.getvalue(), "application/zip")}
    )
    assert response.status_code == 201, response.text
    assert response.json()["module"]["title"] == "Chapel"
    assert (
        client.post(f"{API}/modules/import", files={"file": ("bad.zip", b"not a ZIP", "application/zip")}).status_code
        == 400
    )


def test_rules_schema_applies_to_bound_worlds_and_modules(client):
    rule = client.put(
        f"{API}/rules/fleet-rules", json={"title": "Fleet", "doc_types": [{"key": "ship", "label": "Ship"}]}
    ).json()
    wid = client.post(f"{API}/worlds", json={"name": "Sea", "rules": rule["system"]}).json()["id"]
    doc = client.post(
        f"{API}/worlds/{wid}/entities", json={"name": "Windfall", "doc_type": "ship", "attributes": {"crew": 30}}
    )
    assert doc.status_code == 201, doc.text
    module = client.post(f"{API}/modules", json={"title": "Straits", "source_world_id": wid}).json()
    assert {dt["key"] for dt in module["rule_schema"]["doc_types"]} == {"text", "character", "ship"}
    path = f"{API}/modules/{module['module']['id']}"
    assert client.get(f"{API}/worlds/{module['world']['id']}/entities").json() == []
    (resource,) = client.get(path + "/resources").json()
    pin = {"snapshot_id": resource["snapshot_id"], "document_id": resource["document_id"]}
    copied = client.post(path + "/references", json=pin).json()
    assert copied["attributes"] == {"crew": 30} and copied["id"] != doc.json()["id"]
    assert not copied["source"]["overridden"]
    container = f"{API}/worlds/{module['world']['id']}"
    assert client.get(container + "/document-directory").json() == [
        {key: copied[key] for key in ("id", "name", "doc_type", "aliases", "source")}
    ]
    search = container + "/document-search"
    assert client.get(search, params={"q": "crew 30"}).json() == [{"id": copied["id"], "excerpt": "crew 30"}]
    assert client.post(path + "/references", json=pin).json()["id"] == copied["id"]
    client.patch(f"{API}/entities/{doc.json()['id']}", json={"attributes": {"crew": 90}})
    edited = client.patch(f"{API}/entities/{copied['id']}", json={"attributes": {"crew": 12}}).json()
    assert edited["source"]["overridden"] and edited["attributes"] == {"crew": 12}
    assert client.get(search, params={"q": "crew 30"}).json() == []
    assert client.get(search, params={"q": "crew 12"}).json()[0]["id"] == copied["id"]
    restored = client.post(path + f"/references/{copied['id']}/restore").json()
    assert not restored["source"]["overridden"] and restored["attributes"] == {"crew": 30}
    assert client.get(f"{API}/entities/{doc.json()['id']}").json()["attributes"] == {"crew": 90}


def test_document_creation_applies_typed_defaults_and_seeds_collaborative_body(client):
    from fireside_docs.domain.collaboration import open_body, project

    schema = {
        "title": "Ships",
        "doc_types": [
            {
                "key": "ship",
                "label": "Ship",
                "body_template": "# Logbook\n",
                "properties": [
                    {"key": "crew", "kind": "number", "default": "3"},
                    {"key": "sails", "kind": "boolean", "default": "true"},
                    {"key": "ports", "kind": "list", "default": '["Harbor"]'},
                    {"key": "captain", "kind": "text", "default": "Nobody"},
                ],
            }
        ],
    }
    assert client.put(f"{API}/rules/ships", json=schema).status_code == 200
    wid = client.post(f"{API}/worlds", json={"name": "Sea", "rules": "ships"}).json()["id"]
    created = client.post(
        f"{API}/worlds/{wid}/entities",
        json={
            "doc_type": "ship",
            "name": "Tern",
            "attributes": {"captain": "Quinn"},
        },
    ).json()
    assert created["attributes"] == {"crew": 3, "sails": True, "ports": ["Harbor"], "captain": "Quinn"}
    assert created["body_markdown"] == "# Logbook"
    headers = {"host": "localhost", "origin": "http://localhost"}
    with client.websocket_connect(f"{API}/entities/{created['id']}/body", headers=headers) as ws:
        ws.send_json({"type": "auth"})
        doc = open_body(ws.receive_bytes())
        assert project(doc) == created["body_markdown"]
