"""Exercise public sources, module overrides, immutable games and offline sample packages."""

import io
import sqlite3
import zipfile

from tests.test_authoring import edit_body
from tests.test_game_routes import open_game
from tests.test_rules_restart import client_for

API = "/api/v1"


def test_portable_belfry_uses_the_frozen_overlay_in_a_blank_workspace(tmp_path):
    with client_for(tmp_path / "author") as owner:
        spring = owner.post(f"{API}/play/samples/spring-pavilion").json()
        belfry = owner.post(f"{API}/play/samples/sunken-belfry").json()
        worlds = owner.get(f"{API}/worlds").json()
        assert len(worlds) == 1 and worlds[0]["rules"] == "dnd5e_srd"
        world = worlds[0]["id"]
        sm = owner.get(f"{API}/modules/{spring['module_id']}").json()["module"]
        assert sm["rules"] == "dnd5e_srd" and sm["sources"] == []
        assert open_game(owner, spring["module_version_id"], human_gm=True)["id"]
        module_path = f"{API}/modules/{belfry['module_id']}"
        draft = owner.get(module_path).json()
        docs = {d["name"]: d for d in owner.get(f"{API}/worlds/{draft['world']['id']}/entities").json()}
        by_alias = {name: doc for doc in docs.values() for name in doc["aliases"]}
        shield = by_alias["Shield"]
        potion = by_alias["Potion of Healing"]
        assert shield["source"] and not potion["source"]["overridden"]
        assert by_alias["Holy Water"]["source"]["overridden"]
        assert any(
            d["doc_type"] == "weapon" and not d["source"] and d["attributes"].get("attack_bonus") == 1
            for d in docs.values()
        )
        assert any(f"[[{shield['name']}]]" in doc["attributes"].get("prepared_spells", []) for doc in docs.values())
        assert "quantity" not in potion["attributes"]
        assert any(
            "2 " in line and f"[[{potion['name']}]]" in line
            for doc in docs.values()
            for line in doc["body_markdown"].splitlines()
        )
        pin = shield["source"]["snapshot_id"]
        original_id = shield["source"]["document_id"]
        orig_path = f"{API}/entities/{original_id}"
        assert owner.get(orig_path).json()["container_id"] == world
        old_body = shield["body_markdown"]
        edit_body(owner, shield["id"], "Bronze bell ward")
        assert owner.get(orig_path).json()["body_markdown"] == old_body
        version = owner.post(module_path + "/versions", json={}).json()["id"]
        edit_body(owner, original_id, "A later world edition")
        restored = owner.post(module_path + f"/references/{shield['id']}/restore").json()
        assert restored["body_markdown"] == old_body and not restored["source"]["overridden"]
        bundle = owner.get(f"{API}/module-versions/{version}/package")
        assert bundle.status_code == 200
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as zip_file:
            assert ".fireside/worlds.json" in zip_file.namelist() and ".fireside/rule.json" in zip_file.namelist()
            potion_path = next(p for p in zip_file.namelist() if p.endswith(f"/{potion['name']}.md"))
            assert "2d4" not in zip_file.read(potion_path).decode()
    with client_for(tmp_path / "destination") as host:
        assert host.get(f"{API}/rules").json() == [] and host.get(f"{API}/worlds").json() == []
        response = host.post(f"{API}/modules/import", files={"file": ("belfry.zip", bundle.content, "application/zip")})
        assert response.status_code == 201, response.text
        imported = response.json()
        game = open_game(host, imported["latest_version"]["id"], human_gm=True)
        game_path = f"{API}/games/{game['id']}"
        book = host.get(game_path + "/book").json()
        assert book["has_rule_snapshot"] and book["world_sources"][0]["snapshot_id"] == pin
        assert "Aboleth" not in {e["name"] for e in book["entries"]}
        assert (
            host.get(game_path + f"/world-documents/{pin}/{original_id}").json()["body_markdown"] == "Bronze bell ward"
        )
        matches = host.get(game_path + "/world-documents", params={"q": "Bronze bell ward"}).json()
        assert [r["document_id"] for r in matches] == [original_id]
        monster = host.get(game_path + "/world-documents", params={"q": "Aboleth"}).json()[0]
        assert monster["name"] == "Aboleth"
        unseen = host.get(game_path + f"/world-documents/{pin}/{monster['document_id']}").json()
        assert "Tentacle" in unseen["body_markdown"]
        assert unseen["attributes"]["hp"] == 150 and unseen["attributes"]["ac"] == 17
        assert host.get(game_path + f"/world-documents/other/{original_id}").status_code == 404
        assert "D20 Tests" in host.get(game_path + "/rules/search", params={"q": "D20 Test"}).json()["text"]
        for ref in ("Playing the Game/D20 Tests", "[[D20 Tests]]"):
            assert "Saving throw" in host.get(game_path + "/rules/read", params={"path": ref}).json()["text"]


