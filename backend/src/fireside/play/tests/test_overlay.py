"""A game's module version, bound worlds and rule snapshot read as one library: what each reference reads."""

from __future__ import annotations

import json

import pytest
from fireside_kernel.errors import ValidationError

from fireside.models.document_index import SnapshotRef
from fireside.models.ids import EntityId, RuleSnapshotId, WorldId
from fireside.models.module import ModuleContent
from fireside.models.rule import DocumentTypeSchema, RuleDocument, RuleSnapshot
from fireside.models.world import DocumentSource, Entity, LibraryEntry, TreeNode, WorldSource
from fireside.play.overlay import (
    DocType,
    Library,
    LibraryDoc,
    checked_doc_type,
    doc_types,
    excerpt,
    library,
    module_docs,
    shadowed,
    snapshots,
)
from tests.support.cjk import COUNTER, HIDDEN, RULE_LABEL, SILVER_NOTE, UNDER, WIDE_COLON, WORLD_LABEL

VERSION = "mvr_overlay"
MODULE_WORLD = WorldId("wld_module")
LORE = WorldSource(world_id=WorldId("wld_lore"), name="Harbor Lore", snapshot_id="wsn_lore")


def entity(key: str, name: str, doc_type: str = "text", **fields) -> Entity:
    return Entity(id=EntityId(key), container_id=MODULE_WORLD, name=name, doc_type=doc_type, **fields)


def content(*placed: tuple[str, Entity], sources: tuple[WorldSource, ...] = (LORE,)) -> ModuleContent:
    """A module version whose documents sit in the named folders; an empty folder name is the top level."""
    folders = {folder for folder, _ in placed if folder}
    tree = [TreeNode(id=f"fld_{folder}", kind="folder", name=folder) for folder in sorted(folders)]
    tree += [TreeNode(id=doc.id, kind="file", parent_id=f"fld_{folder}" if folder else None) for folder, doc in placed]
    return ModuleContent(
        title="Overlay", sources=sources, entities=tuple(doc for _, doc in placed), file_tree=tuple(tree)
    )


def row(key: str, name: str, doc_type: str = "text", *, source: WorldSource = LORE, **fields) -> LibraryEntry:
    return LibraryEntry(
        snapshot_id=source.snapshot_id,
        document_id=EntityId(key),
        name=name,
        doc_type=doc_type,
        world_name=source.name,
        **fields,
    )


def rules(*paths: str, doc_types: tuple[DocumentTypeSchema, ...] = ()) -> RuleSnapshot:
    documents = tuple(
        RuleDocument(
            id=EntityId(f"ent_r_{index}"), container_id=WorldId("wld_rules"), name=path.split("/")[-1], path=path
        )
        for index, path in enumerate(paths)
    )
    return RuleSnapshot(
        id=RuleSnapshotId("rsn_overlay"),
        system="harness",
        title="Harness Rules",
        fingerprint="overlay",
        doc_types=doc_types,
        file_tree=(),
        documents=documents,
    )


def table() -> Library:
    """An adventure with a cast in a folder, a rewritten world document, two free world documents and rules."""
    module = content(
        ("Cast", entity("ent_mara", "Mara", "character", aliases=("Captain",))),
        ("", entity("ent_tavern", "Tavern")),
        ("", entity("ent_act", "Act 1: Arrival")),
        (
            "",
            entity(
                "ent_old_beacon",
                "Old Beacon",
                source=DocumentSource(snapshot_id=LORE.snapshot_id, document_id=EntityId("ent_w_beacon")),
            ),
        ),
    )
    world = (
        row("ent_w_beacon", "Beacon", aliases=("Lighthouse",)),
        row("ent_w_serpent", "Sea Serpent", "creature", aliases=("Wyrm",)),
        row("ent_w_pier", "Pier"),
    )
    return library(VERSION, module, world, rules("Playing the Game/D20 Tests", "Combat"))


def read(docs: Library, ref: str) -> tuple[str, str]:
    doc = docs.resolve(ref)
    return doc.layer, doc.name


