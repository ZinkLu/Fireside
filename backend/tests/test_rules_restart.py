import sqlite3
from pathlib import Path
from fastapi.testclient import TestClient
from fireside.server.app import create_app
from fireside.bootstrap.config import load_settings

API = "/api/v1"


def client_for(path):
    config = load_settings([], home=path, overrides={"model": "test"})
    return TestClient(create_app(config), base_url="http://localhost")


def test_active_snapshot_reverts_by_content_and_survives_restart(tmp_path):
    with client_for(tmp_path) as c:
        assert c.get(API + "/rules").json() == []
        rule = c.put(API + "/rules/house-v2", json={"title": "House rules"}).json()
        wid = rule["world_id"]
        url = f"{API}/worlds/{wid}/entries/markdown"

        def save(body):
            source = "---\nattributes: {core: true}\n---\n" + body
            request = {
                "files": [{"filename": "Checks.md", "text": source}],
                "actions": {"Checks.md": "replace" if c.get(f"{API}/worlds/{wid}/entities").json() else "create"},
            }
            r = c.post(url, json=request)
            assert r.status_code == 200, r.text
            return c.get(API + "/rules/house-v2").json()["active_snapshot_id"]

        a, b, a2 = save("Roll for perception."), save("Roll for insight."), save("Roll for perception.")
        assert a != b and a2 == a
    with client_for(tmp_path) as c:
        assert c.get(API + "/rules/house-v2").json()["active_snapshot_id"] == a
    with sqlite3.connect(tmp_path / "fireside.db") as conn:
        # Editing a rule workspace derives snapshots but writes nothing to the document index: a rule snapshot is
        # indexed when a module version pins it.
        assert conn.execute("select count(*) from snapshot_document_fts").fetchone() == (0,)
        assert conn.execute(
            "select json_extract(content_json,'$.documents[0].body_markdown') from rule_snapshots where id=?", (b,)
        ).fetchone() == ("Roll for insight.",)


def test_markdown_rule_import_and_sandbox_have_independent_model_purpose(client):
    import io
    import zipfile

    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("House/rule.md", "---\nsystem: house-rules\ntitle: House Rules\n---\n")
        archive.writestr("House/Play/Checks.md", "---\nattributes: {core: true}\n---\nRoll a die.")
    result = client.post(API + "/rules/import", files={"file": ("house.zip", data.getvalue(), "application/zip")})
    assert result.status_code == 201, result.text
    rule = result.json()
    assert rule["active_snapshot_id"].startswith("rsn_")
    wid = client.post(API + "/worlds", json={"name": "Example", "rules": rule["system"]}).json()["id"]
    eid = client.post(f"{API}/worlds/{wid}/entities", json={"name": "Skiff", "attributes": {"speed": 8}}).json()["id"]
    calc = client.post(
        API + "/rules/house-rules/calculate", json={"entity_id": eid, "code": 'docs["Skiff"]["speed"] * 2'}
    )
    assert calc.json()["result"] == 16
    tested = client.post(API + "/rules/house-rules/ai-test", json={"entity_id": eid, "prompt": "Review this sample."})
    assert tested.status_code == 200 and "offline sandbox" in tested.json()["reply"]
    usages = client.get(API + "/usage", params={"world": wid}).json()["records"]
    assert [item["purpose"] for item in usages] == ["rule_sandbox"]
