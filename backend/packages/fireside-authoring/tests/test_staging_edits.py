"""Unit tests for StagingArea, all 9 interactive write tools, guardrails, ledger shifts and Loro deltas."""

from __future__ import annotations

import base64
import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fireside_agents.config import AgentsConfig
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import ToolOutputBudget, TurnDeps
from fireside_authoring.staging.area import StagingArea, StagingLimits
from fireside_authoring.service.tools import AuthoringTools
from fireside_authoring.workspace import ReadLedger, WorkspaceView
from fireside_models.authoring import AuthoringTarget, Snapshot
from fireside_docs.collaboration import initial_body_state
from fireside_docs.fork import import_update_and_project
from fireside_models.world import StoredBody
from fireside_models.llm import CallContext
from fireside_models.rule import base_world_schema, DocumentTypeSchema, PropertySchema, RuleDocumentSchema
from fireside_models.world import Entity, TreeNode, World

NOW = datetime.now(UTC)
WORLD = World(id="wld_stage", name="Harbor", description="Foggy port city.", updated_at=NOW, created_at=NOW)
SCHEMA = RuleDocumentSchema(
    system="port",
    title="Harbor",
    doc_types=(
        DocumentTypeSchema(key="text", label="Text"),
        DocumentTypeSchema(
            key="character",
            label="Character",
            properties=(
                PropertySchema(key="hp", kind="number"),
                PropertySchema(key="role", kind="select", options=("ally", "rival")),
                PropertySchema(key="tags", kind="list"),
            ),
        ),
        DocumentTypeSchema(key="background", label="Background"),
    ),
)
TARGET = AuthoringTarget(world_id=WORLD.id, name=WORLD.name, revision="rev_base")


def make_entity(eid: str, name: str, body: str = "", **kw) -> Entity:
    return Entity(id=eid, name=name, body_markdown=body, container_id=WORLD.id, **kw)


def build_harness(
    docs: list[Entity],
    tree: tuple[TreeNode, ...] = (),
    *,
    limits: StagingLimits | None = None,
    page: int = 6000,
    total: int = 180000,
    calls: int = 60,
):
    stored = {e.id: StoredBody(snapshot=initial_body_state(e.body_markdown)) for e in docs}

    async def load_body(entity_id):
        return stored.get(entity_id)

    snapshot = Snapshot(world=WORLD.model_copy(update={"file_tree": tree}), entities=tuple(docs), revision="rev_base")
    view = WorkspaceView(snapshot)
    ledger = ReadLedger()
    staging = StagingArea(view=view, schema=SCHEMA, load_body=load_body, limits=limits)
    budget = ToolOutputBudget(page_chars=page, remaining=total)
    tools = AuthoringTools(view=view, ledger=ledger, budget=budget, staging=staging)
    deps = TurnDeps(
        role="authoring_assistant",
        ctx=CallContext(),
        config=AgentsConfig(),
        max_tool_calls=calls,
        output_budget=budget,
    )
    return ToolHost(tools.library(edit=True), deps), staging, ledger, stored, snapshot


async def ok(host: ToolHost, tool_name: str, /, **args) -> str:
    reply = await host.call(tool_name, args)
    assert not reply.is_error, reply.text
    assert len(reply.text) <= host.deps.output_budget.page_chars
    return reply.text


async def err(host: ToolHost, tool_name: str, /, **args) -> str:
    reply = await host.call(tool_name, args)
    assert reply.is_error, f"Expected error for {tool_name}({args}), got: {reply.text}"
    return reply.text


# ---------------------------------------------------------------------------
# edit_document
# ---------------------------------------------------------------------------


