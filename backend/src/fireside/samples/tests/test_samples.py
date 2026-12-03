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
    assert spec.description and "CC-BY-4.0" in spec.license_note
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
