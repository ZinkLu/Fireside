"""Loro fork isolation, incremental delta export, and design §4.3.4 CRDT merge regression scenarios."""

from __future__ import annotations

import pytest
from fireside_docs.domain.collaboration import (
    apply_update,
    export_snapshot,
    open_body,
    project,
    write_document,
)
from fireside_docs.domain.document import document_from_markdown
from fireside_docs.domain.fork import (
    DocumentFork,
    analyze_body_merge,
    changed_containers_since,
    import_update_and_project,
    resolve_body_merge_ours,
    three_way_merge_markdown_ours,
)
from fireside_kernel.errors import ValidationError

BASE_DOC = "# Sage\n\nPara A about old maps.\n\nPara B about sealed scrolls.\n\nPara C about quiet towers."


def _seed_snapshot(markdown: str = BASE_DOC) -> bytes:
    doc = open_body()
    doc.peer_id = 1
    write_document(doc, document_from_markdown(markdown))
    return export_snapshot(doc)


def test_fork_projection_matches_base_commits_incrementally_and_resets_cleanly():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    assert fork.project() == BASE_DOC
    assert fork.commit_count == 0

    first = BASE_DOC.replace("old maps", "ancient maps")
    fork.commit_tree(document_from_markdown(first), origin="authoring:r1", message="edit 1")
    assert fork.commit_count == 1
    assert fork.project() == first

    second = first.replace("quiet towers", "tall watchtowers")
    fork.commit_tree(document_from_markdown(second), origin="authoring:r1", message="edit 2")
    assert fork.commit_count == 2

    delta = fork.export_delta()
    assert import_update_and_project(snap, (), delta) == second

    # Reset discards all staged commits and returns to the base projection.
    fork.reset()
    assert fork.commit_count == 0
    assert fork.project() == BASE_DOC
    assert import_update_and_project(snap, (), fork.export_delta()) == BASE_DOC


def test_from_base_and_replace_recomputes_delta_for_author_proposal_edits():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    ai_md = BASE_DOC.replace("old maps", "starred maps")
    fork.commit_tree(document_from_markdown(ai_md), origin="authoring:r1", message="ai")

    author_md = BASE_DOC.replace("old maps", "harbor charts")
    recomputed = DocumentFork.from_base_and_replace(snap, (), fork.base_frontiers, document_from_markdown(author_md))
    assert import_update_and_project(snap, (), recomputed) == author_md


# ---------------------------------------------------------------------------
# Design §4.3.4 / §9.1: Six CRDT merge scenarios
# ---------------------------------------------------------------------------


def test_merge_scenario_1_ai_edits_para_a_human_edits_para_c():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    fork.commit_tree(
        document_from_markdown(BASE_DOC.replace("old maps", "starred maps")),
        origin="authoring:s1",
    )
    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(BASE_DOC.replace("quiet towers", "stone towers")))

    apply_update(live, fork.export_delta())
    merged = project(live)
    assert "starred maps" in merged and "stone towers" in merged


def test_merge_scenario_2_ai_inserts_paragraph_between_a_and_b_human_edits_c():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    with_n = BASE_DOC.replace(
        "Para A about old maps.\n\nPara B",
        "Para A about old maps.\n\nNew para N.\n\nPara B",
    )
    fork.commit_tree(document_from_markdown(with_n), origin="authoring:s2")

    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(BASE_DOC.replace("quiet towers", "windy towers")))

    apply_update(live, fork.export_delta())
    merged = project(live)
    assert "New para N." in merged and "Para B about sealed scrolls." in merged and "windy towers" in merged


def test_merge_scenario_3_single_commit_insert_and_edit_adjacent_para_merges_with_human_edit():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    combined = BASE_DOC.replace(
        "Para A about old maps.\n\nPara B about sealed scrolls.",
        "Para A about old maps.\n\nNew para N.\n\nPara B about dusty scrolls.",
    )
    fork.commit_tree(document_from_markdown(combined), origin="authoring:s3")

    live = open_body(snap)
    live.peer_id = 42
    write_document(
        live,
        document_from_markdown(
            BASE_DOC.replace("Para B about sealed scrolls.", "Para B (human note) about sealed scrolls.")
        ),
    )

    apply_update(live, fork.export_delta())
    merged = project(live)
    assert "New para N." in merged
    assert "(human note)" not in merged.split("\n\n")[2]
    assert "Para B (human note)" in merged