async def test_edit_document_unique_match_echo_notices_and_loro_delta():
    sage = make_entity(
        "ent_sage",
        "Sage",
        "# Sage\n\n## Feat\n\nMagic Initiate.\n\n## Equipment\n\nCalligrapher's Supplies.",
        doc_type="background",
    )
    host, staging, ledger, stored, snapshot = build_harness([sage])
    await ok(host, "read_document", doc=sage.id)

    reply = await ok(
        host,
        "edit_document",
        doc=sage.id,
        old_string="Magic Initiate.",
        new_string="_Magic Initiate_ (Wizard). See [[Arcane Tome]].",
    )
    assert 'Staged edit to "Sage"' in reply
    assert "1 replacement" in reply
    assert "\t*Magic Initiate* (Wizard). See [[Arcane Tome]]." in reply
    assert "[normalized]" in reply
    assert "[links] [[Arcane Tome]] does not match any document" in reply

    # Subsequent edit on untouched line works without re-reading (ledger shifted cleanly).
    await ok(
        host,
        "edit_document",
        doc=sage.id,
        old_string="Calligrapher's Supplies.",
        new_string="Quarterstaff and Ink.",
    )
    assert staging.bodies[sage.id].fork.commit_count == 2

    # Citation must still quote the BASE text, never AI-written text.
    [cite] = ledger.citations((sage.id,))
    assert "Magic Initiate." in cite.excerpt and "Arcane Tome" not in cite.excerpt

    proposal = staging.to_proposal(
        snapshot,
        answer="Updated Sage.",
        target=TARGET,
        citations=(cite,),
        session_id=None,
        created_at=NOW,
    )
    [op] = proposal.operations
    assert op.action == "update_entity" and op.entity_id == sage.id
    assert op.before.body_markdown == sage.body_markdown
    assert op.body_base is not None and op.body_update is not None
    # Server-only fields are omitted from public serialization, preserved in storage dict.
    assert "body_base" not in op.model_dump()
    assert "body_update" not in op.model_dump()
    assert op.to_storage_dict()["body_base"] == op.body_base
    # Importing body_update into the base Loro snapshot projects to the exact proposed Markdown.
    projected = import_update_and_project(stored[sage.id].snapshot, (), base64.b64decode(op.body_update))
    assert projected == op.body_markdown


async def test_edit_document_error_diagnostics_and_read_before_write():
    # Paragraphs separated by blank lines occupy odd line numbers (1, 3, 5, ..., 23).
    paragraphs = [
        f"Para {i}: repeated token" if i in (2, 6, 10) else f"Para {i}: detail about harbor {i}" for i in range(1, 13)
    ]
    doc = make_entity("ent_d", "Logbook", "\n\n".join(paragraphs))
    host, _, _, _, _ = build_harness([doc], limits=StagingLimits(lock_failures=20))

    # Para 7 is on line 13. Unread edit is rejected with exact read_document hint.
    msg = await err(host, "edit_document", doc=doc.id, old_string="Para 7: detail about harbor 7", new_string="Changed")
    assert "not been read" in msg and "start_line=13" in msg

    # Read only lines 1-5; line 13 stays unread.
    await ok(host, "read_document", doc=doc.id, start_line=1, max_lines=5)
    msg = await err(host, "edit_document", doc=doc.id, old_string="Para 7: detail about harbor 7", new_string="Changed")
    assert "Lines 13–13" in msg

    # Read full doc now.
    await ok(host, "read_document", doc=doc.id, start_line=6, max_lines=30)

    # Empty old_string rejected.
    assert "insert_text" in await err(host, "edit_document", doc=doc.id, old_string="", new_string="x")

    # Line-number prefix detected explicitly.
    prefixed = await err(
        host, "edit_document", doc=doc.id, old_string="5\tPara 3: detail about harbor 3", new_string="x"
    )
    assert "line-number prefixes" in prefixed

    # Not found returns closest matches with line numbers.
    missing = await err(
        host, "edit_document", doc=doc.id, old_string="para 3: DETAIL  about   harbor 3", new_string="x"
    )
    assert "not found" in missing and "Closest matches:" in missing and "Line 5" in missing

    # Ambiguous match lists all matching line numbers (paras 2, 6, 10 -> lines 3, 11, 19); replace_all succeeds.
    ambig = await err(host, "edit_document", doc=doc.id, old_string="repeated token", new_string="unique token")
    assert "matches 3 places" in ambig and "3, 11, 19" in ambig
    replaced = await ok(
        host, "edit_document", doc=doc.id, old_string="repeated token", new_string="unique token", replace_all=True
    )
    assert "3 replacements" in replaced