def refused(docs: Library, ref: str) -> ValidationError:
    with pytest.raises(ValidationError) as error:
        docs.resolve(ref)
    return error.value


def test_a_path_an_id_a_name_or_an_alias_reads_a_document_of_any_layer_without_a_prefix():
    docs = table()
    for ref in ("Cast/Mara", "cast / mara", "/Cast/Mara/", "ent_mara", "Mara", "mara", "Captain", "[[Mara]]"):
        assert read(docs, ref) == ("module", "Mara"), ref
    assert read(docs, "[[Captain|the captain]]") == ("module", "Mara")
    for ref in ("Harbor Lore/Sea Serpent", "harbor lore/sea serpent", "wsn_lore/ent_w_serpent", "ent_w_serpent"):
        assert read(docs, ref) == ("world", "Sea Serpent"), ref
    assert read(docs, "Sea Serpent") == read(docs, "Wyrm") == ("world", "Sea Serpent")
    for ref in ("Playing the Game/D20 Tests", "D20 Tests", "d20 tests", "ent_r_0", "Combat"):
        assert docs.resolve(ref).layer == "rule", ref
    # A name that holds a colon reads whole, before any part of it is taken for a qualifier.
    assert read(docs, "Act 1: Arrival") == ("module", "Act 1: Arrival")
    assert {doc.layer: doc.doc_type for doc in docs.docs} == {"module": "text", "world": "text", "rule": "rule"}


def test_a_module_document_that_stands_for_a_world_document_answers_to_both_and_is_read_once():
    docs = table()
    world_refs = ("Beacon", "Lighthouse", "Harbor Lore/Beacon", "wsn_lore/ent_w_beacon", "ent_w_beacon")
    for ref in ("Old Beacon", "Harbor Lore/Old Beacon", "ent_old_beacon", *world_refs):
        assert read(docs, ref) == ("module", "Old Beacon"), ref
    assert read(docs, "world:Beacon") == read(docs, "world:Harbor Lore/Beacon") == ("module", "Old Beacon")
    # The world document itself is not in the library, so nothing finds or reads it beside the module document.
    assert docs.get(SnapshotRef(kind="world", id=LORE.snapshot_id), "ent_w_beacon") is None
    assert [doc.name for doc in docs.docs if doc.layer == "world"] == ["Sea Serpent", "Pier"]
    assert docs.exact_ref(docs.resolve("Beacon")) == "Old Beacon"
    # Without the world's listing the module document still answers to the references that need no listing.
    alone = Library(module_docs(VERSION, table_content := content(*_rewrite())))
    assert shadowed(table_content) == {(LORE.snapshot_id, "ent_w_beacon")}
    for ref in ("Old Beacon", "Harbor Lore/Old Beacon", "wsn_lore/ent_w_beacon", "ent_w_beacon"):
        assert alone.resolve(ref).name == "Old Beacon", ref
    assert alone.find("Beacon") is None


def _rewrite() -> tuple[tuple[str, Entity], ...]:
    source = DocumentSource(snapshot_id=LORE.snapshot_id, document_id=EntityId("ent_w_beacon"))
    return (("", entity("ent_old_beacon", "Old Beacon", source=source)),)


def test_the_path_the_directory_lists_always_reads_the_module_document():
    module = content(("", entity("ent_combat", "Combat")), ("", entity("ent_pier", "Pier")))
    docs = library(VERSION, module, (row("ent_w_pier", "Pier"),), rules("Combat", "Playing the Game/Combat"))
    # The module overrides the layers under it: its own paths never become ambiguous.
    assert docs.resolve("Combat").doc_id == docs.resolve("combat").doc_id == "ent_combat"
    assert docs.resolve("Pier").layer == "module"
    module_only = Library(module_docs(VERSION, module))
    assert module_only.at("Combat") is not None and module_only.at("combat") is None
    # The documents under it keep a reference of their own, which a search returns for them.
    world, top, nested = (doc for doc in docs.docs if doc.layer != "module")
    assert [docs.exact_ref(doc) for doc in (world, top, nested)] == [
        "Harbor Lore/Pier",
        "rule:Combat",
        "Playing the Game/Combat",
    ]
    assert docs.resolve("rule:Combat") is top and docs.resolve("RULE : combat") is top


