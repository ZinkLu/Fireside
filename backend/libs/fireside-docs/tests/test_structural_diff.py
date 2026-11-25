from __future__ import annotations

import loro
from fireside_docs.domain.collaboration import (
    ROOT_DOC_KEY,
    _apply_text_diff,
    apply_update,
    export_updates,
    initial_body_state,
    open_body,
    project,
    read_document,
    replace_markdown,
    write_document,
)
from fireside_docs.domain.document import (
    DocumentLinkTarget,
    LinkCatalog,
    bind_document_links,
    document_from_markdown,
    document_markdown,
    rename_document_links,
)

BASE_DOC = "# Sage\n\nPara A about old maps.\n\nPara B about dusty scrolls.\n\nPara C about candle wax."


def _fork_pair(markdown: str) -> tuple[loro.LoroDoc, loro.LoroDoc, loro.Frontiers, loro.VersionVector]:
    seed = initial_body_state(markdown)
    live = open_body(seed)
    live.peer_id = 2
    base_frontiers = live.oplog_frontiers
    base_vv = live.oplog_vv
    fork = live.fork_at(base_frontiers)
    fork.peer_id = 3
    return live, fork, base_frontiers, base_vv


def _child_ids(doc: loro.LoroDoc) -> list[loro.ContainerID]:
    root = doc.get_map(ROOT_DOC_KEY)
    children_entry = root.get("children")
    assert isinstance(children_entry, loro.ValueOrContainer.Container)
    children = children_entry.container
    assert isinstance(children, loro.LoroList)
    ids: list[loro.ContainerID] = []
    for idx in range(len(children)):
        item = children.get(idx)
        assert isinstance(item, loro.ValueOrContainer.Container)
        ids.append(item.container.id)
    return ids


def _child_text_ids(doc: loro.LoroDoc, block_index: int) -> list[loro.ContainerID]:
    root = doc.get_map(ROOT_DOC_KEY)
    children_entry = root.get("children")
    assert isinstance(children_entry, loro.ValueOrContainer.Container)
    children = children_entry.container
    assert isinstance(children, loro.LoroList)
    block_entry = children.get(block_index)
    assert isinstance(block_entry, loro.ValueOrContainer.Container)
    block_map = block_entry.container
    assert isinstance(block_map, loro.LoroMap)
    inlines_entry = block_map.get("children")
    assert isinstance(inlines_entry, loro.ValueOrContainer.Container)
    inlines = inlines_entry.container
    assert isinstance(inlines, loro.LoroList)
    ids: list[loro.ContainerID] = []
    for idx in range(len(inlines)):
        item = inlines.get(idx)
        assert isinstance(item, loro.ValueOrContainer.Container)
        ids.append(item.container.id)
    return ids


def _diff_container_ids(doc: loro.LoroDoc, since: loro.Frontiers) -> set[loro.ContainerID]:
    batch = doc.diff(since, doc.oplog_frontiers)
    return {cid for cid, _ in batch.get_diff()}


def _sync_both(live: loro.LoroDoc, fork: loro.LoroDoc, base_vv: loro.VersionVector) -> tuple[str, str]:
    human_update = export_updates(live, base_vv)
    ai_update = export_updates(fork, base_vv)
    apply_update(live, ai_update)
    apply_update(fork, human_update)
    return project(live), project(fork)


# ---------------------------------------------------------------------------
# Design §4.3.4 six concurrent CRDT merge scenarios
# ---------------------------------------------------------------------------


def test_concurrent_edits_in_different_paragraphs_merge_cleanly() -> None:
    live, fork, base_f, base_vv = _fork_pair(BASE_DOC)

    replace_markdown(
        live, "# Sage\n\nPara A about old maps.\n\nPara B about dusty scrolls.\n\nPara C about tallow wax."
    )
    replace_markdown(
        fork, "# Sage\n\nPara A about nautical maps.\n\nPara B about dusty scrolls.\n\nPara C about candle wax."
    )

    assert _diff_container_ids(live, base_f).isdisjoint(_diff_container_ids(fork, base_f))
    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = "# Sage\n\nPara A about nautical maps.\n\nPara B about dusty scrolls.\n\nPara C about tallow wax."
    assert live_md == fork_md == expected
    assert read_document(live) == read_document(fork)


