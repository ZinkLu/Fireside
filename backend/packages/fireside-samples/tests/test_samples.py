import pytest
from fireside_kernel.errors import DomainError
from fireside_kernel.front_matter import split_front_matter
from fireside_samples.play import (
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


def test_spring_pavilion_seats_the_characters_with_their_own_agency_and_leaves_the_rest_to_the_gm():
    from fireside_authoring.markdown.module import parse_module_files

    content = parse_module_files(load_play_sample("spring-pavilion").files).content
    seats = {character.avatar_ref: role for character, role in content.seated}
    assert seats == {
        "assets/C01-ma-changshun.png": "player",
        "assets/C02-fang-xiaoman.png": "player",
        # Seated NPCs decide for themselves from knowledge the GM's context should not mix in: the innkeeper and
        # the swordsman of the opening scene, the physician who guards the house, and the merchant who can be turned.
        "assets/C03-feng-erniang.png": "npc",
        "assets/C04-he-qi.png": "npc",
        "assets/C05-jin-degui.png": "npc",
        "assets/C06-jiang-wenxiu.png": "npc",
    }
    # Everyone else is an extra the GM voices: the bedridden swordsman and the hired killer the module scripts for
    # the GM, the mute servant whose every choice rests with others, the guard and the three hired hands.
    extras = {doc.avatar_ref for doc in content.entities if doc.doc_type == "character"} - set(seats)
    assert extras == {
        "assets/C07-shen-ping.png",
        "assets/C08-ya-huoji.png",
        "assets/C09-du-zhili.png",
        "assets/C10-zhao-si.png",
        "assets/C11-fur-carter.png",
    }


def test_spring_pavilion_cards_name_the_people_their_characters_already_know():
    from fireside_authoring.markdown.module import parse_module_files

    # A seat reads its own card and never the GM's documents, so whom it would recognize has to be on the card.
    acquaintances = {
        "ma-changshun": {"jiang-wenxiu", "feng-erniang"},
        "fang-xiaoman": {"jiang-wenxiu"},
        "feng-erniang": {"ma-changshun", "jiang-wenxiu"},
        "jin-degui": {"jiang-wenxiu"},
        "jiang-wenxiu": {"ma-changshun", "fang-xiaoman", "feng-erniang"},
    }
    content = parse_module_files(load_play_sample("spring-pavilion").files).content
    cards = {doc.avatar_ref.partition("-")[2].removesuffix(".png"): doc for doc in content.characters}
    for who, known in acquaintances.items():
        for other in known:
            names = (cards[other].name, *cards[other].aliases)
            assert any(name in cards[who].body_markdown for name in names), f"{who} does not know {other}"


def test_spring_pavilion_public_description_resolves_the_disguised_carters_card():
    from fireside_authoring.markdown.module import parse_module_files
    from tests.support.cjk import han

    content = parse_module_files(load_play_sample("spring-pavilion").files).content
    public_label = han(0x6BE1, 0x5E3D, 0x5916, 0x4E61, 0x4EBA)
    nickname = han(0x8001, 0x9E5E)
    (carter,) = [doc for doc in content.characters if public_label in doc.aliases]
    assert carter.avatar_ref == "assets/C11-fur-carter.png"
    assert nickname in carter.aliases
    assert public_label in carter.body_markdown and nickname in carter.body_markdown


def test_spring_pavilion_ties_its_heavy_snow_perception_penalty_to_being_out_in_the_snow():
    from fireside_authoring.markdown.module import parse_module_files
    from tests.support.cjk import DISADVANTAGE, HEAVY_SNOW, INDOORS, OUTDOORS, PERCEPTION

    content = parse_module_files(load_play_sample("spring-pavilion").files).content
    stated = [
        (doc.name, line)
        for doc in content.entities
        for line in doc.body_markdown.splitlines()
        if HEAVY_SNOW in line and PERCEPTION in line and DISADVANTAGE in line
    ]
    # The house rules, the GM manual and the quick reference each state the penalty; every statement keeps the
    # qualifier the rule depends on, so no summary of it can reach a character sitting indoors.
    assert len(stated) == 3
    for name, line in stated:
        assert OUTDOORS in line and INDOORS in line, name


def test_unknown_sample_is_refused():
    with pytest.raises(DomainError):
        load_play_sample("missing")
    assert not has_play_sample("../play")


def test_spring_pavilion_binds_every_character_scene_and_title_page_image():
    from fireside_docs.body_images import ARCHIVE_PREFIX, extract_body_images
    from fireside_authoring.service.packages import parse_asset_manifest, validate_module_assets
    from fireside_authoring.markdown.module import module_sources, parse_module_sources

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
        "assets/C10-zhao-si.png",
        "assets/C11-fur-carter.png",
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

    cover = "assets/P01-snowbound-baiyang.webp"
    assert set(manifest) == expected_portraits | expected_default_locations | expected_alt_locations | {
        cover,
        "assets/U01-character-card-bg.webp",
        "assets/U02-character-card-paper.webp",
        "assets/U03-ink-divider.webp",
    }
    layout = next(doc for doc in folder.content.entities if doc.doc_type == "table_ui")
    assert set(layout.meta.assets) == {"card_bg", "card_paper", "ink_divider"}
    assert all(manifest[path].role == "other" for path in layout.meta.assets.values())
    assert set(sample.asset_files) == set(manifest)
    portraits = {path: item for path, item in manifest.items() if item.role == "portrait"}
    scenes = {path: item for path, item in manifest.items() if item.role == "scene"}
    assert set(portraits) == expected_portraits
    assert set(scenes) == expected_default_locations | expected_alt_locations
    assert all(item.focus is not None for item in portraits.values())

    characters = [entity for entity in folder.content.entities if entity.doc_type == "character"]
    assert len(characters) == len(expected_portraits)
    assert {entity.avatar_ref for entity in characters} == expected_portraits
    carter = next(doc for doc in characters if doc.avatar_ref == "assets/C11-fur-carter.png")
    assert len(set(carter.aliases)) == 5  # Three names, the public occupation and the opening disguise.

    page = folder.content.entity(folder.content.front_page_id)
    assert page.avatar_ref == sample.spec.cover_ref == cover
    assert manifest[cover].role == "cover" and manifest[cover].stage_frame
    illustrations = extract_body_images(page.body_markdown, prefix=ARCHIVE_PREFIX)
    assert [f"{ARCHIVE_PREFIX}{img.asset_id}" for img in illustrations] == [
        "assets/L03-shen-residence-default.png",
        "assets/L01-spring-pavilion-default.png",
    ]
    assert page.body_markdown.startswith(sample.spec.description)
    for character, role in folder.content.seated:
        if role == "player":
            assert character.name in page.body_markdown
    leader = next(doc for doc in characters if doc.avatar_ref == "assets/C09-du-zhili.png")
    assert all(private not in page.body_markdown for private in (leader.name, carter.name, *carter.aliases[:3]))

    location_docs = [entity for entity in folder.content.entities if entity.avatar_ref in expected_default_locations]
    assert len(location_docs) == 3
    found_alts: set[str] = set()
    for doc in location_docs:
        body_imgs = extract_body_images(doc.body_markdown, prefix=ARCHIVE_PREFIX)
        assert len(body_imgs) == 1
        assert body_imgs[0].alt.strip()
        found_alts.add(f"{ARCHIVE_PREFIX}{body_imgs[0].asset_id}")
    assert found_alts == expected_alt_locations
