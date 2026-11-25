"""Loro fork isolation, incremental delta export, and design §4.3.4 CRDT merge regression scenarios."""

from __future__ import annotations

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
    changed_containers_since,
    import_update_and_project,
)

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
