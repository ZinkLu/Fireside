"""A layout follows its container's immutable material but stays outside the game library."""

import io
import json
import sqlite3
import zipfile
from datetime import UTC, datetime

import pytest
from fireside_authoring.validation import validate_operations
from fireside_docs.table_ui import validate_xml
from fireside_kernel.errors import ValidationError
from fireside_models.authoring import Operation, Snapshot
from fireside_models.module import ModuleContent
from fireside_models.rule import RuleDocument, RuleSnapshot
from fireside_models.world import Entity, LibraryEntry, TableUiMeta, World
from fireside_play.live import module_doc_refs
from fireside_play.overlay import library
from fireside_store.document_fts import module_documents, rule_documents

from tests.support.collab import doc_socket, edit_body
from tests.test_game_routes import open_game
from tests.test_module_cover_routes import _upload_image
from tests.test_rules_restart import client_for

API = "/api/v1"


def xml(label):
    return f'<character_card version="1">\n<text style="background:linear-gradient(#333,#fff), url(asset:paper)">{label}</text>\n</character_card>'


@pytest.mark.parametrize(
    "style",
    [
        "position:fixed",
        "display:block",
        "width:100%",
        "background:url(https://example.org)",
        "background-image:url(data:abc)",
        "color:var(--ink)",
        "background:url(asset:missing)",
        "opacity:1.5",
        "border:9px solid #fff",
        "border-radius:33px",
        "box-shadow:0 1px 49px #000",
        "text-shadow:0 0 25px #fff",
        "padding:0 50px",
        "margin-left:-1px",
        "color:#abc !important",
        "backdrop-filter:blur(21px)",
        "backdrop-filter:brightness(0.1)",
        "grid-column:span 5",
        "font-size:9px",
        "font-family:Arial",
        "gap:33px",
        "color:red",
        "background:image-set(url(asset:paper) 1x)",
    ],
)
def test_bad_style_names_the_property(style):
    with pytest.raises(ValidationError) as exc:
        validate_xml(f'<character_card version="1">\n<stack style="{style}"/></character_card>', {"paper": "med_a"})
    assert "line 2 <stack> style " + style.partition(":")[0] in str(exc.value)


@pytest.mark.parametrize(
    "child",
    [
        "<style/>",
        '<field x="1%" key="hp"/>',
        '<frame><avatar x="95%" w="7%"/></frame>',
        '<frame ratio="9:1"/>',
        '<section collapsible="yes"/>',
        "<group/>",
        "<avatar><text/></avatar>",
        '<text onclick="bad"/>',
        "<text>" + "a" * 241 + "</text>",
        "<stack>" * 10 + "</stack>" * 10,
        "<avatar/>" * 160,
        " " * 32768,
    ],
)
def test_reject_bad_structure(child):
    with pytest.raises(ValidationError):
        validate_xml(f'<character_card version="1">{child}</character_card>', {})


def test_style_error_locates_multiline_declarations():
    with pytest.raises(ValidationError, match="line 4 <field> style margin"):
        validate_xml(
            """<character_card version="1">
        <field key="hp"
          style="color:#fff;
                 margin:-2px" />
        </character_card>""",
            {},
        )


def test_frame_and_bounded_css():
    validate_xml(
        """<character_card version="1" tone="light">
    <frame ratio="1:2"><field x="20%" y="10%" w="80%" h="90%" key="health"
    style="background:radial-gradient(circle, #123, transparent),url(asset:paper) center / cover;
    backdrop-filter:blur(20px) saturate(1.5); border:8px solid #abc; border-radius:999px;
    font-size:2.25rem;box-shadow:0 5px 48px 16px #0008, inset 0 0 2px #abc;
    grid-column:1 / -1; color:color-mix(in srgb,#fff 80%,transparent)"/></frame></character_card>""",
        {"paper": "med_a"},
    )


@pytest.mark.parametrize(
    "malformed",
    [
        {"body_markdown": {}},
        {"meta": {"seat": "player"}},
        {"meta": {"version": True}},
        {"meta": {"version": 2}},
        {"meta": {"assets": {"bad": "assets/../bad.png"}}},
        {"meta": {"extra": True}},
        {"meta": {"assets": {f"key_{i}": "med_img" for i in range(17)}}},
    ],
)
def test_frozen_layout_isolation_does_not_relax_writes(malformed):
    value = {"id": "ent_card", "container_id": "wld_ui", "name": "UI", "doc_type": "table_ui", **malformed}
    with pytest.raises(ValueError):
        Entity.model_validate(value)
    frozen = Entity.model_validate(value, context={"stored": True})
    assert frozen.id == "ent_card" and frozen.meta is None and frozen.body_markdown == ""