async def test_edit_document_multi_edit_is_atomic_on_mid_batch_failure():
    doc = make_entity("ent_m", "Notes", "Alpha one.\n\nBeta two.\n\nGamma three.")
    host, staging, _, _, _ = build_harness([doc])
    await ok(host, "read_document", doc=doc.id)

    # Second edit fails -> first edit must NOT take effect.
    failure = await err(
        host,
        "edit_document",
        doc=doc.id,
        edits=[
            {"old_string": "Alpha one.", "new_string": "Alpha revised."},
            {"old_string": "Nonexistent.", "new_string": "Boom."},
        ],
    )
    assert "Edit #2:" in failure
    assert staging.bodies[doc.id].current_markdown == doc.body_markdown
    assert not staging.bodies[doc.id].dirty
    assert staging.bodies[doc.id].fork.commit_count == 0

    # Valid batch commits each step sequentially and updates markdown.
    out = await ok(
        host,
        "edit_document",
        doc=doc.id,
        edits=[
            {"old_string": "Alpha one.", "new_string": "Alpha revised."},
            {"old_string": "Gamma three.", "new_string": "Gamma revised."},
        ],
    )
    assert "2 replacements" in out
    assert staging.bodies[doc.id].fork.commit_count == 2
    assert "Alpha revised." in staging.bodies[doc.id].current_markdown
    assert "Gamma revised." in staging.bodies[doc.id].current_markdown


# ---------------------------------------------------------------------------
# insert_text & write_document
# ---------------------------------------------------------------------------


async def test_insert_text_positions_heading_ambiguity_and_code_fence_safety():
    body = (
        "# Overview\n\nIntro paragraph.\n\n"
        "## Rules\n\n```python\n## Rules\n# fake heading inside code\n```\n\nRule text.\n\n"
        "### Details\n\nNested detail.\n\n"
        "## Notes\n\nFinal note."
    )
    doc = make_entity("ent_i", "Guide", body)
    host, staging, _, _, _ = build_harness([doc])

    # Must call read_document at least once before insert_text on existing doc.
    assert "read_document" in await err(host, "insert_text", doc=doc.id, text="Early", position="end")

    await ok(host, "read_document", doc=doc.id, max_lines=3)

    # Code-fenced `## Rules` must NOT cause heading ambiguity; end_of_section stops before `## Notes` (after `### Details`).
    await ok(host, "insert_text", doc=doc.id, text="Added at end of Rules.", position="end_of_section:## Rules")
    current = staging.bodies[doc.id].current_markdown
    assert "Nested detail.\n\nAdded at end of Rules.\n\n## Notes" in current

    await ok(host, "insert_text", doc=doc.id, text="Before Notes.", position="before_heading:## Notes")
    await ok(host, "insert_text", doc=doc.id, text="Right after Notes.", position="after_heading:## Notes")
    await ok(host, "insert_text", doc=doc.id, text="Prelude.", position="start")
    await ok(host, "insert_text", doc=doc.id, text="Epilogue.", position="end")
    final = staging.bodies[doc.id].current_markdown
    assert final.startswith("Prelude.\n\n# Overview")
    assert final.endswith("Epilogue.")
    assert "Before Notes.\n\n## Notes\n\nRight after Notes." in final

    # Missing heading lists available headings.
    miss = await err(host, "insert_text", doc=doc.id, text="x", position="after_heading:## Missing")
    assert "## Rules" in miss and "## Notes" in miss


async def test_write_document_enforces_length_and_full_read_limits():
    short_doc = make_entity("ent_s", "Short", "Line one.\n\nLine two.\n\nLine three.")
    long_doc = make_entity("ent_l", "Warlock", "A" * 9000)
    host, staging, _, _, _ = build_harness([short_doc, long_doc])

    # Existing doc > 8,000 chars cannot use write_document.
    await ok(host, "read_document", doc=long_doc.id)
    msg = await err(host, "write_document", doc=long_doc.id, content="Rewritten")
    assert "9,000 chars" in msg and "edit_document" in msg

    # Partial read of short doc blocks write_document.
    await ok(host, "read_document", doc=short_doc.id, start_line=1, max_lines=2)
    partial = await err(host, "write_document", doc=short_doc.id, content="Fresh body.")
    assert "Read all" in partial and "first unread line: 3" in partial

    # After reading the remaining lines, write_document succeeds.
    await ok(host, "read_document", doc=short_doc.id, start_line=3, max_lines=10)
    await ok(host, "write_document", doc=short_doc.id, content="Fresh body.")
    assert staging.bodies[short_doc.id].current_markdown == "Fresh body."