def test_merge_scenario_4_separate_small_commits_insert_then_edit_merge_cleanly():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)

    # Commit 1: insert New para N.
    step1 = BASE_DOC.replace(
        "Para A about old maps.\n\nPara B",
        "Para A about old maps.\n\nNew para N.\n\nPara B",
    )
    fork.commit_tree(document_from_markdown(step1), origin="authoring:s4", message="insert N")

    # Commit 2: edit Para B.
    step2 = step1.replace("sealed scrolls.", "sealed scrolls and runes.")
    fork.commit_tree(document_from_markdown(step2), origin="authoring:s4", message="edit B")
    assert fork.commit_count == 2

    live = open_body(snap)
    live.peer_id = 42
    write_document(
        live,
        document_from_markdown(
            BASE_DOC.replace("Para B about sealed scrolls.", "Para B (human note) about sealed scrolls.")
        ),
    )

    apply_update(live, fork.export_delta())
    merged = project(live)
    assert "New para N." in merged
    assert "Para B (human note) about sealed scrolls and runes." in merged


def test_merge_scenario_5_same_text_edit_detected_by_container_diff_intersection():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    base_frontiers = fork.base_frontiers
    fork.commit_tree(
        document_from_markdown(BASE_DOC.replace("sealed scrolls", "forbidden scrolls")),
        origin="authoring:s5",
    )
    ai_delta = fork.export_delta()

    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(BASE_DOC.replace("sealed scrolls", "dusty scrolls")))
    human_snap = export_snapshot(live)

    ai_containers = changed_containers_since(snap, (ai_delta,), base_frontiers)
    human_containers = changed_containers_since(human_snap, (), base_frontiers)
    # Same paragraph container was touched by both sides -> non-empty overlap enables application-level conflict detection.
    assert ai_containers & human_containers


def test_merge_scenario_6_disjoint_paragraph_edits_have_no_text_container_overlap():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    base_frontiers = fork.base_frontiers
    fork.commit_tree(
        document_from_markdown(BASE_DOC.replace("old maps", "starred maps")),
        origin="authoring:s6",
    )
    ai_delta = fork.export_delta()

    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(BASE_DOC.replace("quiet towers", "tall towers")))
    human_snap = export_snapshot(live)

    ai_containers = changed_containers_since(snap, (ai_delta,), base_frontiers)
    human_containers = changed_containers_since(human_snap, (), base_frontiers)
    assert ai_containers and human_containers
    assert not (ai_containers & human_containers)


# ---------------------------------------------------------------------------
# B2 analyze_body_merge & empty stored body fallback (PR #14 review item 2)
# ---------------------------------------------------------------------------


def test_analyze_body_merge_disjoint_paragraphs_and_insertions_merge_cleanly():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    base_f = fork.base_frontiers
    fork.commit_tree(
        document_from_markdown(BASE_DOC.replace("old maps", "star charts")),
        origin="authoring:m1",
    )
    ai_delta = fork.export_delta()

    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(BASE_DOC.replace("quiet towers", "stone towers")))
    result = analyze_body_merge(export_snapshot(live), (), base_f, ai_delta)
    assert result.status == "clean"
    assert result.merged_markdown is not None
    assert "star charts" in result.merged_markdown and "stone towers" in result.merged_markdown

    # Disjoint block insertions (AI inserts between A and B, human appends at end).
    fork2 = DocumentFork.from_stored(snap)
    fork2.commit_tree(
        document_from_markdown(BASE_DOC.replace("Para B", "New para N.\n\nPara B")),
        origin="authoring:m2",
    )
    live2 = open_body(snap)
    live2.peer_id = 42
    write_document(live2, document_from_markdown(BASE_DOC + "\n\nHuman appendix."))
    result2 = analyze_body_merge(export_snapshot(live2), (), fork2.base_frontiers, fork2.export_delta())
    assert result2.status == "clean"
    assert result2.merged_markdown is not None
    assert "New para N." in result2.merged_markdown and "Human appendix." in result2.merged_markdown


