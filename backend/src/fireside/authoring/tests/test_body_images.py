"""Authoring assistant document cards (`has_image`) and body-image asset subset enforcement."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fireside_kernel.errors import ValidationError

from fireside.authoring.staging.area import StagingArea
from fireside.authoring.staging.edit import TextEdit
from fireside.authoring.validation import validate_operations
from fireside.authoring.workspace import ReadLedger, WorkspaceView
from fireside.models.authoring import AuthoringTarget, BeforeState, Operation, Snapshot
from fireside.models.ids import EntityId, WorldId
from fireside.models.rule import base_world_schema
from fireside.models.world import Entity, TreeNode, World


def _snapshot() -> Snapshot:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    wid = WorldId("wld_authoring_img")
    tavern_id = EntityId("ent_tavern")
    npc_id = EntityId("ent_npc")
    notes_id = EntityId("ent_notes")
    entities = (
        Entity(
            id=tavern_id,
            container_id=wid,
            name="Tavern",
            body_markdown="Warm fire.\n\n![Snow night](asset:med_snow)\n\n![After brawl](asset:med_brawl)\n",
        ),
        Entity(
            id=npc_id,
            container_id=wid,
            name="Keeper",
            avatar_ref="med_keeper_face",
            body_markdown="Wipes glasses.",
        ),
        Entity(
            id=notes_id,
            container_id=wid,
            name="Notes",
            body_markdown="Plain text only.",
        ),
    )
    world = World(
        id=wid,
        name="Harbor",
        file_tree=(
            TreeNode(id=tavern_id, kind="file"),
            TreeNode(id=npc_id, kind="file"),
            TreeNode(id=notes_id, kind="file"),
        ),
        created_at=now,
        updated_at=now,
    )
    return Snapshot(world=world, entities=entities, module=None, revision="rev_1")


def test_authoring_cards_expose_read_only_has_image():
    snapshot = _snapshot()
    view = WorkspaceView(snapshot)
    by_name = {e.name: e for e in snapshot.entities}
    assert view.card(by_name["Tavern"])["has_image"] is True
    assert view.card(by_name["Keeper"])["has_image"] is True
    assert view.card(by_name["Notes"])["has_image"] is False

    staging = StagingArea(view=view, schema=base_world_schema())
    assert staging.document_card(staging._build_document(by_name["Tavern"].id))["has_image"] is True
    assert staging.document_card(staging._build_document(by_name["Keeper"].id))["has_image"] is True
    assert staging.document_card(staging._build_document(by_name["Notes"].id))["has_image"] is False


def test_validate_operations_allows_subset_and_rejects_new_body_asset_refs():
    snapshot = _snapshot()
    tavern = next(e for e in snapshot.entities if e.name == "Tavern")

    # Preserve, reorder, change alt text, and delete an existing image: all allowed.
    ok_op = Operation(
        action="update_entity",
        entity_id=tavern.id,
        body_markdown="![Stormy winter night](asset:med_snow)\n\nWarm fire.",
        before=BeforeState(body_markdown=tavern.body_markdown),
    )
    validate_operations(snapshot, (ok_op,))

    # Introducing an unreferenced asset ID in update_entity is rejected.
    bad_update = Operation(
        action="update_entity",
        entity_id=tavern.id,
        body_markdown="![Snow night](asset:med_snow)\n\n![Hallucinated](asset:med_invented)",
        before=BeforeState(body_markdown=tavern.body_markdown),
    )
    with pytest.raises(ValidationError, match="body image asset"):
        validate_operations(snapshot, (bad_update,))

    # Introducing any body asset ID in create_entity is rejected.
    bad_create = Operation(
        action="create_entity",
        name="New Chapel",
        body_markdown="Quiet hall.\n\n![Forged](asset:med_snow)",
    )
    with pytest.raises(ValidationError, match="body image asset"):
        validate_operations(snapshot, (bad_create,))


async def test_staging_completion_check_and_compile_block_unreferenced_body_assets():
    snapshot = _snapshot()
    tavern = next(e for e in snapshot.entities if e.name == "Tavern")
    view = WorkspaceView(snapshot)
    staging = StagingArea(view=view, schema=base_world_schema())
    ledger = ReadLedger()
    ledger.mark_all_read(tavern.id, tavern.body_markdown, is_base=True)

    # Staging retains raw markdown for anchored edits, so moving/rewording an existing asset compiles cleanly.
    await staging.edit_document(
        tavern.id,
        [TextEdit(old_string="![Snow night](asset:med_snow)", new_string="![Blizzard dusk](asset:med_snow)")],
        ledger=ledger,
        page_limit=4000,
    )
    check = staging.completion_check(ledger)
    assert await check() is None

    # Staging a brand-new asset ID is rejected immediately and rolled back cleanly.
    with pytest.raises(ValidationError, match="body image asset"):
        await staging.insert_text(
            tavern.id,
            "![Invented](asset:med_hallucinated_999)",
            "end",
            ledger=ledger,
            page_limit=4000,
        )
    # Creating a new document with a body image asset ref is also rejected immediately.
    with pytest.raises(ValidationError, match="body image asset"):
        staging.create_document(
            name="Forged Room",
            content="![Forged](asset:med_snow)",
            ledger=ledger,
            page_limit=4000,
        )
    # Earlier valid rewording remains intact and compiles into a clean proposal.
    assert await check() is None
    target = AuthoringTarget(world_id=snapshot.world.id, name=snapshot.name, revision=snapshot.revision)
    proposal = staging.to_proposal(
        snapshot,
        answer="Updated image alt text",
        target=target,
        citations=(),
        session_id=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert len(proposal.operations) == 1
    assert "![Blizzard dusk](asset:med_snow)" in (proposal.operations[0].body_markdown or "")
