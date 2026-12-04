"""Standalone body image parsing, lossless rewriting, sourceBlock parity, and play projection."""

from __future__ import annotations

from fireside_docs.body_images import (
    BodyImage,
    extract_body_archive_paths,
    extract_body_asset_ids,
    extract_body_images,
    format_body_image_block,
    parse_body_image_block,
    project_images_for_play,
    rewrite_body_asset_refs,
)
from fireside_docs.document import (
    DocumentLinkTarget,
    LinkCatalog,
    bind_document_links,
    document_from_markdown,
    document_markdown,
    rename_document_links,
)


def test_parse_standalone_asset_image_block():
    assert parse_body_image_block("![Snow night](asset:med_01ABC)") == BodyImage(alt="Snow night", asset_id="med_01ABC")
    assert parse_body_image_block("![](asset:med_1)") == BodyImage(alt="", asset_id="med_1")
    assert parse_body_image_block("   ![Tavern at dusk — snow](asset:med_tavern_1)  ") == BodyImage(
        alt="Tavern at dusk — snow", asset_id="med_tavern_1"
    )
    assert parse_body_image_block("![Archive](assets/med_01ABC)", prefix="assets/") == BodyImage(
        alt="Archive", asset_id="med_01ABC"
    )
    assert parse_body_image_block(
        "![Scene](assets/L02-spring-pavilion-after-fight.png)", prefix="assets/"
    ) == BodyImage(alt="Scene", asset_id="L02-spring-pavilion-after-fight.png")
    for bad_archive in (
        "![Traversal](assets/../secret.png)",
        "![Hidden](assets/.hidden.png)",
        "![Subdir](assets/sub/img.png)",
        "![DoubleDot](assets/a..b.png)",
    ):
        assert parse_body_image_block(bad_archive, prefix="assets/") is None, bad_archive

    # Reject non-matching forms: inline text, external URLs, relative paths, indented code, multiline, bad prefix
    for non_match in (
        "Text ![Snow](asset:med_1)",
        "![Snow](asset:med_1) trailing",
        "![External](https://example.com/a.png)",
        "![Relative](./img.png)",
        "![Archive](assets/med_1)",
        "![BadId](asset:ent_123)",
        '![WithTitle](asset:med_1 "title")',
        "    ![CodeBlock](asset:med_1)",
        "![One](asset:med_1)\n![Two](asset:med_2)",
        "> ![Quote](asset:med_1)",
        "- ![List](asset:med_1)",
    ):
        assert parse_body_image_block(non_match) is None, non_match


def test_format_body_image_block_round_trips():
    formatted = format_body_image_block("Line 1\nLine 2 [tag]", "med_42")
    assert formatted == "![Line 1 Line 2 [tag](asset:med_42)"
    assert parse_body_image_block(formatted) == BodyImage(alt="Line 1 Line 2 [tag", asset_id="med_42")


def test_extract_body_images_respects_standalone_paragraphs_and_code_fences():
    md = "\n".join(
        [
            "# Tavern",
            "![After heading](asset:med_heading)",
            "",
            "Intro with [[Mara]] and inline ![not standalone](asset:med_inline).",
            "",
            "![Snow night](asset:med_snow)",
            "",
            "Adjacent line before",
            "![Not standalone](asset:med_adj1)",
            "",
            "![Not standalone 2](asset:med_adj2)",
            "Adjacent line after",
            "",
            "![Setext heading](asset:med_setext)",
            "---",
            "",
            "```markdown",
            "![In fence](asset:med_fence)",
            "```",
            "![After fence](asset:med_after_fence)",
            "",
            "![External](https://example.com/a.png)",
            "",
            "![After brawl](asset:med_brawl)",
            "> Quoted line after image",
        ]
    )
    assert extract_body_images(md) == (
        BodyImage(alt="After heading", asset_id="med_heading"),
        BodyImage(alt="Snow night", asset_id="med_snow"),
        BodyImage(alt="After fence", asset_id="med_after_fence"),
        BodyImage(alt="After brawl", asset_id="med_brawl"),
    )
    assert extract_body_asset_ids(md) == {"med_heading", "med_snow", "med_after_fence", "med_brawl"}


def test_rewrite_body_asset_refs_is_lossless_and_only_rewrites_standalone_blocks():
    original = (
        "Prose with ![inline](asset:med_1) untouched.\n\n"
        "![Snow night](asset:med_1)\n\n"
        "```\n![Fenced](asset:med_1)\n```\n\n"
        "![After brawl](asset:med_2)\n"
    )
    packed = rewrite_body_asset_refs(
        original,
        {"med_1": "assets/med_1", "med_2": "assets/med_2"},
        from_prefix="asset:",
        to_prefix="",
    )
    assert "Prose with ![inline](asset:med_1) untouched." in packed
    assert "```\n![Fenced](asset:med_1)\n```" in packed
    assert "![Snow night](assets/med_1)" in packed
    assert "![After brawl](assets/med_2)" in packed
    assert extract_body_archive_paths(packed) == {"assets/med_1", "assets/med_2"}

    restored = rewrite_body_asset_refs(
        packed,
        {"assets/med_1": "med_new_1", "assets/med_2": "med_new_2"},
        from_prefix="assets/",
        to_prefix="asset:",
        match_with_prefix=True,
    )
    assert "![Snow night](asset:med_new_1)" in restored
    assert "![After brawl](asset:med_new_2)" in restored
    assert "Prose with ![inline](asset:med_1) untouched." in restored


def test_source_block_isolates_body_images_while_wikilinks_keep_auto_renaming():
    md = "Meet [[Mara]] inside.\n\n![Snow night](asset:med_snow)\n\nSee [[Mara|the watch officer]]."
    doc = document_from_markdown(md)
    assert [node.type for node in doc.content] == ["paragraph", "sourceBlock", "paragraph"]
    assert doc.content[1].attr("markdown") == "![Snow night](asset:med_snow)"
    assert parse_body_image_block(str(doc.content[1].attr("markdown"))) == BodyImage(
        alt="Snow night", asset_id="med_snow"
    )

    catalog = LinkCatalog([DocumentLinkTarget(entity_id="ent_mara", name="Mara")])
    bound = bind_document_links(doc, catalog)
    renamed_catalog = LinkCatalog([DocumentLinkTarget(entity_id="ent_mara", name="Captain Mara")])
    renamed = rename_document_links(bound, "Mara", "Captain Mara", entity_id="ent_mara")
    out = document_markdown(renamed, catalog=renamed_catalog)
    assert "[[Captain Mara]]" in out
    assert "[[Captain Mara|the watch officer]]" in out
    assert "![Snow night](asset:med_snow)" in out


def test_project_images_for_play_strips_asset_ids_and_urls():
    md = (
        "# Location\n\n"
        "![Snow night](asset:med_01ABC)\n\n"
        "![](asset:med_02DEF)\n\n"
        'Inline ![sigil](https://cdn.example.com/a_(1).png "Sigil") and ![map](<./local map.png>) here.\n\n'
        "Code span `![keep](asset:med_code)` stays.\n"
    )
    projected = project_images_for_play(md)
    assert "[image: Snow night]" in projected
    assert "\n[image]\n" in projected
    assert "Inline [image: sigil] and [image: map] here." in projected
    assert "med_01ABC" not in projected
    assert "med_02DEF" not in projected
    assert "https://cdn.example.com" not in projected
    assert "./local map.png" not in projected
    assert "`![keep](asset:med_code)`" in projected
