import pytest
from fireside_docs.wiki_grammar import targets
from fireside_samples.play import load_play_sample, load_rule_folder, load_world_folder
from fireside_authoring.service.rules import bundled_rule_snapshot, parse_rule_folder
from fireside_models.rule import resolve_rule_schema
from fireside_authoring.markdown.module import module_files, parse_module_files
from fireside_authoring.markdown.world import parse_world_folder


@pytest.mark.parametrize("name", ["spring-pavilion", "sunken-belfry"])
def test_sample_reads_into_a_playable_module(name):
    sample = load_play_sample(name)
    rules = parse_rule_folder(load_rule_folder(sample.spec))
    schema = resolve_rule_schema(rules.system, extra_doc_types=rules.doc_types)
    folder = parse_module_files(sample.files, schema=schema)
    assert folder.content.title == sample.spec.title
    assert {e.id for e, _ in folder.content.seated} <= {e.id for e in folder.content.characters}
    files = module_files(folder.content, rule_folder=folder.rule_folder)
    assert parse_module_files(files, schema=schema) == folder
    for doc in folder.content.entities:
        fields = {p.key: p for p in schema.doc_type(doc.doc_type).properties}
        for key, value in doc.attributes.items():
            if key in fields:  # Adventures may also define their own attributes.
                assert fields[key].accepts(value), (doc.name, key, value)


def test_srd_ruling_links_and_catalog_match_the_published_rules():
    sample = load_play_sample("sunken-belfry")
    rules = bundled_rule_snapshot(parse_rule_folder(load_rule_folder(sample.spec)))
    assert "[[D20 Tests]]" in rules.core_markdown
    for doc in rules.documents:
        for title in targets(doc.body_markdown):
            assert rules.document(title), (doc.path, title)
    world = parse_world_folder(sample.spec.world_folder, load_world_folder(sample.spec))
    schema = resolve_rule_schema(rules.system, extra_doc_types=rules.doc_types)
    for doc in world.documents:
        fields = {p.key: p for p in schema.doc_type(doc.doc_type).properties}
        assert doc.doc_type == "text" or doc.attributes, doc.name
        for key, value in doc.attributes.items():
            assert key in fields and fields[key].accepts(value), (doc.name, key, value)
    by_name = {d.name: d.attributes for d in world.documents}
    assert by_name["Fireball"]["spell_level"] == 3 and by_name["Fireball"]["save_ability"] == "dex"
    assert by_name["Fireball"]["effect_dice"] == "8d6" and "half" in by_name["Fireball"]["effect"]
    assert "effect_dice" not in by_name["Meteor Swarm"]  # Two damage types with separate dice rolls.
    assert by_name["Cure Wounds"]["effect_modifier"] == "spellcasting ability modifier"
    assert by_name["Fire Bolt"]["spell_level"] == 0
    assert by_name["Shield (Armor)"]["ac_bonus"] == 2 and "base_ac" not in by_name["Shield (Armor)"]
    assert by_name["Breastplate"]["max_dex_bonus"] == 2 and by_name["Chain Mail"]["strength_requirement"] == 13
    assert by_name["Aboleth"]["hp"] == 150 and by_name["Aboleth"]["save_modifiers"]["dex"] == 3
    assert by_name["Aboleth"]["skill_modifiers"]["perception"] == 10
    assert by_name["Aboleth"]["speed"] == 10 and by_name["Aboleth"]["movement_speeds"] == {"swim": 40}
    assert by_name["Werewolf"]["movement_options"] == ["40 ft. (wolf form only)"]
    assert "initiative" not in by_name["Goblin Boss"]  # The supplied stat block omits this line.
    assert by_name["Rope"]["weight"] == "5 lb." and "quantity" not in by_name["Rope"]
    assert by_name["Holy Water"]["effect_dice"] == "2d8" and by_name["Holy Water"]["save_ability"] == "dex"
    assert by_name["Potion of Healing"]["effect_dice"] == "2d4+2"
    assert by_name["Magic Missile"]["projectiles"] == 3 and by_name["Magic Missile"]["target_kind"] == "creature"
    assert by_name["Dragon Orb"]["requires_attunement"] and by_name["Dragon Orb"]["rarity"] == "Artifact"
    assert by_name["Fighter"]["hit_die"] == "D10" and by_name["Soldier"]["feat"] == "Savage Attacker"
    assert by_name["Dagger"]["range"] == "20/60 ft." and "attack_bonus" not in by_name["Dagger"]
    source_ids = {d.id for d in world.documents}
    content = parse_module_files(sample.files, schema=schema).content
    assert content.sources == (world.binding,)
    for doc in content.entities:
        if doc.source:
            assert doc.source.snapshot_id == world.binding.snapshot_id and doc.source.document_id in source_ids