def test_a_name_that_unrelated_documents_share_is_refused_with_the_exact_ref_of_each():
    module = content(
        ("Scenes", entity("ent_vault", "Vault")),
        ("Cast", entity("ent_mara", "Mara", "character", aliases=("Keeper",))),
        ("Cast", entity("ent_oren", "Oren", "character", aliases=("Keeper", "Mara"))),
    )
    world = (row("ent_w_vault", "Vault", "location"), row("ent_w_gate", "Gate"))
    docs = library(VERSION, module, world, rules("Vault", "Gates/Gate"))
    error = refused(docs, "Vault")
    choices = [
        {"ref": "Scenes/Vault", "doc_type": "text"},
        {"ref": "Harbor Lore/Vault", "doc_type": "location"},
        {"ref": "rule:Vault", "doc_type": "rule"},
    ]
    assert error.details == {"candidates": choices}
    assert error.message == (
        "'Vault' matches 3 documents. Use the exact ref of the one you mean: " + json.dumps(choices) + "."
    )
    # Each choice reads its own document in one step.
    assert [docs.resolve(choice["ref"]).layer for choice in choices] == ["module", "world", "rule"]
    assert refused(docs, "gate").details == {
        "candidates": [{"ref": "Harbor Lore/Gate", "doc_type": "text"}, {"ref": "Gates/Gate", "doc_type": "rule"}]
    }
    # An alias two documents share is refused the same way, and a name reads before any alias.
    assert refused(docs, "Keeper").details == {
        "candidates": [{"ref": "Cast/Mara", "doc_type": "character"}, {"ref": "Cast/Oren", "doc_type": "character"}]
    }
    assert docs.resolve("Mara").doc_id == "ent_mara"
    with pytest.raises(ValidationError, match="matches 2 documents"):
        Library(module_docs(VERSION, module)).find("keeper")


def test_every_document_keeps_a_reference_that_reads_it_and_no_other():
    twin = WorldSource(world_id=WorldId("wld_twin"), name="Harbor Lore", snapshot_id="wsn_twin")
    module = content(
        ("Harbor Lore", entity("ent_gate", "Gate")),
        ("", entity("ent_combat", "Combat")),
        ("", entity("ent_label", "rule:Combat")),
        ("Notes", entity("ent_note_a", "Note")),
        ("Notes", entity("ent_note_b", "Note")),
        sources=(LORE, twin),
    )
    world = (
        row("ent_w_gate", "Gate"),
        row("ent_w_guard_a", "Guard"),
        row("ent_w_guard_b", "Guard"),
        row("ent_w_pier", "Pier"),
        row("ent_t_pier", "Pier", source=twin),
        row("ent_w_serpent", "Sea Serpent"),
    )
    docs = library(VERSION, module, world, rules("Combat", "Playing/Combat", "Harbor Lore/Sea Serpent", "Note"))
    refs = {doc.doc_id: docs.exact_ref(doc) for doc in docs.docs}
    assert len(set(refs.values())) == len(docs.docs)
    for doc in docs.docs:
        assert docs.resolve(refs[doc.doc_id]) is doc, refs[doc.doc_id]
    assert refs == {
        "ent_gate": "Harbor Lore/Gate",
        "ent_combat": "Combat",
        "ent_label": "rule:Combat",
        # Two documents at one path, and a rule document whose qualified reference a module document took.
        "ent_note_a": "ent_note_a",
        "ent_note_b": "ent_note_b",
        "ent_r_0": "ent_r_0",
        "ent_w_gate": "world:Harbor Lore/Gate",
        # A world that uses a name twice, and two worlds of one name.
        "ent_w_guard_a": "wsn_lore/ent_w_guard_a",
        "ent_w_guard_b": "wsn_lore/ent_w_guard_b",
        "ent_w_pier": "wsn_lore/ent_w_pier",
        "ent_t_pier": "wsn_twin/ent_t_pier",
        "ent_w_serpent": "Harbor Lore/Sea Serpent",
        "ent_r_1": "Playing/Combat",
        "ent_r_2": "rule:Harbor Lore/Sea Serpent",
        "ent_r_3": "rule:Note",
    }
    # A reference several documents share names them by those references.
    assert refused(docs, "Note").details == {
        "candidates": [
            {"ref": "ent_note_a", "doc_type": "text"},
            {"ref": "ent_note_b", "doc_type": "text"},
            {"ref": "rule:Note", "doc_type": "rule"},
        ]
    }


