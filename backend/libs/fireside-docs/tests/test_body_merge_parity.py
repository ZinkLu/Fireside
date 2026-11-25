"""Parity and boundary tests comparing container-level CRDT body resolution vs Markdown text fallback.

Locks down the exact baseline semantics of both `resolve_body_merge_ours` (Loro container-level)
and `three_way_merge_markdown_ours` (block-level Markdown fallback) across conflict scenarios so
refactoring preserves 100% identical merge behavior on both paths.
"""

from __future__ import annotations

import pytest
from fireside_docs.domain.collaboration import export_snapshot, open_body, write_document
from fireside_docs.domain.document import document_from_markdown
from fireside_docs.domain.fork import (
    DocumentFork,
    analyze_body_merge,
    resolve_body_merge_ours,
    three_way_merge_markdown_ours,
)


def _seed(markdown: str) -> bytes:
    doc = open_body()
    doc.peer_id = 1
    write_document(doc, document_from_markdown(markdown))
    return export_snapshot(doc)


def _run_both(base: str, ours: str, theirs: str) -> tuple[str, str]:
    snap = _seed(base)
    fork = DocumentFork.from_stored(snap)
    fork.commit_tree(document_from_markdown(ours), origin="authoring:parity")
    live = open_body(snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(theirs))
    live_snap = export_snapshot(live)

    analysis = analyze_body_merge(live_snap, (), fork.base_frontiers, fork.export_delta())
    assert analysis.status == "conflict"
    crdt_resolved = resolve_body_merge_ours(live_snap, (), fork.base_frontiers, fork.export_delta())
    assert crdt_resolved is not None
    _, crdt_md = crdt_resolved
    text_md = three_way_merge_markdown_ours(base, ours, theirs)
    return crdt_md, text_md


@pytest.mark.parametrize(
    ("name", "base", "ours", "theirs", "expected"),
    [
        (
            "disjoint_edit_plus_same_paragraph_conflict",
            "# Sage\n\nPara A base.\n\nPara B base.\n\nPara C base.",
            "# Sage\n\nPara A base.\n\nPara B proposal.\n\nPara C base.",
            "# Sage\n\nPara A human.\n\nPara B human.\n\nPara C base.",
            "# Sage\n\nPara A human.\n\nPara B proposal.\n\nPara C base.",
        ),
        (
            "human_appends_after_unchanged_anchor_while_earlier_paragraph_conflicts",
            "Para A base.\n\nPara B base.\n\nPara C base.",
            "Para A base.\n\nPara B proposal.\n\nPara C base.",
            "Para A base.\n\nPara B human.\n\nPara C base.\n\nPara D human.",
            "Para A base.\n\nPara B proposal.\n\nPara C base.\n\nPara D human.",
        ),
        (
            "human_deletes_separated_paragraph_while_later_paragraph_conflicts",
            "Para A base.\n\nPara B base.\n\nPara C base.",
            "Para A base.\n\nPara B base.\n\nPara C proposal.",
            "Para B base.\n\nPara C human.",
            "Para B base.\n\nPara C proposal.",
        ),
        (
            "human_inserts_paragraph_between_blocks_while_another_conflicts",
            "Para A base.\n\nPara B base.\n\nPara C base.",
            "Para A base.\n\nPara B base.\n\nPara C proposal.",
            "Para A base.\n\nInserted human.\n\nPara B base.\n\nPara C human.",
            "Para A base.\n\nInserted human.\n\nPara B base.\n\nPara C proposal.",
        ),
        (
            "delete_vs_edit_ai_deletes_conflicting_block_keeps_human_non_conflicting",
            "Para A base.\n\nPara B base.\n\nPara C base.",
            "Para A base.\n\nPara C base.",
            "Para A human.\n\nPara B human.\n\nPara C base.",
            "Para A human.\n\nPara C base.",
        ),
        (
            "edit_vs_delete_separated_by_anchor_restores_ours_and_keeps_human",
            "Para A base.\n\nPara B base.\n\nPara C base.\n\nPara D base.",
            "Para A base.\n\nPara B base.\n\nPara C proposal.\n\nPara D base.",
            "Para A human.\n\nPara B base.\n\nPara D base.",
            "Para A human.\n\nPara B base.\n\nPara C proposal.\n\nPara D base.",
        ),
        (
            "heading_level_conflict_preserves_human_body_edit",
            "# Sage\n\nPara A base.\n\nPara B base.",
            "## Sage\n\nPara A base.\n\nPara B base.",
            "### Sage\n\nPara A base.\n\nPara B human.",
            "## Sage\n\nPara A base.\n\nPara B human.",
        ),
        (
            "fenced_code_block_with_internal_blank_lines_conflicts_atomically",
            "Intro base.\n\n```python\ndef roll():\n    x = 1\n\n    return x\n```\n\nOutro base.",
            "Intro base.\n\n```python\ndef roll():\n    x = 2\n\n    return x + 1\n```\n\nOutro base.",
            "Intro human.\n\n```python\ndef roll():\n    x = 9\n\n    return x\n```\n\nOutro human.",
            "Intro human.\n\n```python\ndef roll():\n    x = 2\n\n    return x + 1\n```\n\nOutro human.",
        ),
        (
            "short_block_full_replacement_preserves_other_human_edits",
            "# Title\n\nPara A shared.\n\nOld B.",
            "# Title\n\nPara A shared.\n\nRewritten AI B.",
            "# Title\n\nPara A human.\n\nRewritten human B.",
            "# Title\n\nPara A human.\n\nRewritten AI B.",
        ),
    ],
    ids=lambda val: val if isinstance(val, str) and "_" in val and "\n" not in val else None,
)
def test_container_and_markdown_fallback_agree_on_conflict_resolution(
    name: str, base: str, ours: str, theirs: str, expected: str
):
    crdt_md, text_md = _run_both(base, ours, theirs)
    assert crdt_md == expected, f"[{name}] CRDT mismatch"
    assert text_md == expected, f"[{name}] Markdown fallback mismatch"
    assert crdt_md == text_md, f"[{name}] CRDT vs Markdown fallback diverged"