def test_concurrent_pure_paragraph_insert_and_later_paragraph_edit_merge_cleanly() -> None:
    live, fork, base_f, base_vv = _fork_pair(BASE_DOC)
    base_ids = _child_ids(live)

    replace_markdown(
        live, "# Sage\n\nPara A about old maps.\n\nPara B about dusty scrolls.\n\nPara C about bright wax."
    )
    replace_markdown(
        fork,
        "# Sage\n\nPara A about old maps.\n\nNew para N.\n\nPara B about dusty scrolls.\n\nPara C about candle wax.",
    )

    assert _child_ids(fork)[3:] == base_ids[2:]
    assert _diff_container_ids(live, base_f).isdisjoint(_diff_container_ids(fork, base_f))
    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = (
        "# Sage\n\nPara A about old maps.\n\nNew para N.\n\nPara B about dusty scrolls.\n\nPara C about bright wax."
    )
    assert live_md == fork_md == expected


def test_concurrent_insert_plus_adjacent_edit_merges_without_garbling() -> None:
    """Regression for §4.3.4 scenario 3: single-diff insert before Para B + edit Para B.

    Under positional pairing, Para B's container was overwritten with New para N, causing
    Human's concurrent edit to Para B to land inside New para N (`New para N(human note) .`).
    With similarity alignment, Para B keeps its container identity and merges cleanly.
    """
    live, fork, base_f, base_vv = _fork_pair(BASE_DOC)
    para_b_block_id = _child_ids(live)[2]
    para_b_text_id = _child_text_ids(live, 2)[0]

    # Human edits Para B concurrently on the live document.
    replace_markdown(
        live,
        "# Sage\n\nPara A about old maps.\n\nPara B (human note) about dusty scrolls.\n\nPara C about candle wax.",
    )
    # AI inserts New para N before Para B AND edits Para B in a single structural diff.
    replace_markdown(
        fork,
        "# Sage\n\nPara A about old maps.\n\nNew para N.\n\nPara B about sealed scrolls.\n\nPara C about candle wax.",
    )

    # Para B must retain both its block LoroMap ID and its inner LoroText ID.
    fork_ids = _child_ids(fork)
    assert fork_ids[3] == para_b_block_id
    assert fork_ids[2] != para_b_block_id
    assert _child_text_ids(fork, 3)[0] == para_b_text_id

    # Both peers touched Para B's LoroText container (enabling container-level conflict detection).
    overlap = _diff_container_ids(live, base_f) & _diff_container_ids(fork, base_f)
    assert para_b_text_id in overlap

    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = (
        "# Sage\n\n"
        "Para A about old maps.\n\n"
        "New para N.\n\n"
        "Para B (human note) about sealed scrolls.\n\n"
        "Para C about candle wax."
    )
    assert "New para N(human note)" not in live_md
    assert live_md == fork_md == expected
    assert read_document(live) == read_document(fork)


def test_split_commits_and_single_commit_produce_same_clean_merge() -> None:
    live, fork, _base_f, base_vv = _fork_pair(BASE_DOC)

    replace_markdown(
        live,
        "# Sage\n\nPara A about old maps.\n\nPara B (human note) about dusty scrolls.\n\nPara C about candle wax.",
    )
    # Two sequential commits: insert N, then edit Para B.
    replace_markdown(
        fork,
        "# Sage\n\nPara A about old maps.\n\nNew para N.\n\nPara B about dusty scrolls.\n\nPara C about candle wax.",
    )
    replace_markdown(
        fork,
        "# Sage\n\nPara A about old maps.\n\nNew para N.\n\nPara B about sealed scrolls.\n\nPara C about candle wax.",
    )

    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = (
        "# Sage\n\n"
        "Para A about old maps.\n\n"
        "New para N.\n\n"
        "Para B (human note) about sealed scrolls.\n\n"
        "Para C about candle wax."
    )
    assert live_md == fork_md == expected