# ---------------------------------------------------------------------------
# create_document, set_document_fields, edit_tree, set_workspace_fields
# ---------------------------------------------------------------------------


async def test_create_document_temp_id_flows_through_reads_edits_links_and_fields():
    existing = make_entity("ent_ex", "Harbor Watch", "Patrols the quay.")
    host, staging, ledger, _, snapshot = build_harness([existing])

    created = await ok(
        host,
        "create_document",
        name="Arcane Order",
        doc_type="character",
        content="Founded beside [[Harbor Watch]].",
        summary="Secret scholars",
        attributes=json.dumps({"hp": 12, "role": "ally"}),
    )
    assert "id=new:1" in created

    # New document is immediately readable, searchable, editable, and linkable.
    await ok(host, "insert_text", doc="new:1", text="Second paragraph.", position="end")
    await ok(host, "edit_document", doc="new:1", old_string="Second paragraph.", new_string="Updated second paragraph.")
    await ok(host, "set_document_fields", doc="new:1", attributes=json.dumps({"hp": 14, "role": None}))
    read_new = await ok(host, "read_document", doc="new:1")
    assert '"staged":true' in read_new and "Updated second paragraph." in read_new
    found = json.loads(await ok(host, "find_documents", query="Arcane"))
    assert [i["id"] for i in found["items"]] == ["new:1"]

    # Link existing doc to new:1 -> creates dependency for partial apply!
    await ok(host, "read_document", doc=existing.id)
    await ok(host, "insert_text", doc=existing.id, text="Allied with [[Arcane Order]].", position="end")
    # new:1 never enters citations even if requested.
    assert all(c.id != "new:1" for c in ledger.citations(("new:1", existing.id)))

    proposal = staging.to_proposal(
        snapshot, answer="Added order.", target=TARGET, citations=(), session_id=None, created_at=NOW
    )
    assert [op.action for op in proposal.operations] == ["create_entity", "update_entity"]
    create_op, update_op = proposal.operations
    assert create_op.temp_id == "new:1" and create_op.attributes == {"hp": 14}
    assert update_op.depends_on == ("new:1",)


async def test_set_document_fields_requires_header_and_applies_merge_patch_and_schema():
    char = make_entity(
        "ent_c", "Mara", "Line 1\n\nLine 2\n\nLine 3", doc_type="character", attributes={"hp": 10, "role": "ally"}
    )
    host, staging, _, _, snapshot = build_harness([char])

    # Reading from line 3 does NOT read the header -> set_document_fields must reject.
    await ok(host, "read_document", doc=char.id, start_line=3)
    assert "start_line=1" in await err(host, "set_document_fields", doc=char.id, summary="Captain")

    # Reading from line 1 authorizes header edits.
    await ok(host, "read_document", doc=char.id, start_line=1)
    # Invalid schema attribute rejected.
    assert "number" in await err(host, "set_document_fields", doc=char.id, attributes='{"hp": "not-a-number"}')
    assert "ally" in await err(host, "set_document_fields", doc=char.id, attributes='{"role": "invalid"}')
    # The attributes are the text of one JSON object; an object or broken text is refused at the boundary.
    assert "type=json_type" in await err(host, "set_document_fields", doc=char.id, attributes={"hp": 15})
    assert "type=json_invalid" in await err(host, "set_document_fields", doc=char.id, attributes='{"hp": ')

    # Merge patch deletes null keys and keeps untouched keys.
    await ok(host, "set_document_fields", doc=char.id, summary="Harbor Captain", attributes='{"hp": 15, "role": null}')
    # Also edit body -> must merge into a SINGLE update_entity operation!
    await ok(host, "edit_document", doc=char.id, old_string="Line 1", new_string="Line 1 updated")
    proposal = staging.to_proposal(
        snapshot, answer="Updated Mara.", target=TARGET, citations=(), session_id=None, created_at=NOW
    )
    assert len(proposal.operations) == 1
    [op] = proposal.operations
    assert op.action == "update_entity" and op.summary == "Harbor Captain"
    assert op.attributes == {"hp": 15} and op.body_markdown.startswith("Line 1 updated")


