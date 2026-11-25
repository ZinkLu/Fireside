"""Unit tests for unified operation validation (⑤), pure staging edit helpers (④),
body merge convergence (⑦), and context strategy resolution (③).
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fireside_authoring.application.merge import resolve_body_ours
from fireside_authoring.application.service import AuthoringService, ContextStrategy
from fireside_authoring.application.staging import StagingArea
from fireside_authoring.application.staging_edit import (
    TextEdit,
    apply_insert,
    changed_line_window,
    find_closest_matches,
    format_edit_echo,
    headings_with_lines,
    merge_patch,
    validate_doc_name_and_aliases,
)
from fireside_authoring.application.workspace import ReadLedger, WorkspaceView
from fireside_authoring.config import AuthoringConfig
from fireside_authoring.domain.model import (
    MAX_PROPOSAL_OPERATIONS,
    AuthoringOutput,
    AuthoringTarget,
    Operation,
    Snapshot,
)
from fireside_authoring.domain.validation import validate_operations
from fireside_docs.domain.collaboration import export_snapshot, open_body, write_document
from fireside_docs.domain.document import document_from_markdown
from fireside_docs.domain.fork import DocumentFork
from fireside_docs.domain.ports import StoredBody
from fireside_kernel.errors import ValidationError
from fireside_world.domain.doc_schemas import DocumentTypeSchema, RuleDocumentSchema
from fireside_world.domain.model import Entity, TreeNode, World
from fireside_world.domain.modules import Module

NOW = datetime.now(UTC)
WORLD = World(id="wld_val", name="Harbor", description="Foggy port.", updated_at=NOW, created_at=NOW)
ENTITY = Entity(id="ent_1", name="Sage", doc_type="text", body_markdown="Base text.", container_id=WORLD.id)
MODULE = Module(
    id="mod_1",
    world_id=WORLD.id,
    title="Foggy Night",
    seed="Mystery at the pier.",
    created_at=NOW,
    updated_at=NOW,
)
WORLD_SNAP = Snapshot(world=WORLD, entities=(ENTITY,), revision="rev_1")
MODULE_SNAP = Snapshot(world=WORLD, entities=(ENTITY,), module=MODULE, revision="rev_2")


# ---------------------------------------------------------------------------
# Item ⑤: Rule-by-rule Operation validation regression tests
# ---------------------------------------------------------------------------


def test_validate_operations_enforces_30_operation_cap():
    ops_30 = tuple(Operation(action="create_entity", name=f"Doc {i}") for i in range(MAX_PROPOSAL_OPERATIONS))
    validate_operations(WORLD_SNAP, ops_30)

    ops_31 = (*ops_30, Operation(action="create_entity", name="Overflow"))
    with pytest.raises(ValidationError, match="at most 30 operations"):
        validate_operations(WORLD_SNAP, ops_31)


@pytest.mark.parametrize(
    ("op", "match"),
    [
        (Operation(action="create_entity", name="Doc", description="nope"), "Unexpected fields"),
        (Operation(action="update_entity", entity_id="ent_1", description="nope"), "Unexpected fields"),
        (Operation(action="update_world", name="New", summary="nope"), "Unexpected fields"),
        (Operation(action="replace_tree", file_tree=(), name="nope"), "Unexpected fields"),
        (Operation(action="create_entity", name="   "), "name cannot be blank"),
        (Operation(action="update_entity", entity_id="ent_1", name="  "), "name cannot be blank"),
        (Operation(action="update_world", name="  "), "name cannot be blank"),
        (Operation(action="create_entity", body_markdown="orphan"), "needs a name"),
        (Operation(action="update_entity", entity_id="ent_missing", summary="x"), "outside the current workspace"),
        (Operation(action="update_entity", entity_id="ent_1"), "edit is empty"),
        (Operation(action="replace_tree"), "requires file_tree"),
        (Operation(action="update_world"), "Invalid workspace metadata edit"),
        (Operation(action="update_module", name="Wrong scope"), "Invalid workspace metadata edit"),
    ],
)
def test_validate_operations_rejects_every_invalid_invariant(op: Operation, match: str):
    with pytest.raises(ValidationError, match=match):
        validate_operations(WORLD_SNAP, (op,))


def test_validate_operations_allow_deleted_and_module_scope_symmetry():
    deleted_update = Operation(action="update_entity", entity_id="ent_deleted", summary="updated")
    with pytest.raises(ValidationError, match="outside the current workspace"):
        validate_operations(WORLD_SNAP, (deleted_update,), allow_deleted=False)
    # Allowed during merge conflict planning so missing targets become needs_review.
    validate_operations(WORLD_SNAP, (deleted_update,), allow_deleted=True)
    # Empty edit still fails even when allow_deleted=True.
    with pytest.raises(ValidationError, match="edit is empty"):
        validate_operations(
            WORLD_SNAP, (Operation(action="update_entity", entity_id="ent_deleted"),), allow_deleted=True
        )

    # Module snapshot accepts update_module and rejects update_world.
    validate_operations(MODULE_SNAP, (Operation(action="update_module", name="New Title"),))
    with pytest.raises(ValidationError, match="Invalid workspace metadata edit"):
        validate_operations(MODULE_SNAP, (Operation(action="update_world", name="Wrong"),))


def test_staging_and_service_share_identical_validation_rules():
    schema = RuleDocumentSchema(system="s", title="S", doc_types=(DocumentTypeSchema(key="text", label="Text"),))
    view = WorkspaceView(WORLD_SNAP, ())
    staging = StagingArea(view=view, schema=schema)
    ledger = ReadLedger()
    ledger.mark_all_read(ENTITY.id, ENTITY.body_markdown)
    staging.create_document(name="Fresh", content="Hello", ledger=ledger, page_limit=4000)
    target = AuthoringTarget(world_id=WORLD.id, name=WORLD.name, revision=WORLD_SNAP.revision)
    proposal = staging.to_proposal(
        WORLD_SNAP, answer="Done", target=target, citations=(), session_id=None, created_at=NOW
    )
    validate_operations(WORLD_SNAP, proposal.operations)

    # Corrupt staged creation name -> staging.to_proposal fails with the exact unified ValidationError.
    staging.creations["new:1"].name = "   "
    with pytest.raises(ValidationError, match="name cannot be blank"):
        staging.to_proposal(WORLD_SNAP, answer="Done", target=target, citations=(), session_id=None, created_at=NOW)

    # Service._proposal uses the same unified validator and rejects blank names identically.
    svc = object.__new__(AuthoringService)
    svc.clock = SimpleNamespace(now=lambda: NOW)  # type: ignore[assignment]
    bad_output = AuthoringOutput(answer="Bad", operations=(Operation(action="create_entity", name="   "),))
    with pytest.raises(ValidationError, match="name cannot be blank"):
        svc._proposal(WORLD_SNAP, bad_output, target, (), None)


# ---------------------------------------------------------------------------
# Item ④: Direct unit tests for pure staging_edit helpers
# ---------------------------------------------------------------------------


def test_staging_edit_pure_helpers():
    assert merge_patch({"a": 1, "b": {"x": 1, "y": 2}}, {"b": {"y": None, "z": 3}, "a": None}) == {
        "b": {"x": 1, "z": 3}
    }
    assert validate_doc_name_and_aliases(" Sage ", [" Scholar "]) == ("Sage", ("Scholar",))
    with pytest.raises(ValidationError, match="distinct valid link target"):
        validate_doc_name_and_aliases("Sage", ["sage"])

    md = "# Intro\n\n```md\n# Not a heading\n```\n\n## Details\nBody."
    assert headings_with_lines(md) == [(1, 1, "# Intro"), (7, 2, "## Details")]

    inserted = apply_insert("## Intro\nLine 1\n\n## Details\nLine 2", "Added.", "end_of_section:## Intro", "Sage")
    assert inserted == "## Intro\nLine 1\n\nAdded.\n\n## Details\nLine 2"

    matches = find_closest_matches("Alpha beta gamma\nDelta epsilon", "alpha beta gam")
    assert matches and matches[0][0] == 1

    window = changed_line_window("a\nb\nc\nd\ne", "a\nb\nC\nd\ne")
    assert window == (1, 5)
    echo, echoed = format_edit_echo("Header", "line1\nline2", (1, 2), ["[links] [[Missing]]"], 500)
    assert echoed == (1, 2) and "1\tline1" in echo and "[links]" in echo
    assert TextEdit(old_string="a", new_string="b").replace_all is False


# ---------------------------------------------------------------------------
# Item ⑦: Converged resolve_body_ours tests (crdt / markdown_fallback / ours_only)
# ---------------------------------------------------------------------------


def test_resolve_body_ours_routes_crdt_markdown_fallback_and_ours_only():
    base = "Para A base.\n\nPara B base.\n\nPara C base."
    ours = "Para A base.\n\nPara B proposal.\n\nPara C base."
    theirs = "Para A human.\n\nPara B human.\n\nPara C base."

    doc = open_body()
    doc.peer_id = 1
    write_document(doc, document_from_markdown(base))
    base_snap = export_snapshot(doc)

    fork = DocumentFork.from_stored(base_snap)
    fork.commit_tree(document_from_markdown(ours), origin="authoring:t")
    live = open_body(base_snap)
    live.peer_id = 42
    write_document(live, document_from_markdown(theirs))
    stored = StoredBody(snapshot=export_snapshot(live), updates=())

    # 1. Valid CRDT base/delta -> container-level resolution.
    md_crdt, src_crdt = resolve_body_ours(
        base, ours, theirs, stored=stored, base_bytes=fork.base_frontiers, delta_bytes=fork.export_delta()
    )
    assert src_crdt == "crdt"
    assert md_crdt == "Para A human.\n\nPara B proposal.\n\nPara C base."

    # 2. Missing baseline frontiers -> falls back through single entry point to markdown_fallback.
    foreign = open_body()
    foreign.peer_id = 99
    write_document(foreign, document_from_markdown("Foreign."))
    md_fb, src_fb = resolve_body_ours(
        base, ours, theirs, stored=stored, base_bytes=foreign.oplog_frontiers.encode(), delta_bytes=b""
    )
    assert src_fb == "markdown_fallback"
    assert md_fb == md_crdt

    # 3. No Loro delta at all (static proposal) -> same markdown_fallback entry point.
    md_static, src_static = resolve_body_ours(base, ours, theirs)
    assert src_static == "markdown_fallback"
    assert md_static == md_crdt

    # 4. No base markdown -> ours_only.
    md_ours, src_ours = resolve_body_ours(None, ours, theirs)
    assert src_ours == "ours_only"
    assert md_ours == ours


# ---------------------------------------------------------------------------
# Item ③: Strategy resolution enum tests
# ---------------------------------------------------------------------------


def test_resolve_strategy_enum_covers_progressive_static_and_fallback():
    target = AuthoringTarget(world_id=WORLD.id, name=WORLD.name, revision=WORLD_SNAP.revision)
    svc = object.__new__(AuthoringService)
    svc.config = AuthoringConfig(context_strategy="progressive")
    svc.agent_host = SimpleNamespace(
        context_model=lambda template, purpose, ctx: SimpleNamespace(id="model:a"),
    )  # type: ignore[assignment]

    inst_tools = SimpleNamespace(
        template="tpl",
        gateway=SimpleNamespace(supports_tools=lambda m: True),
    )
    resolved_prog = svc._resolve_strategy(inst_tools, "authoring_generate", target)  # type: ignore[arg-type]
    assert resolved_prog.strategy is ContextStrategy.PROGRESSIVE
    assert resolved_prog.strategy.value == "progressive"
    assert resolved_prog.strategy.is_progressive and resolved_prog.strategy.tools_available
    assert resolved_prog.ctx.model_override == "model:a"

    inst_no_tools = SimpleNamespace(
        template="tpl",
        gateway=SimpleNamespace(supports_tools=lambda m: False),
    )
    resolved_fb = svc._resolve_strategy(inst_no_tools, "authoring_generate", target)  # type: ignore[arg-type]
    assert resolved_fb.strategy is ContextStrategy.STATIC_FALLBACK
    assert resolved_fb.strategy.value == "static(fallback)"
    assert not resolved_fb.strategy.is_progressive and not resolved_fb.strategy.tools_available

    svc.config = AuthoringConfig(context_strategy="static")
    resolved_static = svc._resolve_strategy(inst_no_tools, "authoring_generate", target)  # type: ignore[arg-type]
    assert resolved_static.strategy is ContextStrategy.STATIC
    assert resolved_static.strategy.value == "static"
    assert not resolved_static.strategy.is_progressive and resolved_static.strategy.tools_available
    assert resolved_static.ctx.model_override is None