def test_concurrent_same_span_edits_interleave_and_report_container_overlap() -> None:
    """Design §4.3.4 scenarios 5 & 6: overlapping text edits interleave silently in CRDT
    while `doc.diff` reports the shared LoroText container ID for application-level detection.
    """
    live, fork, base_f, base_vv = _fork_pair(BASE_DOC)
    para_b_text_id = _child_text_ids(live, 2)[0]

    replace_markdown(
        live,
        "# Sage\n\nPara A about old maps.\n\nPara B about dusty ancient scrolls.\n\nPara C about candle wax.",
    )
    replace_markdown(
        fork,
        "# Sage\n\nPara A about old maps.\n\nPara B about dusty forbidden scrolls.\n\nPara C about candle wax.",
    )

    human_changed = _diff_container_ids(live, base_f)
    ai_changed = _diff_container_ids(fork, base_f)
    assert para_b_text_id in (human_changed & ai_changed)

    live_md, fork_md = _sync_both(live, fork, base_vv)
    assert live_md == fork_md
    assert read_document(live) == read_document(fork)
    para_b = live_md.split("\n\n")[2]
    assert "ancient" in para_b and "forbidden" in para_b
    assert para_b in (
        "Para B about dusty ancient forbidden scrolls.",
        "Para B about dusty forbidden ancient scrolls.",
    )


def test_insert_plus_non_adjacent_edit_leaves_untouched_middle_paragraph_disjoint() -> None:
    """When AI edits Para A, inserts N, and edits Para C in one diff, untouched Para B
    must remain completely unedited so Human's concurrent edit to Para B has zero container overlap.
    """
    live, fork, base_f, base_vv = _fork_pair(BASE_DOC)
    para_b_id = _child_ids(live)[2]

    replace_markdown(
        live,
        "# Sage\n\nPara A about old maps.\n\nPara B (human edit) about dusty scrolls.\n\nPara C about candle wax.",
    )
    replace_markdown(
        fork,
        "# Sage\n\nPara A about star maps.\n\nNew para N.\n\nPara B about dusty scrolls.\n\nPara C about beeswax.",
    )

    assert _child_ids(fork)[3] == para_b_id
    assert _diff_container_ids(live, base_f).isdisjoint(_diff_container_ids(fork, base_f))

    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = (
        "# Sage\n\n"
        "Para A about star maps.\n\n"
        "New para N.\n\n"
        "Para B (human edit) about dusty scrolls.\n\n"
        "Para C about beeswax."
    )
    assert live_md == fork_md == expected


def _ideographs(*codepoints: int) -> str:
    return "".join(chr(cp) for cp in codepoints)


