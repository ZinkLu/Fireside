from __future__ import annotations

import pytest
from fireside_docs.collaboration import (
    apply_update,
    export_updates,
    initial_body_state,
    open_body,
    project,
    read_document,
    replace_markdown,
)
from fireside_docs.document import (
    DocumentLinkTarget,
    DocumentMark,
    DocumentNode,
    LinkCatalog,
    bind_document_links,
    document_from_markdown,
    document_markdown,
    document_needs_source,
    markdown_excerpt,
    remap_document_entity_ids,
    rename_document_links,
)
from fireside_docs.wiki_grammar import rename_links, targets
from fireside_kernel.errors import ValidationError


def test_markdown_parser_handles_rich_blocks_underscore_emphasis_and_wiki_links() -> None:
    original = (
        "# Greyport\n\n"
        "_**Surprise.**_ A _story_, __bold__, (_emphasis_), **[[Harbor|Old harbor]]**, "
        "and under_score with \\_literal\\_ and &amp;.\n\n"
        "- Harbor\n  - Lighthouse\n- City\n\n"
        "1. Arrive\n2. Explore\n\n"
        "> Quote\n\n"
        "```ts\nconst x = '<tag>';\n```\n\n"
        "| Location | Count |\n| --- | --- |\n| [[Bell]] | 3 |\n\n"
        "___"
    )
    tree = document_from_markdown(original)
    assert [b.type for b in tree.content] == [
        "heading",
        "paragraph",
        "bulletList",
        "orderedList",
        "blockquote",
        "codeBlock",
        "table",
        "horizontalRule",
    ]
    para = tree.content[1].content
    assert para[0] == DocumentNode(type="text", text="Surprise.", marks=(DocumentMark("bold"), DocumentMark("italic")))
    wiki = next(n for n in para if n.type == "wikiReference")
    assert wiki.attr("target") == "Harbor"
    assert wiki.marks == (DocumentMark("bold"),)
    assert wiki.content == (DocumentNode(type="text", text="Old harbor"),)

    rendered = document_markdown(tree)
    assert "under_score" in rendered
    assert "\\_literal\\_" in rendered
    assert "&amp;" in rendered
    assert "**[[Harbor|Old harbor]]**" in rendered
    assert document_from_markdown(rendered) == tree


def test_markdown_parser_isolates_unsupported_blocks_into_source_blocks() -> None:
    for block in ("![Map](map.png)", "<aside>Preserve HTML</aside>", "- [x] Found\n- [ ] Open"):
        source = f"# Greyport\n\nAn **intro** to [[Bell]].\n\n{block}\n\nFinal *line*."
        assert document_needs_source(source)
        tree = document_from_markdown(source)
        assert [b.type for b in tree.content] == ["heading", "paragraph", "sourceBlock", "paragraph"]
        assert tree.content[2].attr("markdown") == block
        assert document_markdown(tree) == source

    ref_source = "Opening [notes][src]\n\nEnding\n\n[src]: https://example.com"
    ref_tree = document_from_markdown(ref_source)
    assert [b.type for b in ref_tree.content] == ["sourceBlock"]
    assert ref_tree.content[0].attr("markdown") == ref_source


def test_loro_roundtrip_and_concurrent_merge_preserve_rich_nodes_and_character_ids() -> None:
    seed = initial_body_state("Bell 🔔 and **[[Harbor|the bay]]**")
    first = open_body(seed)
    second = open_body(seed)

    v1 = first.oplog_vv
    replace_markdown(first, "Ancient Bell 🔔 and **[[Harbor|the bay]]**")
    u1 = export_updates(first, v1)

    v2 = second.oplog_vv
    replace_markdown(second, "Bell 🔔 and **[[Harbor|the bay]]** rings")
    u2 = export_updates(second, v2)

    apply_update(first, u2)
    apply_update(second, u1)
    assert project(first) == project(second) == "Ancient Bell 🔔 and **[[Harbor|the bay]]** rings"
    assert read_document(first) == read_document(second)