def test_a_translated_or_invented_prefix_is_called_a_prefix_and_never_a_missing_document():
    docs = table()
    for label, name in (
        (RULE_LABEL + WIDE_COLON, "D20 Tests"),
        (WORLD_LABEL + WIDE_COLON, "Sea Serpent"),
        (RULE_LABEL + ": ", "Kraken"),
        ("module:", "Tavern"),
        ("Doc : ", "Cast/Mara"),
    ):
        error = refused(docs, label + name)
        assert error.message == (
            f"Document references take no prefix, and {label + name!r} begins with one "
            f"({label.strip(' :' + WIDE_COLON)!r}). Pass the plain name or path instead, "
            f'"{name}", or find the document with search_docs("{name}", doc_type=...).'
        )
        assert "No document" not in error.message
    # Words before a colon are no prefix, and neither is a path.
    assert refused(docs, "Act 9: Nothing").message.startswith("No document of this game matches 'Act 9: Nothing'.")
    assert refused(docs, "Cast/Nobody: x").message.startswith("No document of this game matches")


def test_the_qualifiers_of_earlier_builds_still_read_and_fall_back_to_every_layer():
    docs = table()
    for ref in ("rule:Combat", "RULE: combat", "Rule:Playing the Game/D20 Tests", "rule:/Combat/", "[[rule:Combat]]"):
        assert docs.resolve(ref).layer == "rule", ref
    for ref in ("world:Sea Serpent", "world:Harbor Lore/Sea Serpent", "World : harbor lore/sea serpent", "world:Wyrm"):
        assert read(docs, ref) == ("world", "Sea Serpent"), ref
    # A qualifier that names the wrong layer still reads the one document that goes by the name.
    assert read(docs, "rule:Tavern") == ("module", "Tavern")
    assert docs.resolve("world:D20 Tests").layer == "rule"
    assert refused(docs, "rule:Kraken").message.startswith("No document of this game matches 'Kraken'.")
    for empty in ("", "  ", "/", "rule:", "world: /", "[[ ]]"):
        assert refused(docs, empty).message == "Supply a document path or name.", empty


def test_an_unknown_reference_points_to_search_and_names_nothing_else():
    docs = table()
    for ref in ("Kraken", "[[Kraken]]", "Cast/Kraken", SILVER_NOTE):
        error = refused(docs, ref)
        assert error.message == (
            f"No document of this game matches {ref.strip('[]')!r}. Find it with search_docs(query), narrowing with "
            "one of available_doc_types when you know its type, then read it by the ref that search returns."
        )
        assert error.details == {}
    assert docs.find("Kraken") is None and docs.find("") is None


def test_the_snapshots_of_a_game_are_its_module_version_its_worlds_and_its_rules():
    module = content(*_rewrite())
    assert snapshots(VERSION, module, "rsn_overlay") == (
        SnapshotRef(kind="module", id=VERSION),
        SnapshotRef(kind="world", id="wsn_lore"),
        SnapshotRef(kind="rule", id="rsn_overlay"),
    )
    assert snapshots(VERSION, content(sources=()), None) == (SnapshotRef(kind="module", id=VERSION),)