def test_cjk_and_expanded_paragraph_insert_plus_edit_merge_cleanly() -> None:
    # Build spaceless CJK sentences via codepoints to keep test source ASCII-clean.
    heading = _ideographs(0x6C89, 0x949F, 0x793C, 0x62DC, 0x5802)
    para1 = _ideographs(
        0x8001,
        0x949F,
        0x697C,
        0x7684,
        0x94DC,
        0x949F,
        0x5728,
        0x96FE,
        0x591C,
        0x91CC,
        0x6C89,
        0x9ED8,
        0x4E86,
        0x4E09,
        0x5341,
        0x5E74,
    )
    para2_head = _ideographs(0x5B88, 0x5893, 0x4EBA)
    para2_tail = _ideographs(0x4ECE, 0x4E0D, 0x9760, 0x8FD1, 0x751F, 0x9508, 0x7684, 0x5317, 0x95E8)
    human_note = _ideographs(0xFF08, 0x4F5C, 0x8005, 0x6279, 0x6CE8, 0xFF09)
    inserted = _ideographs(
        0x57CE,
        0x5916,
        0x5B98,
        0x9053,
        0x4E0A,
        0x4F20,
        0x6765,
        0x4E00,
        0x9635,
        0x4F4E,
        0x6C89,
        0x7684,
        0x9A6C,
        0x8E44,
        0x58F0,
    )
    expansion = _ideographs(
        0xFF0C,
        0x56E0,
        0x4E3A,
        0x95E8,
        0x540E,
        0x901A,
        0x5411,
        0x65E9,
        0x5DF2,
        0x88AB,
        0x6D77,
        0x6C34,
        0x6DF9,
        0x6CA1,
        0x7684,
        0x65E7,
        0x5730,
        0x7A96,
        0xFF0C,
        0x6BCF,
        0x9022,
        0x6F6E,
        0x6C50,
        0x4FBF,
        0x4F1A,
        0x4F20,
        0x6765,
        0x4F4E,
        0x9E23,
    )

    zh_base = f"# {heading}\n\n{para1}\n\n{para2_head}{para2_tail}"
    live, fork, _base_f, base_vv = _fork_pair(zh_base)
    para2_id = _child_ids(live)[2]

    replace_markdown(live, f"# {heading}\n\n{para1}\n\n{para2_head}{human_note}{para2_tail}")
    replace_markdown(fork, f"# {heading}\n\n{para1}\n\n{inserted}\n\n{para2_head}{para2_tail}{expansion}")

    assert _child_ids(fork)[3] == para2_id
    live_md, fork_md = _sync_both(live, fork, base_vv)
    assert (
        live_md == fork_md == f"# {heading}\n\n{para1}\n\n{inserted}\n\n{para2_head}{human_note}{para2_tail}{expansion}"
    )

    # English 4x expansion + preceding insert must also keep container identity.
    en_base = "# Sage\n\nPara A about old maps.\n\nPara B about dusty scrolls."
    en_live, en_fork, _f2, vv2 = _fork_pair(en_base)
    en_b_id = _child_ids(en_live)[2]
    replace_markdown(en_live, "# Sage\n\nPara A about old maps.\n\nPara B (human note) about dusty scrolls.")
    replace_markdown(
        en_fork,
        "# Sage\n\nPara A about old maps.\n\nNew para N.\n\n"
        "Para B about sealed scrolls that were hidden in the sunken vaults of Greyport beneath the coastal bell tower for three centuries.",
    )
    assert _child_ids(en_fork)[3] == en_b_id
    m1, m2 = _sync_both(en_live, en_fork, vv2)
    assert m1 == m2
    assert "New para N.\n\nPara B (human note) about sealed scrolls that were hidden" in m1


def test_delete_plus_adjacent_edit_merges_cleanly() -> None:
    live, fork, _base_f, base_vv = _fork_pair(BASE_DOC)
    para_b_id = _child_ids(live)[2]

    replace_markdown(
        live,
        "# Sage\n\nPara A about old maps.\n\nPara B (human note) about dusty scrolls.\n\nPara C about candle wax.",
    )
    # AI deletes Para A and edits Para B in the same diff.
    replace_markdown(
        fork,
        "# Sage\n\nPara B about sealed scrolls.\n\nPara C about candle wax.",
    )

    assert _child_ids(fork)[1] == para_b_id
    live_md, fork_md = _sync_both(live, fork, base_vv)
    assert live_md == fork_md == "# Sage\n\nPara B (human note) about sealed scrolls.\n\nPara C about candle wax."


# ---------------------------------------------------------------------------
# LoroText.update (Myers diff) fine-grained intra-paragraph tests
# ---------------------------------------------------------------------------