def test_analyze_body_merge_same_text_and_same_map_containers_conflict_without_interleaving():
    snap = _seed_snapshot()

    # Same LoroText container edited on both sides.
    fork_text = DocumentFork.from_stored(snap)
    fork_text.commit_tree(
        document_from_markdown(BASE_DOC.replace("sealed scrolls", "forbidden scrolls")),
        origin="authoring:c1",
    )
    live_text = open_body(snap)
    live_text.peer_id = 42
    write_document(live_text, document_from_markdown(BASE_DOC.replace("sealed scrolls", "dusty scrolls")))
    res_text = analyze_body_merge(export_snapshot(live_text), (), fork_text.base_frontiers, fork_text.export_delta())
    assert res_text.status == "conflict"
    assert res_text.reason == "overlapping_container"
    assert res_text.merged_markdown is None
    assert res_text.conflicting_containers
    assert "sealed scrolls" in res_text.base_markdown
    assert "forbidden scrolls" in res_text.ours_markdown
    assert "dusty scrolls" in res_text.theirs_markdown

    # Same LoroMap container modified on both sides (heading level attribute).
    fork_map = DocumentFork.from_stored(snap)
    fork_map.commit_tree(document_from_markdown(BASE_DOC.replace("# Sage", "## Sage")), origin="authoring:c2")
    live_map = open_body(snap)
    live_map.peer_id = 42
    write_document(live_map, document_from_markdown(BASE_DOC.replace("# Sage", "### Sage")))
    res_map = analyze_body_merge(export_snapshot(live_map), (), fork_map.base_frontiers, fork_map.export_delta())
    assert res_map.status == "conflict"
    assert res_map.reason == "overlapping_container"
    assert res_map.ours_markdown.startswith("## Sage")
    assert res_map.theirs_markdown.startswith("### Sage")


def test_analyze_body_merge_delete_vs_edit_and_edit_vs_delete_detect_conflict():
    snap = _seed_snapshot()

    # AI deletes Para B while human edits Para B.
    fork_del = DocumentFork.from_stored(snap)
    fork_del.commit_tree(
        document_from_markdown(BASE_DOC.replace("\n\nPara B about sealed scrolls.", "")),
        origin="authoring:d1",
    )
    live_edit = open_body(snap)
    live_edit.peer_id = 42
    write_document(live_edit, document_from_markdown(BASE_DOC.replace("sealed scrolls", "dusty scrolls")))
    res1 = analyze_body_merge(export_snapshot(live_edit), (), fork_del.base_frontiers, fork_del.export_delta())
    assert res1.status == "conflict"
    assert res1.reason == "deleted_container"

    # Human deletes Para B while AI edits Para B.
    fork_edit = DocumentFork.from_stored(snap)
    fork_edit.commit_tree(
        document_from_markdown(BASE_DOC.replace("sealed scrolls", "forbidden scrolls")),
        origin="authoring:d2",
    )
    live_del = open_body(snap)
    live_del.peer_id = 42
    write_document(live_del, document_from_markdown(BASE_DOC.replace("\n\nPara B about sealed scrolls.", "")))
    res2 = analyze_body_merge(export_snapshot(live_del), (), fork_edit.base_frontiers, fork_edit.export_delta())
    assert res2.status == "conflict"
    assert res2.reason == "deleted_container"


def test_from_base_and_replace_supports_empty_stored_body_fallback_and_actionable_missing_frontiers():
    fork = DocumentFork.from_stored(b"", (), markdown_fallback=BASE_DOC)
    revised_md = BASE_DOC.replace("old maps", "new charts")
    recomputed = DocumentFork.from_base_and_replace(
        b"",
        (),
        fork.base_frontiers,
        document_from_markdown(revised_md),
        markdown_fallback=BASE_DOC,
    )
    # Applying the recomputed delta onto a peer-1 baseline snapshot produces the exact revised Markdown.
    assert import_update_and_project(_seed_snapshot(BASE_DOC), (), recomputed) == revised_md

    # Frontiers from an unrelated document history produce an actionable error rather than a raw oplog error.
    foreign = open_body()
    foreign.peer_id = 999
    write_document(foreign, document_from_markdown("Unrelated history."))
    foreign_frontiers = foreign.oplog_frontiers.encode()
    with pytest.raises(ValidationError, match="baseline.*regenerate"):
        DocumentFork.from_base_and_replace(
            _seed_snapshot(BASE_DOC),
            (),
            foreign_frontiers,
            document_from_markdown(revised_md),
        )