def test_typed_wiki_links_resolve_unique_sources_and_keep_module_local_names(client):
    worlds = []
    for name in ("Sea", "Coast"):
        wid = client.post(f"{API}/worlds", json={"name": name}).json()["id"]
        worlds.append(wid)
        client.post(f"{API}/worlds/{wid}/entities", json={"name": "Light"})
    tide = client.post(f"{API}/worlds/{worlds[0]}/entities", json={"name": "Tide", "aliases": ["Flood"]}).json()
    client.post(f"{API}/worlds/{worlds[0]}/entities", json={"name": "Oar", "doc_type": "item"})
    module = client.post(f"{API}/modules", json={"title": "Tides", "library_world_ids": worlds}).json()
    path = f"{API}/worlds/{module['world']['id']}/entities"
    entry = client.post(path, json={"name": "Boat", "attributes": {"inventory": ["[[Oar]]"]}}).json()
    edit_body(client, entry["id"], "[[Flood|water]]\n\n[[Light]]\n\n`[[ignored]]`")
    docs = {e["name"]: e for e in client.get(path).json()}
    assert set(docs) == {"Boat", "Tide", "Oar", "Title Page"}
    assert docs["Tide"]["source"]["document_id"] == tide["id"]
    client.patch(f"{API}/entities/{docs['Oar']['id']}", json={"name": "Paddle"})
    assert client.get(f"{API}/entities/{entry['id']}").json()["attributes"]["inventory"] == ["[[Paddle]]"]


def test_sample_upgrade_preserves_published_games_and_custom_drafts(tmp_path):
    with client_for(tmp_path) as host:
        belfry = host.post(f"{API}/play/samples/sunken-belfry").json()
        spring = host.post(f"{API}/play/samples/spring-pavilion").json()
        assert host.get(f"{API}/modules/{belfry['module_id']}/versions").json()[0]["label"] == ""
        assert host.get(f"{API}/modules/{spring['module_id']}/versions").json()[0]["label"] == ""
        response = host.patch(
            f"{API}/modules/{spring['module_id']}", json={"expected_revision": 1, "title": "Custom pavilion"}
        )
        assert response.status_code == 200
    with sqlite3.connect(tmp_path / "fireside.db") as conn:
        conn.execute("UPDATE sample_installs SET version='2'")
    with client_for(tmp_path) as host:
        new = {s["name"]: s for s in host.get(f"{API}/play/library").json()["samples"]}
        assert new["sunken-belfry"]["module_id"] == belfry["module_id"]
        assert new["sunken-belfry"]["module_version_id"] != belfry["module_version_id"]
        assert new["spring-pavilion"]["module_id"] != spring["module_id"]
        assert all(v["label"] == "" for v in host.get(f"{API}/modules/{belfry['module_id']}/versions").json())
        assert host.get(f"{API}/modules/{new['spring-pavilion']['module_id']}/versions").json()[0]["label"] == ""
        assert host.get(f"{API}/modules/{spring['module_id']}").json()["module"]["title"] == "Custom pavilion"
        assert host.get(f"{API}/module-versions/{belfry['module_version_id']}/lobby").status_code == 200