def test_myers_text_diff_merges_disjoint_edits_inside_one_paragraph() -> None:
    """Multi-spot edit inside one paragraph must not overwrite untouched middle text."""
    base = "The quick brown fox jumps over the lazy dog."
    live, fork, _base_f, base_vv = _fork_pair(base)

    # Human edits the middle word while AI edits both ends in one diff.
    replace_markdown(live, "The quick brown wolf jumps over the lazy dog.")
    replace_markdown(fork, "The swift brown fox jumps over the sleepy dog.")

    live_md, fork_md = _sync_both(live, fork, base_vv)
    assert live_md == fork_md == "The swift brown wolf jumps over the sleepy dog."


def test_myers_text_diff_preserves_marks_unicode_and_large_line_diff() -> None:
    base = "Bell 🔔 **keeps** the *harbor* watch and `signals` at [dawn](https://example.com)."
    doc = open_body(initial_body_state(base))
    text_id = _child_text_ids(doc, 0)[0]

    updated = (
        "Ancient Bell 🔔 **keeps** the *misty harbor* watch and `signals` brightly at [dawn](https://example.com)."
    )
    replace_markdown(doc, updated)
    assert _child_text_ids(doc, 0)[0] == text_id
    assert project(doc) == updated

    # Exercise > 50_000 chars path (`update_by_line`).
    long_lines = [f"line {i:04d} " + ("x" * 45) for i in range(1100)]
    long_code = "```text\n" + "\n".join(long_lines) + "\n```"
    big_doc = open_body(initial_body_state(long_code))
    code_id = _child_ids(big_doc)[0]

    edited_lines = list(long_lines)
    edited_lines[500] = "line 0500 " + ("y" * 45)
    edited_code = "```text\n" + "\n".join(edited_lines) + "\n```"
    replace_markdown(big_doc, edited_code)
    assert _child_ids(big_doc)[0] == code_id
    assert project(big_doc) == edited_code


# ---------------------------------------------------------------------------
# Multi-node reorder, insert/delete, nested blocks, inline links, large docs
# ---------------------------------------------------------------------------


def test_reorder_and_reorder_with_edits_preserve_majority_container_identities() -> None:
    base = "Paragraph Alpha about coastal trade.\n\nParagraph Beta about ancient ruins.\n\nParagraph Gamma about mountain passes."
    live, fork, _base_f, base_vv = _fork_pair(base)
    alpha_id, beta_id, gamma_id = _child_ids(live)

    # Human edits Alpha and Beta; AI moves Gamma to the top and edits Alpha and Beta.
    replace_markdown(
        live,
        "Paragraph Alpha (note) about coastal trade.\n\n"
        "Paragraph Beta (note) about ancient ruins.\n\n"
        "Paragraph Gamma about mountain passes.",
    )
    replace_markdown(
        fork,
        "Paragraph Gamma about mountain passes.\n\n"
        "Paragraph Alpha about busy coastal trade.\n\n"
        "Paragraph Beta about sunken ancient ruins.",
    )

    fork_ids = _child_ids(fork)
    assert fork_ids[1] == alpha_id
    assert fork_ids[2] == beta_id
    assert fork_ids[0] != gamma_id

    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = (
        "Paragraph Gamma about mountain passes.\n\n"
        "Paragraph Alpha (note) about busy coastal trade.\n\n"
        "Paragraph Beta (note) about sunken ancient ruins."
    )
    assert live_md == fork_md == expected


def test_swap_two_paragraphs_keeps_longer_container_without_cross_overwriting() -> None:
    short_p = "Short title note."
    long_p = "A much longer narrative paragraph describing the harbor, lighthouse, and sunken bell tower."
    live, fork, _base_f, base_vv = _fork_pair(f"{short_p}\n\n{long_p}")
    short_id, long_id = _child_ids(live)

    # Human edits the long paragraph; AI swaps the two paragraphs.
    replace_markdown(live, f"{short_p}\n\n{long_p} Added by human.")
    replace_markdown(fork, f"{long_p}\n\n{short_p}")

    fork_ids = _child_ids(fork)
    assert fork_ids[0] == long_id
    assert fork_ids[1] != short_id

    live_md, fork_md = _sync_both(live, fork, base_vv)
    assert live_md == fork_md == f"{long_p} Added by human.\n\n{short_p}"