def test_resolve_body_merge_ours_preserves_non_conflicting_human_edits_and_takes_ours_on_conflicts():
    snap = _seed_snapshot()

    # 1. Same-LoroText conflict on Para B + non-conflicting human edit on Para A & appended Para D.
    fork1 = DocumentFork.from_stored(snap)
    fork1.commit_tree(
        document_from_markdown(BASE_DOC.replace("sealed scrolls", "forbidden scrolls")),
        origin="authoring:ours1",
    )
    live1 = open_body(snap)
    live1.peer_id = 42
    write_document(
        live1,
        document_from_markdown(
            BASE_DOC.replace("old maps", "harbor charts").replace("sealed scrolls", "dusty scrolls")
            + "\n\nPara D added by human."
        ),
    )
    resolved1 = resolve_body_merge_ours(export_snapshot(live1), (), fork1.base_frontiers, fork1.export_delta())
    assert resolved1 is not None
    _, md1 = resolved1
    assert "Para A about harbor charts." in md1
    assert "Para B about forbidden scrolls." in md1
    assert "dusty scrolls" not in md1
    assert "Para C about quiet towers." in md1
    assert "Para D added by human." in md1

    # 2. Short-paragraph replace-vs-replace on Para B + human edit on Para A.
    short_base = "# Title\n\nPara A stays shared.\n\nOld B."
    short_snap = _seed_snapshot(short_base)
    fork2 = DocumentFork.from_stored(short_snap)
    fork2.commit_tree(
        document_from_markdown("# Title\n\nPara A stays shared.\n\nCompletely rewritten AI B."),
        origin="authoring:ours2",
    )
    live2 = open_body(short_snap)
    live2.peer_id = 42
    write_document(
        live2,
        document_from_markdown("# Title\n\nPara A edited by human.\n\nCompletely rewritten human B."),
    )
    res2_check = analyze_body_merge(export_snapshot(live2), (), fork2.base_frontiers, fork2.export_delta())
    assert res2_check.status == "conflict"
    resolved2 = resolve_body_merge_ours(export_snapshot(live2), (), fork2.base_frontiers, fork2.export_delta())
    assert resolved2 is not None
    _, md2 = resolved2
    assert "Para A edited by human." in md2
    assert "Completely rewritten AI B." in md2
    assert "Completely rewritten human B." not in md2

    # 3. Edit-vs-delete: human deletes Para B and edits Para A while AI edits Para B -> Para A kept, Para B restored.
    fork3 = DocumentFork.from_stored(snap)
    fork3.commit_tree(
        document_from_markdown(BASE_DOC.replace("sealed scrolls", "arcane scrolls")),
        origin="authoring:ours3",
    )
    live3 = open_body(snap)
    live3.peer_id = 42
    write_document(
        live3,
        document_from_markdown(
            BASE_DOC.replace("old maps", "starred maps").replace("\n\nPara B about sealed scrolls.", "")
        ),
    )
    resolved3 = resolve_body_merge_ours(export_snapshot(live3), (), fork3.base_frontiers, fork3.export_delta())
    assert resolved3 is not None
    _, md3 = resolved3
    assert "Para A about starred maps." in md3
    assert "Para B about arcane scrolls." in md3

    # 4. Delete-vs-edit: AI deletes Para B while human edits Para A and Para B -> Para A kept, Para B deleted.
    fork4 = DocumentFork.from_stored(snap)
    fork4.commit_tree(
        document_from_markdown(BASE_DOC.replace("\n\nPara B about sealed scrolls.", "")),
        origin="authoring:ours4",
    )
    live4 = open_body(snap)
    live4.peer_id = 42
    write_document(
        live4,
        document_from_markdown(BASE_DOC.replace("old maps", "coastal maps").replace("sealed scrolls", "dusty scrolls")),
    )
    resolved4 = resolve_body_merge_ours(export_snapshot(live4), (), fork4.base_frontiers, fork4.export_delta())
    assert resolved4 is not None
    _, md4 = resolved4
    assert "Para A about coastal maps." in md4
    assert "Para B" not in md4 and "dusty scrolls" not in md4

    # 5. Heading LoroMap level conflict + concurrent human appended paragraph -> AI heading level + human paragraph.
    fork5 = DocumentFork.from_stored(snap)
    fork5.commit_tree(document_from_markdown(BASE_DOC.replace("# Sage", "## Sage")), origin="authoring:ours5")
    live5 = open_body(snap)
    live5.peer_id = 42
    write_document(
        live5,
        document_from_markdown(BASE_DOC.replace("# Sage", "### Sage") + "\n\nHuman epilogue."),
    )
    resolved5 = resolve_body_merge_ours(export_snapshot(live5), (), fork5.base_frontiers, fork5.export_delta())
    assert resolved5 is not None
    _, md5 = resolved5
    assert md5.startswith("## Sage")
    assert "Human epilogue." in md5


def test_three_way_merge_markdown_ours_preserves_non_conflicting_paragraphs():
    base = "Para A base.\n\nPara B base.\n\nPara C base."
    ours = "Para A base.\n\nPara B proposal.\n\nPara C base."
    theirs = "Para A human.\n\nPara B human.\n\nPara C base.\n\nPara D human."
    merged = three_way_merge_markdown_ours(base, ours, theirs)
    assert merged == "Para A human.\n\nPara B proposal.\n\nPara C base.\n\nPara D human."