def test_v3_upgrade_refreshes_factory_entries_and_keeps_edited_entries_and_pinned_games(tmp_path, monkeypatch):
    from fireside_kernel.front_matter import split_front_matter
    from fireside_samples.play import load_play_sample, load_rule_folder, load_world_folder
    from fireside_samples.service import installs as samples
    from fireside_authoring.service.rules import bundled_rule_snapshot, parse_rule_folder
    from fireside_authoring.markdown.entry import file_text
    from fireside_authoring.markdown.module import parse_module_files
    from fireside_authoring.markdown.world import parse_world_folder

    sample = load_play_sample("sunken-belfry")
    old_rules = [
        (
            p,
            file_text({"name": "Core Rules", "attributes": {"core": True}}, "Previous overview")
            if p == "Overview.md"
            else s,
        )
        for p, s in load_rule_folder(sample.spec)
    ]
    old_world = []
    for path, source in load_world_folder(sample.spec):
        if path in {"Monsters/Aboleth.md", "Monsters/Owl.md"}:
            front, body = split_front_matter(path, source)
            del front["attributes"]
            source = file_text(front, body)
        old_world.append((path, source))
    previous = parse_world_folder(sample.spec.world_folder, old_world)
    pin = previous.binding.snapshot_id
    current_pin = parse_module_files(sample.files).content.sources[0].snapshot_id
    old_sample = sample.model_copy(update={"files": [(p, s.replace(current_pin, pin)) for p, s in sample.files]})
    ids = {doc.name: doc.id for doc in previous.documents}

    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "3")
        old.setattr(samples, "load_world_folder", lambda spec: old_world)
        old.setattr(samples, "load_rule_folder", lambda spec: old_rules)
        old.setattr(samples, "load_play_sample", lambda name: old_sample)
        with client_for(tmp_path) as host:
            installed = host.post(f"{API}/play/samples/sunken-belfry").json()
            old_game = open_game(host, installed["module_version_id"], human_gm=True)["id"]
            assert host.get(f"{API}/entities/{ids['Aboleth']}").json()["attributes"] == {}
            edit_body(host, ids["Owl"], "My owl")

    monkeypatch.setattr(samples, "_PREVIOUS_DND_WORLDS", {"3": pin})
    monkeypatch.setattr(
        samples, "_PREVIOUS_DND_RULES", {bundled_rule_snapshot(parse_rule_folder(old_rules)).fingerprint}
    )
    with client_for(tmp_path) as host:
        upgrade = host.post(f"{API}/play/samples/sunken-belfry").json()
        assert (
            upgrade["module_id"] == installed["module_id"]
            and upgrade["module_version_id"] != installed["module_version_id"]
        )
        new_game = open_game(host, upgrade["module_version_id"], human_gm=True)["id"]
        assert host.get(f"{API}/entities/{ids['Aboleth']}").json()["attributes"]["hp"] == 150
        owl = host.get(f"{API}/entities/{ids['Owl']}").json()
        assert owl["body_markdown"] == "My owl" and owl["attributes"] == {}
        assert (
            host.get(f"{API}/games/{new_game}/world-documents/{current_pin}/{ids['Owl']}").json()["attributes"]["hp"]
            > 0
        )
        assert host.get(f"{API}/games/{old_game}/world-documents/{pin}/{ids['Aboleth']}").json()["attributes"] == {}
        assert (
            host.get(f"{API}/games/{old_game}/rules/read", params={"path": "Core Rules"}).json()["text"]
            == "Previous overview"
        )
        rule = host.get(f"{API}/rules/dnd5e_srd").json()
        active = host.get(f"{API}/worlds/{rule['world_id']}/entities", params={"q": "Core Rules"}).json()[0]
        assert "[[D20 Tests]]" in active["body_markdown"]