async def test_edit_tree_visibility_cycles_nonempty_delete_atomicity_and_proposal():
    a = make_entity("ent_a", "Fiend")
    b = make_entity("ent_b", "Archfey")
    tree = (
        TreeNode(id="fld_classes", kind="folder", name="Classes"),
        TreeNode(id="fld_empty", kind="folder", name="Empty"),
        TreeNode(id=a.id, kind="file", parent_id="fld_classes"),
        TreeNode(id=b.id, kind="file"),
    )
    host, staging, _, _, snapshot = build_harness([a, b], tree)

    # Moving unseen item fails before browsing.
    assert "not been inspected" in await err(host, "edit_tree", operations=[{"op": "move", "items": [b.id], "to": ""}])

    # Browse root and Classes folder.
    await ok(host, "list_folder")
    await ok(host, "list_folder", folder="Classes")

    # Deleting non-empty folder fails atomically (create_folder in same batch is rolled back!).
    assert "not empty" in await err(
        host,
        "edit_tree",
        operations=[
            {"op": "create_folder", "name": "Temp", "parent": ""},
            {"op": "delete_folder", "folder": "Classes"},
        ],
    )
    assert not staging.tree_ops

    # Cycle detection: cannot move Classes into a subfolder of Classes.
    await ok(host, "edit_tree", operations=[{"op": "create_folder", "name": "Patrons", "parent": "Classes"}])
    assert "into itself or a child" in await err(
        host,
        "edit_tree",
        operations=[{"op": "move", "items": ["fld_classes"], "to": "new_folder:1"}],
    )

    # Move existing docs, rename empty folder, then delete empty folder.
    out = json.loads(
        await ok(
            host,
            "edit_tree",
            operations=[
                {"op": "move", "items": ["doc:" + a.id, "Archfey"], "to": "new_folder:1"},
                {"op": "rename_folder", "folder": "Empty", "name": "Legacy"},
                {"op": "delete_folder", "folder": "Legacy"},
            ],
        )
    )
    assert out["staged_tree_ops"] == 3
    proposal = staging.to_proposal(
        snapshot, answer="Organized.", target=TARGET, citations=(), session_id=None, created_at=NOW
    )
    [op] = proposal.operations
    assert op.action == "replace_tree" and op.tree_ops and len(op.tree_ops) == 4
    assert op.provides == ("new_folder:1",)
    folder_names = {n.name for n in op.file_tree if n.kind == "folder"}
    assert folder_names == {"Classes", "Patrons"}


async def test_set_workspace_fields_view_changes_and_discard_changes():
    doc = make_entity("ent_w", "Dock", "Old pier.\n\nSecond line.")
    host, staging, ledger, _, snapshot = build_harness([doc])

    assert await ok(host, "view_changes") == "No staged changes."
    await ok(host, "read_document", doc=doc.id)
    await ok(host, "edit_document", doc=doc.id, old_string="Old pier.", new_string="Stone pier.")
    await ok(host, "set_workspace_fields", name="New Harbor", description="Rebuilt port.")
    await ok(host, "create_document", name="Signal Bell", content="Rings at dusk.")

    summary = json.loads(await ok(host, "view_changes"))
    assert summary["total"] == 3
    diff = await ok(host, "view_changes", doc=doc.id)
    assert "-Old pier." in diff and "+Stone pier." in diff and "End of diff" in diff

    # Discard existing doc edit -> restores base projection & fork reset.
    assert "Discarded" in await ok(host, "discard_changes", doc=doc.id)
    assert staging.bodies[doc.id].current_markdown == doc.body_markdown
    assert not staging.bodies[doc.id].dirty
    assert staging.bodies[doc.id].fork.commit_count == 0
    assert "No staged changes" in await ok(host, "view_changes", doc=doc.id)

    # Discard newly created doc -> removes from creations and virtual tree.
    assert "Discarded" in await ok(host, "discard_changes", doc="new:1")
    assert not staging.creations

    proposal = staging.to_proposal(
        snapshot, answer="Renamed world.", target=TARGET, citations=(), session_id=None, created_at=NOW
    )
    [op] = proposal.operations
    assert op.action == "update_world" and op.name == "New Harbor" and op.description == "Rebuilt port."
    assert await staging.completion_check(ledger)() is None