def test_loro_invalid_update_raises_validation_error() -> None:
    doc = open_body(initial_body_state("Hello"))
    with pytest.raises(ValidationError):
        apply_update(doc, b"corrupt-loro-bytes")


def test_rename_updates_named_links_in_grammar_and_ast() -> None:
    body = "[[Bell]] and [[bell|toll]], `[[Bell]]` and \\[[Bell]]"
    assert list(targets(body)) == ["Bell", "bell"]
    assert rename_links(body, "Bell", "Tower") == "[[Tower]] and [[Tower|toll]], `[[Bell]]` and \\[[Bell]]"

    tree = document_from_markdown("See **[[Bell]]** and [[bell|toll]]")
    renamed = rename_document_links(tree, "Bell", "Tower")
    assert document_markdown(renamed) == "See **[[Tower]]** and [[Tower|toll]]"


def test_entity_id_links_disambiguate_same_named_folders_rename_and_remap() -> None:
    catalog = LinkCatalog(
        [
            DocumentLinkTarget(entity_id="ent_ch1", name="Map", folder=("Chapter 1",)),
            DocumentLinkTarget(entity_id="ent_ch2", name="Map", folder=("Chapter 2",)),
            DocumentLinkTarget(entity_id="ent_bell", name="Bell", folder=("Landmarks",), aliases=("Chime",)),
        ]
    )
    source = "Visit [[Chapter 1/Map]], [[Chapter 2/Map|South]], and [[Chime]]."
    parsed = document_from_markdown(source)
    bound = bind_document_links(parsed, catalog, current_folder=("Chapter 1",))

    refs = [n for n in bound.content[0].content if n.type == "wikiReference"]
    assert [r.attr("entityId") for r in refs] == ["ent_ch1", "ent_ch2", "ent_bell"]
    assert [r.attr("target") for r in refs] == ["Chapter 1/Map", "Chapter 2/Map", "Bell"]
    assert (
        document_markdown(bound, catalog=catalog)
        == "Visit [[Chapter 1/Map]], [[Chapter 2/Map|South]], and [[Bell|Chime]]."
    )

    # Renaming Chapter 1/Map only updates ent_ch1, never ent_ch2.
    renamed = rename_document_links(
        bound,
        "Map",
        "Chart",
        entity_id="ent_ch1",
        new_target="Chart",
        previous_path="Chapter 1/Map",
        unique_previous=False,
    )
    next_catalog = LinkCatalog(
        [
            DocumentLinkTarget(entity_id="ent_ch1", name="Chart", folder=("Chapter 1",)),
            DocumentLinkTarget(entity_id="ent_ch2", name="Map", folder=("Chapter 2",)),
            DocumentLinkTarget(entity_id="ent_bell", name="Bell", folder=("Landmarks",)),
        ]
    )
    assert document_markdown(renamed, catalog=next_catalog) == "Visit [[Chart]], [[Map|South]], and [[Bell|Chime]]."

    # Remapping entityIds across a world fork preserves structure and rewrites bound IDs.
    remapped = remap_document_entity_ids(bound, {"ent_ch1": "ent_fork1", "ent_ch2": "ent_fork2"})
    remapped_refs = [n for n in remapped.content[0].content if n.type == "wikiReference"]
    assert [r.attr("entityId") for r in remapped_refs] == ["ent_fork1", "ent_fork2", "ent_bell"]

    # Loro round-trip preserves entityId attributes.
    doc = open_body(initial_body_state(""))
    from fireside_docs.collaboration import write_document

    write_document(doc, remapped)
    assert read_document(doc) == remapped


def test_card_excerpt_uses_readable_prose_and_limits_its_length():
    body = (
        "# The harbor\n\n![Map](asset:med_pier)\n\nTake the **last** boat to [[Quay|the old quay]].\n\nLater details."
    )
    assert markdown_excerpt(body) == "Take the last boat to the old quay."
    assert markdown_excerpt("# One heading") == "One heading"
    assert markdown_excerpt("![Map](asset:med_pier)") == ""
    assert markdown_excerpt("a" * 141) == "a" * 139 + "…"