def test_interleaved_multi_node_inserts_deletes_and_edits_pair_accurately() -> None:
    base = "\n\n".join(
        [
            "P1: Harbor gates open at dawn.",
            "P2: Obsolete tariff schedule to be removed.",
            "P3: Lighthouse lantern burns whale oil.",
            "P4: Watchmen patrol the eastern quay.",
            "P5: Deprecated footnote.",
        ]
    )
    live, fork, _base_f, base_vv = _fork_pair(base)
    p1_id, _p2_id, p3_id, p4_id, _p5_id = _child_ids(live)

    replace_markdown(
        live,
        "\n\n".join(
            [
                "P1: Harbor gates open at dawn (verified).",
                "P2: Obsolete tariff schedule to be removed.",
                "P3: Lighthouse lantern burns whale oil brightly.",
                "P4: Watchmen patrol the eastern quay nightly.",
                "P5: Deprecated footnote.",
            ]
        ),
    )
    replace_markdown(
        fork,
        "\n\n".join(
            [
                "N0: Prologue for the port district.",
                "P1: Harbor iron gates open at dawn.",
                "P3: Lighthouse lantern burns whale oil.",
                "N1: Interlude on fog signals.",
                "P4: Harbor watchmen patrol the eastern quay.",
                "N2: Epilogue for visiting vessels.",
            ]
        ),
    )

    fork_ids = _child_ids(fork)
    assert fork_ids[1] == p1_id
    assert fork_ids[2] == p3_id
    assert fork_ids[4] == p4_id

    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = "\n\n".join(
        [
            "N0: Prologue for the port district.",
            "P1: Harbor iron gates open at dawn (verified).",
            "P3: Lighthouse lantern burns whale oil brightly.",
            "N1: Interlude on fog signals.",
            "P4: Harbor watchmen patrol the eastern quay nightly.",
            "N2: Epilogue for visiting vessels.",
        ]
    )
    assert live_md == fork_md == expected


def test_nested_list_and_table_row_insert_plus_adjacent_edit_merge_cleanly() -> None:
    base = (
        "- Sword forged in northern iron.\n"
        "- Shield painted with a silver bell.\n"
        "- Lantern filled with storm oil.\n\n"
        "| Item | Cost | Notes |\n"
        "| --- | --- | --- |\n"
        "| Longsword | 15 gp | Reliable steel blade |\n"
        "| Rope | 1 gp | Fifty feet of hemp |"
    )
    live, fork, _base_f, base_vv = _fork_pair(base)

    replace_markdown(
        live,
        "- Sword forged in northern iron.\n"
        "- Shield painted with a silver bell (dented).\n"
        "- Lantern filled with storm oil.\n\n"
        "| Item | Cost | Notes |\n"
        "| --- | --- | --- |\n"
        "| Longsword | 15 gp | Reliable steel blade (well-oiled) |\n"
        "| Rope | 1 gp | Fifty feet of hemp |",
    )
    replace_markdown(
        fork,
        "- Sword forged in northern iron.\n"
        "- Cloak woven from oiled wool.\n"
        "- Shield painted with a bright silver bell.\n"
        "- Lantern filled with storm oil.\n\n"
        "| Item | Cost | Notes |\n"
        "| --- | --- | --- |\n"
        "| Torch | 1 cp | Burns for one hour |\n"
        "| Longsword | 15 gp | Reliable forged steel blade |\n"
        "| Rope | 1 gp | Fifty feet of hemp |",
    )

    live_md, fork_md = _sync_both(live, fork, base_vv)
    expected = (
        "- Sword forged in northern iron.\n"
        "- Cloak woven from oiled wool.\n"
        "- Shield painted with a bright silver bell (dented).\n"
        "- Lantern filled with storm oil.\n\n"
        "| Item | Cost | Notes |\n"
        "| --- | --- | --- |\n"
        "| Torch | 1 cp | Burns for one hour |\n"
        "| Longsword | 15 gp | Reliable forged steel blade (well-oiled) |\n"
        "| Rope | 1 gp | Fifty feet of hemp |"
    )
    assert live_md == fork_md == expected