def test_three_way_merge_markdown_ours_keeps_fenced_code_blocks_atomic_across_blank_lines():
    # Backtick fenced code block with internal blank lines: concurrent edit to code + unrelated paragraph.
    base = "Intro base.\n\n```python\ndef roll():\n    total = 1\n\n    return total\n```\n\nOutro base."
    ours = "Intro base.\n\n```python\ndef roll():\n    total = 2\n\n    return total + 1\n```\n\nOutro base."
    theirs = "Intro human.\n\n```python\ndef roll():\n    total = 1\n\n    return total\n```\n\nOutro human."
    merged = three_way_merge_markdown_ours(base, ours, theirs)
    assert merged == (
        "Intro human.\n\n```python\ndef roll():\n    total = 2\n\n    return total + 1\n```\n\nOutro human."
    )

    # Both sides edit different halves of the SAME fenced code block across its blank line:
    # the entire fenced block resolves atomically to ours (never interleaving half-human / half-proposal code).
    theirs_conflict = "Intro human.\n\n```python\ndef roll():\n    total = 99\n\n    return total\n```\n\nOutro base."
    merged_conflict = three_way_merge_markdown_ours(base, ours, theirs_conflict)
    assert merged_conflict == (
        "Intro human.\n\n```python\ndef roll():\n    total = 2\n\n    return total + 1\n```\n\nOutro base."
    )

    # Tilde fence and 4-backtick fence containing triple backticks with internal blank lines.
    tilde_base = "Lead.\n\n~~~txt\nline 1\n\nline 2\n~~~\n\n````md\n```py\nx = 1\n\ny = 2\n```\n````\n\nTail."
    tilde_ours = tilde_base.replace("line 2", "line 2 ai").replace("y = 2", "y = 20")
    tilde_theirs = tilde_base.replace("Lead.", "Lead human.").replace("line 1", "line 1 human")
    tilde_merged = three_way_merge_markdown_ours(tilde_base, tilde_ours, tilde_theirs)
    assert "Lead human." in tilde_merged
    assert "~~~txt\nline 1\n\nline 2 ai\n~~~" in tilde_merged
    assert "````md\n```py\nx = 1\n\ny = 20\n```\n````" in tilde_merged
    assert "line 1 human" not in tilde_merged


def test_three_way_merge_markdown_ours_preserves_list_continuations_and_merges_loose_siblings():
    # Multi-paragraph list item with nested fenced code block stays atomic; sibling loose item merges independently.
    base = "- Step 1\n\n  Detail for step 1.\n\n  ```py\n  a = 1\n\n  b = 2\n  ```\n\n- Step 2\n\n- Step 3"
    ours = base.replace("b = 2", "b = 20")
    theirs = base.replace("- Step 2", "- Step 2 human").replace("Detail for step 1.", "Detail human.")
    merged = three_way_merge_markdown_ours(base, ours, theirs)
    # Step 1 conflicted as one atomic item -> takes ours cleanly; sibling Step 2 preserves human edit!
    assert "Detail for step 1." in merged
    assert "Detail human." not in merged
    assert "  ```py\n  a = 1\n\n  b = 20\n  ```" in merged
    assert "- Step 2 human" in merged
    assert "- Step 3" in merged

    # Nested list inside an outer item followed by an outer continuation paragraph stays atomic.
    nested_base = "- Outer\n  - Inner\n\n  Outer continuation.\n\nAfter."
    nested_ours = nested_base.replace("Outer continuation.", "Outer ai.")
    nested_theirs = nested_base.replace("- Outer", "- Outer human").replace("After.", "After human.")
    nested_merged = three_way_merge_markdown_ours(nested_base, nested_ours, nested_theirs)
    assert nested_merged == "- Outer\n  - Inner\n\n  Outer ai.\n\nAfter human."


def test_analyze_body_merge_pure_same_slot_block_insertions_preserve_both_blocks_cleanly():
    snap = _seed_snapshot()
    fork = DocumentFork.from_stored(snap)
    fork.commit_tree(
        document_from_markdown(BASE_DOC + "\n\nAI appended paragraph."),
        origin="authoring:slot",
    )
    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(BASE_DOC + "\n\nHuman appended paragraph."))

    res = analyze_body_merge(export_snapshot(live), (), fork.base_frontiers, fork.export_delta())
    assert res.status == "clean"
    assert res.merged_markdown is not None
    assert "AI appended paragraph." in res.merged_markdown
    assert "Human appended paragraph." in res.merged_markdown
    assert res.live_frontiers