@pytest.mark.parametrize(
    ("name", "base", "ours", "theirs", "expected_crdt", "expected_text"),
    [
        (
            # Loro tracks Para B by stable container ID so an adjacent human append survives;
            # SequenceMatcher coalesces editing Para B + appending Para C into one replace hunk.
            "adjacent_conflict_plus_append",
            "Para A base.\n\nPara B base.",
            "Para A base.\n\nPara B proposal.",
            "Para A base.\n\nPara B human.\n\nPara C human.",
            "Para A base.\n\nPara B proposal.\n\nPara C human.",
            "Para A base.\n\nPara B proposal.",
        ),
        (
            # Loro tracks Para A deletion independently of Para B text conflict;
            # SequenceMatcher coalesces deleting Para A + editing Para B into hunk (0, 2).
            "adjacent_delete_plus_conflict",
            "Para A base.\n\nPara B base.\n\nPara C base.",
            "Para A base.\n\nPara B proposal.\n\nPara C base.",
            "Para B human.\n\nPara C base.",
            "Para B proposal.\n\nPara C base.",
            "Para A base.\n\nPara B proposal.\n\nPara C base.",
        ),
        (
            # Loro tracks Para A edit independently of Para B delete-vs-edit;
            # SequenceMatcher coalesces editing Para A + deleting Para B into hunk (0, 2).
            "adjacent_edit_plus_edit_vs_delete",
            "Para A base.\n\nPara B base.\n\nPara C base.",
            "Para A base.\n\nPara B proposal.\n\nPara C base.",
            "Para A human.\n\nPara C base.",
            "Para A human.\n\nPara B proposal.\n\nPara C base.",
            "Para A base.\n\nPara B proposal.\n\nPara C base.",
        ),
    ],
    ids=lambda val: val if isinstance(val, str) and "_" in val and "\n" not in val else None,
)
def test_container_preserves_adjacent_edits_where_text_hunk_coalesces(
    name: str,
    base: str,
    ours: str,
    theirs: str,
    expected_crdt: str,
    expected_text: str,
):
    crdt_md, text_md = _run_both(base, ours, theirs)
    assert crdt_md == expected_crdt, f"[{name}] CRDT mismatch"
    assert text_md == expected_text, f"[{name}] Markdown fallback mismatch"


def test_container_vs_markdown_fallback_list_item_granularity():
    """Verify both container-level and Markdown fallback preserve non-conflicting sibling items."""
    base = "- Step 1\n\n  Detail 1.\n\n- Step 2\n\n- Step 3"
    ours = "- Step 1\n\n  Detail 1 AI.\n\n- Step 2\n\n- Step 3"
    theirs = "- Step 1\n\n  Detail 1 human.\n\n- Step 2 human\n\n- Step 3"

    crdt_md, text_md = _run_both(base, ours, theirs)
    for label, merged in (("crdt", crdt_md), ("markdown_fallback", text_md)):
        assert "Detail 1 AI." in merged, label
        assert "Detail 1 human." not in merged, label
        assert "Step 2 human" in merged, label
        assert "Step 3" in merged, label


def test_missing_baseline_frontiers_returns_none_from_crdt_and_falls_back_to_markdown():
    base = "Para A base.\n\nPara B base."
    ours = "Para A base.\n\nPara B proposal."
    theirs = "Para A human.\n\nPara B human."

    foreign = open_body()
    foreign.peer_id = 999
    write_document(foreign, document_from_markdown("Unrelated."))
    foreign_frontiers = foreign.oplog_frontiers.encode()

    live_snap = _seed(theirs)
    analysis = analyze_body_merge(live_snap, (), foreign_frontiers, b"", markdown_fallback=base)
    assert analysis.status == "conflict"
    assert analysis.reason == "missing_baseline"
    assert resolve_body_merge_ours(live_snap, (), foreign_frontiers, b"", markdown_fallback=base) is None
    assert three_way_merge_markdown_ours(base, ours, theirs) == "Para A human.\n\nPara B proposal."
