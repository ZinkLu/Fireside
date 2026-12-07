import pytest
from fireside_kernel.errors import DomainError
from fireside_kernel.front_matter import split_front_matter
from fireside.samples.play import (
    MANIFEST,
    has_play_sample,
    list_play_samples,
    load_play_sample,
    load_rule_folder,
    load_world_folder,
)


@pytest.mark.parametrize("name", ["spring-pavilion", "sunken-belfry"])
def test_bundled_adventures_publish_complete_documents_and_rule_sources(name):
    spec = next(spec for spec in list_play_samples() if spec.name == name)
    assert spec.description and "CC-BY-NC-SA-4.0" in spec.license_note and "CC-BY-4.0" in spec.license_note
    sample = load_play_sample(name)
    files = dict(sample.files)
    assert MANIFEST in files
    rule = dict(load_rule_folder(spec))
    world = dict(load_world_folder(spec))
    assert "rule.md" in rule and "Playing the Game/D20 Tests.md" in rule
    assert "world.md" in world and "Spells/Level 1/Shield.md" in world
    assert not any(path.startswith(("Monsters/", "Classes/")) for path in rule)
    assert "Equipment/Weapons/Battleaxe.md" in world
    seats = []
    for path, source in sample.files:
        front, body = split_front_matter(path, source)
        if (front.get("meta") or {}).get("seat"):
            seats.append(path)
            assert front["type"] == "character" and front["attributes"] and front["summary"] and body.strip()
    assert len(seats) >= 3


def test_unknown_sample_is_refused():
    with pytest.raises(DomainError):
        load_play_sample("missing")
    assert not has_play_sample("../play")


def test_spring_pavilion_bundles_all_fifteen_artwork_assets_with_strict_manifest_parity():
    from fireside_docs.body_images import ARCHIVE_PREFIX, extract_body_images
    from fireside.module.service.packages import parse_asset_manifest, validate_module_assets
    from fireside.world.markdown.module import module_sources, parse_module_sources

    sample = load_play_sample("spring-pavilion")
    sources = module_sources(sample.files, default_title=sample.spec.title)
    folder = parse_module_sources(sources)
    manifest = parse_asset_manifest(sources.front, sample.asset_files)
    validate_module_assets(folder.content, manifest)

    expected_portraits = {
        "assets/C01-ma-changshun.png",
        "assets/C02-fang-xiaoman.png",
        "assets/C03-feng-erniang.png",
        "assets/C04-he-qi.png",
        "assets/C05-jin-degui.png",
        "assets/C06-jiang-wenxiu.png",
        "assets/C07-shen-ping.png",
        "assets/C08-ya-huoji.png",
        "assets/C09-du-zhili.png",
    }
    expected_default_locations = {
        "assets/L01-spring-pavilion-default.png",
        "assets/L03-shen-residence-default.png",
        "assets/L05-old-wooden-pavilion-default.png",
    }
    expected_alt_locations = {
        "assets/L02-spring-pavilion-after-fight.png",
        "assets/L04-shen-residence-empty-sickroom.png",
        "assets/L06-old-wooden-pavilion-negotiation.png",
    }

    assert set(manifest) == expected_portraits | expected_default_locations | expected_alt_locations
    assert set(sample.asset_files) == set(manifest)
    portraits = {path: item for path, item in manifest.items() if item.role == "portrait"}
    scenes = {path: item for path, item in manifest.items() if item.role == "scene"}
    assert set(portraits) == expected_portraits
    assert set(scenes) == expected_default_locations | expected_alt_locations
    assert all(item.focus is not None for item in portraits.values())

    characters = [entity for entity in folder.content.entities if entity.doc_type == "character"]
    assert {entity.avatar_ref for entity in characters if entity.avatar_ref} == expected_portraits
    assert sum(1 for entity in characters if entity.avatar_ref is None) == 2

    location_docs = [entity for entity in folder.content.entities if entity.avatar_ref in expected_default_locations]
    assert len(location_docs) == 3
    found_alts: set[str] = set()
    for doc in location_docs:
        body_imgs = extract_body_images(doc.body_markdown, prefix=ARCHIVE_PREFIX)
        assert len(body_imgs) == 1
        assert body_imgs[0].alt.strip()
        found_alts.add(f"{ARCHIVE_PREFIX}{body_imgs[0].asset_id}")
    assert found_alts == expected_alt_locations