# ---------------------------------------------------------------------------
# Guardrails (§7)
# ---------------------------------------------------------------------------


async def test_guardrails_consecutive_failure_warning_lock_and_write_limits():
    doc = make_entity("ent_g", "Guard", "One single line.")
    limits = StagingLimits(max_write_calls=12, max_created=2, warn_failures=3, lock_failures=5)
    host, _, _, _, _ = build_harness([doc], limits=limits)
    await ok(host, "read_document", doc=doc.id)

    for attempt in range(1, 6):
        msg = await err(host, "edit_document", doc=doc.id, old_string="MISSING", new_string="x")
        if attempt == 3:
            assert "3 consecutive" in msg and "view_changes" in msg
        if attempt == 5:
            assert "locked" in msg

    # Document is now locked even for a valid edit!
    locked = await err(host, "edit_document", doc=doc.id, old_string="One single line.", new_string="Valid.")
    assert "locked" in locked

    # Creation cap (max_created=2).
    await ok(host, "create_document", name="One")
    await ok(host, "create_document", name="Two")
    assert "Creation limit" in await err(host, "create_document", name="Three")


@pytest.mark.parametrize("page_chars", [400, 650, 6000])
async def test_write_tools_and_view_changes_never_exceed_page_budget(page_chars):
    fog, harbor, doc_ch, world_ch = chr(0x96FE), chr(0x6E2F), chr(0x6587), chr(0x754C)
    tricky = f'{fog}{harbor}"\\🙂' * 25
    doc = make_entity("ent_p", f"{fog}{harbor}{doc_ch}" * 12, f"# {fog}{harbor}\n\n{tricky}\n\n{doc_ch}{world_ch}.")
    host, _, _, _, _ = build_harness([doc], page=page_chars, total=500000)
    await ok(host, "read_document", doc=doc.id)
    await ok(host, "insert_text", doc=doc.id, text=tricky, position="end")
    note = json.dumps({"note": tricky}, ensure_ascii=False)
    await ok(host, "set_document_fields", doc=doc.id, summary=tricky[:200], attributes=note)
    await ok(host, "create_document", name=f"{doc_ch}{harbor}" * 10, content=tricky)
    await ok(host, "set_workspace_fields", name=f"{world_ch}{harbor}" * 10, description=tricky)
    await ok(host, "view_changes")
    await ok(host, "view_changes", doc=doc.id)
    await ok(host, "discard_changes", doc=doc.id)


# ---------------------------------------------------------------------------
# PR #14 review fixes: items 1, 3, 4
# ---------------------------------------------------------------------------


async def test_tree_move_before_unfiled_or_missing_node_raises_validation_error():
    from fireside_authoring.staging.tree import TreeOperationInput, tree_move
    from fireside_authoring.staging.area import _TreeBatchState
    from fireside_kernel.errors import ValidationError

    filed = make_entity("ent_f", "Filed")
    unfiled = make_entity("ent_u", "Unfiled")
    # Only `filed` is in the persisted tree; `unfiled` is placed in the virtual __unfiled__ folder.
    tree = (TreeNode(id=filed.id, kind="file", parent_id=None),)
    host, staging, ledger, _, _ = build_harness([filed, unfiled], tree)
    await ok(host, "list_folder")
    await ok(host, "list_folder", folder="__unfiled__")

    # Attempting to place `filed` before `unfiled` in root must return a clean ValidationError, never StopIteration.
    msg = await err(
        host,
        "edit_tree",
        operations=[{"op": "move", "items": [filed.id], "to": "", "before": unfiled.id}],
    )
    assert "before target" in msg

    # The index places the anchor in the destination, but the persisted nodes have no such anchor.
    state = _TreeBatchState(
        nodes=[TreeNode(id=filed.id, kind="file", parent_id=None)], folder_counter=0, new_folders={}, ledger=ledger
    )
    idx = staging._tree_index(state.nodes)
    idx.parents[unfiled.id] = ""
    with pytest.raises(ValidationError, match="not filed"):
        tree_move(
            state,
            TreeOperationInput(op="move", items=[filed.id], to="", before=unfiled.id),
            idx,
            "",
            all_doc_keys=staging._all_doc_keys(),
            creation_keys=staging.creations,
            existing_keys=staging.view.entities,
            effective_name=staging._effective_name,
        )