def test_inline_wiki_reference_alignment_and_entity_id_isolation() -> None:
    catalog = LinkCatalog(
        [
            DocumentLinkTarget(entity_id="ent_ch1", name="Map", folder=("Chapter 1",)),
            DocumentLinkTarget(entity_id="ent_ch2", name="Map", folder=("Chapter 2",)),
            DocumentLinkTarget(entity_id="ent_bell", name="Bell", folder=("Landmarks",)),
        ]
    )
    base_tree = bind_document_links(
        document_from_markdown("See [[Chapter 1/Map|Map]] and [[Chapter 2/Map|Map]] today."),
        catalog,
    )
    doc = open_body(initial_body_state(""))
    write_document(doc, base_tree)
    initial_inline_ids = _child_text_ids(doc, 0)
    ch1_ref_id, ch2_ref_id = initial_inline_ids[1], initial_inline_ids[3]

    # Insert [[Bell]] before Chapter 2/Map and rename Chapter 1/Map -> Chart while keeping entityIds distinct.
    next_tree = bind_document_links(
        document_from_markdown("See [[Chapter 1/Map|Map]], [[Bell]], and [[Chapter 2/Map|Map]] tomorrow."),
        catalog,
    )
    renamed_tree = rename_document_links(
        next_tree,
        "Map",
        "Chart",
        entity_id="ent_ch1",
        new_target="Chart",
        previous_path="Chapter 1/Map",
        unique_previous=False,
    )
    write_document(doc, renamed_tree)
    updated_inline_ids = _child_text_ids(doc, 0)
    # ent_ch1 renamed in-place, ent_ch2 preserved at shifted position, [[Bell]] inserted cleanly.
    assert updated_inline_ids[1] == ch1_ref_id
    assert updated_inline_ids[5] == ch2_ref_id
    assert read_document(doc) == renamed_tree

    # Replacing ent_ch1 with ent_ch2 (same label "Map", different entityId) must not reuse ent_ch1's container.
    doc2 = open_body(initial_body_state(""))
    write_document(doc2, bind_document_links(document_from_markdown("Open [[Chapter 1/Map|Map]]."), catalog))
    only_ch1_id = _child_text_ids(doc2, 0)[1]
    write_document(doc2, bind_document_links(document_from_markdown("Open [[Chapter 2/Map|Map]]."), catalog))
    assert _child_text_ids(doc2, 0)[1] != only_ch1_id


def test_large_document_lcs_and_banded_dp_preserve_identities_and_roundtrip() -> None:
    # 80 blocks -> 80 * 80 = 6400 > 4096 triggers exact LCS + gap alignment path.
    paras = [f"Section {i:02d}: Chronicle entry describing landmark {i} along the coast." for i in range(80)]
    live, fork, _base_f, base_vv = _fork_pair("\n\n".join(paras))
    base_ids = _child_ids(live)

    # Human edits paragraph 40.
    human_paras = list(paras)
    human_paras[40] = "Section 40: Chronicle entry (human revision) describing landmark 40 along the coast."
    replace_markdown(live, "\n\n".join(human_paras))

    # AI edits first, last, and paragraph 40 AND inserts a new paragraph before 40.
    ai_paras = list(paras)
    ai_paras[0] = "Section 00: Updated opening chronicle entry describing landmark 0 along the coast."
    ai_paras[40] = "Section 40: Chronicle entry describing sunken landmark 40 along the coast."
    ai_paras[79] = "Section 79: Updated closing chronicle entry describing landmark 79 along the coast."
    ai_paras.insert(40, "Inserted chronicle bridge paragraph.")
    replace_markdown(fork, "\n\n".join(ai_paras))

    fork_ids = _child_ids(fork)
    assert fork_ids[0] == base_ids[0]
    assert fork_ids[41] == base_ids[40]
    assert fork_ids[80] == base_ids[79]

    live_md, fork_md = _sync_both(live, fork, base_vv)
    assert live_md == fork_md
    merged_paras = live_md.split("\n\n")
    assert merged_paras[40] == "Inserted chronicle bridge paragraph."
    assert (
        merged_paras[41]
        == "Section 40: Chronicle entry (human revision) describing sunken landmark 40 along the coast."
    )

    # 75 completely-edited blocks with 0 exact matches triggers banded DP path.
    all_edited = [
        f"Section {i:02d}: Chronicle entry describing northern landmark {i} along the coast." for i in range(80)
    ]
    all_edited.insert(10, "Brand new inserted note.")
    doc = open_body(initial_body_state("\n\n".join(paras)))
    orig_ids = _child_ids(doc)
    replace_markdown(doc, "\n\n".join(all_edited))
    after_ids = _child_ids(doc)
    assert project(doc) == "\n\n".join(all_edited)
    assert after_ids[11] == orig_ids[10]
    assert after_ids[80] == orig_ids[79]