def test_layout_proposal_replaces_xml_and_assets_in_place_but_cannot_create_a_second_layout():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    world = World(id="wld_ui", name="Cards", created_at=now, updated_at=now)
    layout = Entity(
        id="ent_layout",
        container_id=world.id,
        name="Layout",
        doc_type="table_ui",
        meta=TableUiMeta(),
        body_markdown='<character_card version="1"><text>Original</text></character_card>',
    )
    snapshot = Snapshot(world=world, entities=(layout,), revision="rev_1")
    meta = TableUiMeta(assets={"paper": "med_paper"})
    update = Operation(action="update_entity", entity_id=layout.id, body_markdown=xml("Replacement"), meta=meta)
    validate_operations(snapshot, (update,))

    with pytest.raises(ValidationError, match="unknown asset paper"):
        validate_operations(
            snapshot, (Operation(action="update_entity", entity_id=layout.id, body_markdown=xml("New")),)
        )

    duplicate = Operation(
        action="create_entity", name="Duplicate", doc_type="table_ui", body_markdown=xml("Copy"), meta=meta
    )
    with pytest.raises(ValidationError, match="Only one table_ui document"):
        validate_operations(snapshot, (duplicate,))
    with pytest.raises(ValidationError, match="Only one table_ui document"):
        validate_operations(snapshot, (update, duplicate))


def test_layout_is_not_material():
    doc = Entity(
        id="ent_layout",
        container_id="wld_ui",
        name="Layout",
        doc_type="table_ui",
        meta=TableUiMeta(),
        attributes={"core": True},
        body_markdown="hidden",
    )
    module = ModuleContent(title="T", entities=(doc,))
    rule = RuleSnapshot(
        id="rsn_ui",
        system="ui",
        title="Rule",
        fingerprint="abc",
        doc_types=(),
        file_tree=(),
        documents=(RuleDocument.of(doc, "Layout"),),
    )
    world = LibraryEntry(snapshot_id="abc", document_id=doc.id, name="Layout", doc_type=doc.doc_type)
    assert module.play_entity(doc.id) is None and not module_doc_refs(module)
    assert not rule.core_markdown and rule.document("Layout") is None
    assert not library("mod_ui", module, [world], rule).docs
    assert not module_documents(module) and not rule_documents(rule)


def add_layout(client, wid, label):
    asset = _upload_image(client, wid, (20, 30, len(label)), role="other")
    path = f"{API}/worlds/{wid}/entities"
    data = {"name": label, "doc_type": "table_ui", "meta": {"version": 1, "assets": {"paper": asset["id"]}}}
    response = client.post(path, json=data)
    assert response.status_code == 201, response.text
    edit_body(client, response.json()["id"], xml(label))
    assert client.post(path, json={**data, "name": "Duplicate"}).status_code == 400
    return asset


def test_rejected_collab_edit_does_not_reach_other_readers(tmp_path):
    with client_for(tmp_path) as client:
        wid = client.post(API + "/worlds", json={"name": "Cards"}).json()["id"]
        doc = client.post(f"{API}/worlds/{wid}/entities", json={"doc_type": "table_ui", "name": "Layout"}).json()
        with doc_socket(client) as editor:
            editor.subscribe(doc["id"])
            reply = editor.edit("doc", '<character_card version="1" style="position:fixed"/>')
            assert reply["type"] == "error" and "position" in str(reply)
        with doc_socket(client) as reader:
            reader.subscribe(doc["id"])
            assert reader.markdown() == doc["body_markdown"]
        edit_body(client, doc["id"], '<character_card version="1"><field key="$name"/></character_card>')