async def test_failed_write_calls_consume_write_call_budget():
    doc = make_entity("ent_b", "BudgetDoc", "Single line.")
    host, staging, _, _, _ = build_harness([doc], limits=StagingLimits(max_write_calls=3))

    # Three failing write calls (bad doc ref, empty field update, empty tree ops) consume all 3 write calls.
    await err(host, "edit_document", doc="ent_nonexistent", old_string="a", new_string="b")
    await err(host, "set_document_fields", doc=doc.id)
    await err(host, "edit_tree", operations=[])
    assert staging.write_calls == 3

    # The fourth write attempt is rejected by the write-call budget.
    blocked = await err(host, "create_document", name="Overflow")
    assert "Write call limit (3)" in blocked


async def test_immediate_validation_caps_operations_at_30_and_completion_check_catches_invalid_compile():
    docs = [make_entity(f"ent_{i}", f"Doc {i}", f"Body {i}.") for i in range(32)]
    # Even if limits.max_documents is configured above 30, immediate staging enforces the 30-operation cap.
    host, staging, ledger, _, _ = build_harness(
        docs, limits=StagingLimits(max_documents=35, max_write_calls=60), calls=100
    )
    for i in range(30):
        await ok(host, "read_document", doc=docs[i].id)
        await ok(host, "edit_document", doc=docs[i].id, old_string=f"Body {i}.", new_string=f"Edited {i}.")
    await ok(host, "read_document", doc=docs[30].id)
    cap_err = await err(host, "edit_document", doc=docs[30].id, old_string="Body 30.", new_string="Edited 30.")
    assert "30 operations" in cap_err
    assert await staging.completion_check(ledger)() is None

    # If staged state ever becomes invalid for compilation, completion_check returns actionable retry feedback.
    from fireside_authoring.staging.area import StagedCreation
    from fireside_docs.fork import DocumentFork

    staging.creations["new:bad"] = StagedCreation(
        temp_id="new:bad",
        name="   ",
        doc_type="text",
        summary="",
        aliases=(),
        attributes={},
        folder_id=None,
        fork=DocumentFork.empty(),
        current_markdown="",
    )
    feedback = await staging.completion_check(ledger)()
    assert feedback is not None and "Staged proposal validation failed" in feedback


async def test_table_ui_rejects_bad_styles_and_updates_xml_and_assets_together():
    host, staging, _, _, snapshot = build_harness([])
    staging.schema = base_world_schema()
    fields = {"name": "Layout", "doc_type": "table_ui"}
    xml = '<character_card version="1" style="background:url(asset:paper)"><field key="hp"/></character_card>'
    meta = json.dumps({"version": 1, "assets": {"paper": "med_demo"}})
    feedback = await err(
        host, "create_document", **fields, body_markdown=xml.replace("background", "position"), meta=meta
    )
    assert "position" in feedback and "character_card" in feedback and "style" in feedback
    await ok(host, "create_document", **fields, body_markdown=xml, meta=meta)
    assert "paper" in await err(host, "set_document_fields", doc="new:1", meta='{"assets":{}}')
    assert "paper" in await ok(host, "read_document", doc="new:1")
    await ok(
        host,
        "set_document_fields",
        doc="new:1",
        meta=meta.replace("paper", "ink"),
        body_markdown=xml.replace("paper", "ink"),
    )
    [op] = staging.compile_operations(snapshot)
    assert op.meta.assets == {"ink": "med_demo"}
    assert "asset:ink" in op.body_markdown