def test_text_diff_fallbacks_on_empty_and_timeout() -> None:
    class _TimeoutText:
        def __init__(self, initial: str, *, fail_line: bool) -> None:
            self.value = initial
            self.fail_line = fail_line
            self.calls: list[str] = []

        def update(self, text: str, use_refined_diff: bool = True, timeout_ms: float | None = None) -> None:
            self.calls.append("update")
            raise ValueError("Timeout")

        def update_by_line(self, text: str, use_refined_diff: bool = True, timeout_ms: float | None = None) -> None:
            self.calls.append("update_by_line")
            if self.fail_line:
                raise ValueError("Timeout")
            self.value = text

        def delete(self, pos: int, length: int) -> None:
            self.calls.append("delete")
            self.value = self.value[:pos] + self.value[pos + length :]

        def insert(self, pos: int, text: str) -> None:
            self.calls.append("insert")
            self.value = self.value[:pos] + text + self.value[pos:]

    # Myers timeout falls back cleanly to update_by_line.
    line_fallback = _TimeoutText("alpha\nbeta", fail_line=False)
    _apply_text_diff(line_fallback, line_fallback.value, "alpha\ngamma")  # type: ignore[arg-type]
    assert line_fallback.value == "alpha\ngamma"
    assert line_fallback.calls == ["update", "update_by_line"]

    # Both Myers and line-diff timeouts fall back cleanly to common-affix diff.
    affix_fallback = _TimeoutText("prefix old suffix", fail_line=True)
    _apply_text_diff(affix_fallback, affix_fallback.value, "prefix new suffix")  # type: ignore[arg-type]
    assert affix_fallback.value == "prefix new suffix"
    assert affix_fallback.calls == ["update", "update_by_line", "delete", "insert"]

    # Empty <-> non-empty direct insert/delete on real LoroText.
    doc = loro.LoroDoc()
    text = doc.get_text("t")
    _apply_text_diff(text, "", "hello")
    assert text.to_string() == "hello"
    _apply_text_diff(text, "hello", "")
    assert text.to_string() == ""


def test_initial_body_state_determinism_and_markdown_normalization_contract() -> None:
    sample = "# Title\n\n| Col A | Col B |\n| --- | --- |\n| 1 | 2 |\n\n- Alpha\n- Beta\n\n![img](a.png)"
    assert initial_body_state(sample) == initial_body_state(sample)
    doc = open_body(initial_body_state(sample))
    assert project(doc) == document_markdown(document_from_markdown(sample))
    before_frontiers = doc.oplog_frontiers.encode()
    replace_markdown(doc, project(doc))
    # Re-writing canonical markdown produces no new operations.
    assert doc.oplog_frontiers.encode() == before_frontiers
    assert project(doc) == document_markdown(document_from_markdown(sample))