def test_cascade_rebinding_and_frozen_fallback(tmp_path):
    src = tmp_path / "src"
    with client_for(src) as client:
        rule = client.put(
            API + "/rules/cards",
            json={
                "title": "Cards",
                "doc_types": [
                    {
                        "key": "character",
                        "label": "Character",
                        "properties": [{"key": "hp", "aliases": ["health"], "kind": "number", "group": "Combat"}],
                    }
                ],
            },
        ).json()
        add_layout(client, rule["world_id"], "Rule layout")
        worlds = []
        for name in ("First", "Second"):
            world = client.post(API + "/worlds", json={"name": name, "rules": "cards"}).json()
            worlds.append(world["id"])
            add_layout(client, world["id"], name)
        workspace = client.post(
            API + "/modules", json={"title": "Test", "seed": "Opening", "rules": "cards", "library_world_ids": worlds}
        ).json()
        wid = workspace["world"]["id"]
        doc_path = f"{API}/worlds/{wid}/entities"
        for invalid in (
            {"avatar_ref": "med_bad"},
            {"attributes": {"k": 1}},
            {"meta": {"assets": {"a": "assets/img"}}},
            {"meta": {"assets": {"a": "med_missing"}}},
        ):
            assert client.post(doc_path, json={"name": "Bad", "doc_type": "table_ui", **invalid}).status_code == 400
        player = client.post(
            doc_path,
            json={"name": "Sage", "doc_type": "character", "meta": {"seat": "player"}, "attributes": {"health": 31}},
        )
        assert player.status_code == 201
        add_layout(client, wid, "Module layout")
        version = client.post(f"{API}/modules/{workspace['module']['id']}/versions", json={}).json()["id"]
        game = open_game(client, version, human_gm=True)
        assert "Module layout" in game["table_ui"]["xml"]
        field = game["gm"]["seats"][0]
        assert field["state_fields"] == [{"key": "health", "group": "Combat", "kind": "number"}]
        assert field["state_aliases"] == {"hp": "health"}
        assert "med_" not in json.dumps(game["table_ui"])
        endpoint = f"{API}/games/{game['id']}"
        assert "table_ui" not in client.get(endpoint + "/book").text
        assert (
            client.post(endpoint + "/state", json={"doc": "Module layout", "key": "a", "value": 1}).status_code == 400
        )
        bundle = client.get(f"{API}/module-versions/{version}/package").content
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            for name in (".fireside/rule.json", ".fireside/worlds.json"):
                assert b"assets/med_" in archive.read(name)
    dst = tmp_path / "dest"
    with client_for(dst) as client:
        response = client.post(API + "/modules/import", files={"file": ("card.zip", bundle, "application/zip")})
        assert response.status_code == 201, response.text
        mid = response.json()["module"]["id"]
        version = client.post(f"{API}/modules/{mid}/versions", json={}).json()["id"]
        game = open_game(client, version, human_gm=True)
        endpoint = f"{API}/games/{game['id']}"
        assert "Module layout" in game["table_ui"]["xml"]
    with sqlite3.connect(dst / "fireside.db") as db:
        assert db.execute("select count(*) from snapshot_document_fts where doc_type='table_ui'").fetchone() == (0,)
        content = json.loads(
            db.execute("select content_json from module_versions where id=?", (version,)).fetchone()[0]
        )
        card = next(doc for doc in content["entities"] if doc["doc_type"] == "table_ui")
        # Simulate a future snapshot in the disposable destination database.
        db.execute("drop trigger immutable_module_versions")
        card["meta"]["version"] = 2
        db.execute("update module_versions set content_json=? where id=?", (json.dumps(content), version))
    for source, expected in zip(content["sources"], ["First", "Second"], strict=True):
        with client_for(dst) as client:
            projected = client.get(endpoint).json()["table_ui"]
            assert expected in projected["xml"] and projected["assets"]["paper"]["width"] == 960
        with sqlite3.connect(dst / "fireside.db") as db:
            db.execute(
                """update world_snapshot_documents set document_json=json_set(document_json,'$.body_markdown','<oops>')
                where snapshot_id=? and json_extract(document_json,'$.doc_type')='table_ui'""",
                (source["snapshot_id"],),
            )
    with client_for(dst) as client:
        assert "Rule layout" in client.get(endpoint).json()["table_ui"]["xml"]
    with sqlite3.connect(dst / "fireside.db") as db:
        db.execute("drop trigger immutable_rule_snapshots")
        db.execute("update rule_snapshots set content_json=json_set(content_json,'$.documents[0].meta.version',3)")
    with client_for(dst) as client:
        assert client.get(endpoint).json().get("table_ui") is None
