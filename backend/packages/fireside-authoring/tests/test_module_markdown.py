import pytest
from fireside_kernel.errors import ValidationError
from fireside_authoring.markdown.module import module_files, parse_module_files
from fireside_models.world import document_paths

MANIFEST = ("module.md", "---\ntitle: Belfry\n---\n\nA buried bell.")
FILES = [
    MANIFEST,
    (
        "Cast/Selene.md",
        "---\ntype: character\nmeta:\n  seat: player\nsummary: A scholar\nattributes:\n  hp: 12\n  equipment: [rope, torch]\n---\n\nI forged the bell.",
    ),
    ("Lore/Places/Tower.md", "The bronze bell belongs to [[Selene|the scholar]]."),
]


def test_tree_round_trip_preserves_seats_attributes_links_and_paths():
    content = parse_module_files(FILES).content
    assert content.characters[0].attributes == {"hp": 12, "equipment": ["rope", "torch"]}
    assert content.characters[0].summary == "A scholar"
    assert content.seated == ((content.characters[0], "player"),)
    assert set(document_paths(content.file_tree).values()) == {("Cast",), ("Lore", "Places")}
    assert parse_module_files(module_files(content)).content == content


def test_retired_seat_front_matter_lifts_into_typed_metadata():
    legacy = [
        MANIFEST,
        (
            "Cast/Selene.md",
            "---\ntype: character\nseat: npc\nseat_order: 1\ngoal: Ring the bell\n---\n\nI forged the bell.",
        ),
    ]
    content = parse_module_files(legacy).content
    assert content.seated == ((content.characters[0], "npc"),)
    exported = dict(module_files(content))["Cast/Selene.md"]
    assert "meta:\n  seat: npc" in exported and "goal" not in exported


def test_same_named_documents_in_different_folders_round_trip():
    content = parse_module_files(FILES + [("Other/Selene.md", "A distant namesake.")]).content
    selenes = [e for e in content.entities if e.name == "Selene"]
    assert len(selenes) == 2 and len({e.id for e in selenes}) == 2
    assert parse_module_files(module_files(content)).content == content


@pytest.mark.parametrize(
    "data",
    [
        [],
        [MANIFEST, ("../Path.md", "a")],
        FILES + [("Cast/SeleneDuplicate.md", "---\nname: Selene\n---\nb")],
        [MANIFEST, ("Tower.md", "---\nseat: npc\n---\na")],
    ],
)
def test_invalid_paths_seats_and_duplicate_names_are_rejected(data):
    with pytest.raises(ValidationError):
        parse_module_files(data)