def test_rewritten_sample_upgrade_replaces_the_cast_and_keeps_opened_games(tmp_path, monkeypatch):
    from fireside_kernel.front_matter import split_front_matter
    from fireside_samples.play import load_play_sample
    from fireside_samples.service import installs as samples
    from fireside_authoring.markdown.entry import file_text

    sample = load_play_sample("spring-pavilion")
    first = next(p for p, s in sample.files if (split_front_matter(p, s)[0].get("meta") or {}).get("seat"))
    first_front, _ = split_front_matter(first, dict(sample.files)[first])
    hero = first_front["name"]
    removed_avatar = first_front.get("avatar_ref")
    retired = "---\ntype: character\nname: Retired Hero\nseat: player\nseat_order: 1\nsummary: Gone.\n---\n\nOld.\n"
    old_files = []
    for path, source in sample.files:
        if path == first:
            continue
        if path == "module.md" and removed_avatar:
            front, body = split_front_matter(path, source)
            assets = dict(front.get("assets") or {})
            assets.pop(removed_avatar, None)
            front["assets"] = assets
            source = file_text(front, body)
        old_files.append((path, source))
    old_files.append(("Retired Hero.md", retired))
    old_assets = {k: v for k, v in sample.asset_files.items() if k != removed_avatar}
    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "5")
        old.setattr(
            samples,
            "load_play_sample",
            lambda name: sample.model_copy(update={"files": old_files, "asset_files": old_assets}),
        )
        with client_for(tmp_path) as host:
            installed = host.post(f"{API}/play/samples/spring-pavilion").json()
            game = open_game(host, installed["module_version_id"], human_gm=True)
    with client_for(tmp_path) as host:
        current = {s["name"]: s for s in host.get(f"{API}/play/library").json()["samples"]}["spring-pavilion"]
        assert current["module_id"] == installed["module_id"]
        lobby = host.get(f"{API}/module-versions/{current['module_version_id']}/lobby").json()
        assert hero in {s["name"] for s in lobby["seats"]} and "Retired Hero" not in str(lobby)
        module = host.get(f"{API}/modules/{installed['module_id']}").json()
        names = {d["name"] for d in host.get(f"{API}/worlds/{module['world']['id']}/entities").json()}
        assert hero in names and "Retired Hero" not in names
        assert "Retired Hero" in {s["name"] for s in host.get(f"{API}/games/{game['id']}").json()["seats"]}


def test_v10_upgrade_turns_a_seat_into_an_extra_and_keeps_opened_tables_on_their_cast(tmp_path, monkeypatch):
    """Sample version 11 unseated one bundled NPC: new tables voice it as an extra, a v10 table keeps its seat."""
    from fireside_kernel.front_matter import split_front_matter
    from fireside_samples.play import load_play_sample
    from fireside_samples.service import installs as samples
    from fireside_authoring.markdown.entry import file_text

    sample = load_play_sample("spring-pavilion")
    extra = None
    v10_files = []
    for path, source in sample.files:
        front, body = split_front_matter(path, source)
        if front.get("avatar_ref") == "assets/C08-ya-huoji.png":
            assert "meta" not in front
            extra = front["name"]
            source = file_text({**front, "meta": {"seat": "npc"}}, body)
        v10_files.append((path, source))
    assert extra is not None
    line = {"name": extra, "action": "Shakes his head."}
    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "10")
        old.setattr(samples, "load_play_sample", lambda name: sample.model_copy(update={"files": v10_files}))
        with client_for(tmp_path) as host:
            installed = host.post(f"{API}/play/samples/spring-pavilion").json()
            v10_lobby = host.get(f"{API}/module-versions/{installed['module_version_id']}/lobby").json()
            assert extra in {s["name"] for s in v10_lobby["seats"] if s["role"] == "npc"}
            game = open_game(host, installed["module_version_id"], human_gm=True)
    with client_for(tmp_path) as host:
        current = {s["name"]: s for s in host.get(f"{API}/play/library").json()["samples"]}["spring-pavilion"]
        assert current["module_id"] == installed["module_id"]
        assert current["module_version_id"] != installed["module_version_id"]
        lobby = host.get(f"{API}/module-versions/{current['module_version_id']}/lobby").json()
        assert {s["name"] for s in v10_lobby["seats"]} - {s["name"] for s in lobby["seats"]} == {extra}
        # The table opened on v10 keeps its frozen cast: the character still holds a seat, so nobody else voices it.
        frozen = host.get(f"{API}/games/{game['id']}").json()
        assert frozen["module_version_id"] == installed["module_version_id"]
        assert extra in {s["name"] for s in frozen["seats"] if s["role"] == "npc"}
        refused = host.post(f"{API}/games/{game['id']}/npc-lines", json=line)
        assert refused.status_code == 400 and "seated cast member with their own controller" in refused.text
        # A table opened on the current version has no such seat: the GM voices the extra, portrait included.
        fresh = open_game(host, current["module_version_id"], human_gm=True, key="fresh")
        assert extra not in {s["name"] for s in fresh["seats"]}
        voiced = host.post(f"{API}/games/{fresh['id']}/npc-lines", json=line)
        assert voiced.status_code == 200, voiced.text
        events = host.get(f"{API}/games/{fresh['id']}/events").json()["events"]
        (shown,) = [e for e in events if e["kind"] == "action"]
        assert shown["detail"]["voice"] == extra and shown["detail"]["doc"] in voiced.json()["images"]