def test_srd_catalog_regenerates_from_its_markdown():
    import subprocess
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "scripts/prepare_srd_catalog.py"
    subprocess.run([sys.executable, str(script)], check=True)


def test_module_manifest_preserves_empty_folders_and_document_order():
    from dataclasses import replace

    from fireside_models.world import TreeNode

    source = parse_module_files([("module.md", "---\ntitle: Test\n---\n"), ("Cast/Mara.md", "Hello")]).content
    empty = TreeNode(kind="folder", id="empty", name="Empty folder")
    content = source.model_copy(update={"file_tree": (source.file_tree[1], empty, source.file_tree[0])})
    decoded = parse_module_files(module_files(content)).content
    assert [(n.kind, n.name) for n in decoded.file_tree] == [(n.kind, n.name) for n in content.file_tree]
    assert decoded.file_tree[0].parent_id == decoded.file_tree[2].id


def test_belfry_skill_modifiers_include_only_the_characters_own_training():
    sample = parse_module_files(load_play_sample("sunken-belfry").files).content
    cast = [entity.attributes for entity, _ in sample.seated]
    fighter, rogue, wizard = cast
    assert all(len(doc["skill_modifiers"]) == 18 for doc in cast)
    assert set(fighter["skill_modifiers"]) == set(rogue["skill_modifiers"]) == set(wizard["skill_modifiers"])
    assert [doc["skill_modifiers"]["intimidation"] for doc in cast] == [1, 2, 0]
    assert (rogue["skill_modifiers"]["stealth"], rogue["skill_modifiers"]["sleight_of_hand"]) == (7, 7)
    assert rogue["skill_modifiers"]["perception"] == 4 and rogue["skill_modifiers"]["investigation"] == 3
    assert fighter["skill_modifiers"]["stealth"] == 1
    assert wizard["expertise"] == ["arcana"] and wizard["skill_modifiers"]["arcana"] == 7


def test_empty_metadata_leaves_sample_hashes_unchanged():
    """Documents and editions written before typed metadata keep their fingerprints and snapshot bindings."""
    from fireside_models.world import CharacterMeta, WorldSnapshot
    from fireside_authoring.content import content_fingerprint
    from fireside_authoring.service.entities import entity_fingerprint

    sample = load_play_sample("sunken-belfry")
    content = parse_module_files(sample.files).content
    padded = content.model_copy(
        update={
            "entities": tuple(
                doc.model_copy(update={"meta": CharacterMeta()}) if doc.meta is None else doc
                for doc in content.entities
            )
        }
    )
    assert content_fingerprint(padded) == content_fingerprint(content)
    assert [entity_fingerprint(doc) for doc in padded.entities] == [entity_fingerprint(doc) for doc in content.entities]
    world = parse_world_folder(sample.spec.world_folder, load_world_folder(sample.spec))
    documents = tuple(
        doc.model_copy(update={"meta": CharacterMeta()}) if doc.doc_type == "character" else doc
        for doc in world.documents
    )
    assert WorldSnapshot(edition=world.edition, documents=documents).binding == world.binding