def test_document_types_list_what_the_material_holds_in_a_fixed_order():
    module = content(("", entity("ent_mara", "Mara", "character")), ("", entity("ent_note", "Note", "handout")))
    creature = DocumentTypeSchema(key="creature", label="Creature", description="A stat block")
    unused = DocumentTypeSchema(key="spell", label="Spell")
    bound = rules("Combat", doc_types=(creature, unused))
    types = doc_types(module, ["text", "creature"], bound)
    assert [item.view() for item in types] == [
        {"doc_type": "character", "label": "Character"},
        {"doc_type": "creature", "label": "Creature", "description": "A stat block"},
        {"doc_type": "handout", "label": "handout"},
        {"doc_type": "text", "label": "Text"},
        {"doc_type": "rule", "label": "Rule", "description": "The rule documents of Harness Rules"},
    ]
    # The order never depends on how the material was listed, so the frozen reference stays byte for byte.
    assert doc_types(module, ["creature", "text", "text"], bound) == types
    assert [item.key for item in doc_types(module, [], None)] == ["character", "handout"]
    assert [item.key for item in doc_types(module, [], rules())] == ["character", "handout"]
    own = content(("", entity("ent_rule", "House Rule", "rule")))
    assert [item.key for item in doc_types(own, [], bound)] == ["rule"]


def test_a_document_type_filter_goes_by_key_or_label_and_an_unknown_one_lists_the_valid_ones():
    types = (DocType("character", "Character"), DocType("creature", "Creature"), DocType("rule", "Rule"))
    assert checked_doc_type(types, "creature") == checked_doc_type(types, " Creature ") == "creature"
    assert checked_doc_type(types, "RULE") == "rule"
    with pytest.raises(ValidationError) as error:
        checked_doc_type(types, "world")
    assert error.value.message == (
        "No document of this game has doc_type 'world'. Its available_doc_types are: character, creature, rule. "
        "Pass one of them, or omit doc_type to search every type."
    )
    assert error.value.details == {"available_doc_types": ["character", "creature", "rule"]}


def test_an_excerpt_is_the_summary_or_the_text_around_the_match():
    long = "The harbor wakes. " * 12
    summarised = entity("ent_a", "Tavern", summary="A **quiet** hearth.", body_markdown=long)
    assert excerpt(summarised, "harbor") == "A quiet hearth."
    body = entity("ent_b", "Cellar", body_markdown=f"# Cellar\n\n{long}The old ledger hides a brass key. {long}")
    found = excerpt(body, "brass ledger")
    assert found.startswith("…") and found.endswith("…") and "old ledger hides a brass key" in found
    assert len(found) <= 162 and "#" not in found
    assert excerpt(body, "kraken") == ("Cellar " + long)[:160].strip() + "…"
    # Chinese text is found where the query is written, and failing that by two characters of it.
    chinese = entity("ent_c", "Counting House", body_markdown=f"{long}{SILVER_NOTE}{HIDDEN}{COUNTER}{UNDER}")
    assert SILVER_NOTE + HIDDEN in excerpt(chinese, SILVER_NOTE)
    assert COUNTER + UNDER in excerpt(chinese, COUNTER + SILVER_NOTE[0])
    attributes = entity("ent_d", "Mara", attributes={"hp": 10, "trait": "Sea legs"})
    assert excerpt(attributes, "sea legs") == "hp: 10 trait: Sea legs"
    image = entity("ent_e", "Map", body_markdown="Fog.\n\n![Harbor chart](asset:med_chart01)\n")
    assert excerpt(image, "chart") == "Fog. [image: Harbor chart]"
    assert excerpt(entity("ent_f", "Empty"), "anything") == ""


def test_library_documents_compare_by_what_reads_them():
    one = LibraryDoc("module", VERSION, "ent_a", "text", "A", ("A",), ("ent_a",), ("A",), ())
    same = LibraryDoc("module", VERSION, "ent_a", "text", "A", ("A",), ("ent_a",), ("A",), (), entity("ent_a", "A"))
    assert one == same and one.path == "A"
