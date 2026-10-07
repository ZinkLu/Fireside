"""Public domain and service APIs reject IDs from a different resource family."""

import json
import subprocess
import sys
from pathlib import Path


def test_cross_resource_ids_are_static_errors(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    source = tmp_path / "id_contract.py"
    source.write_text("""
from datetime import UTC, datetime
from fireside_kernel.ids import new_world_id, new_act_id, new_channel_id, new_entity_id, new_export_id, new_import_id, new_import_item_id, new_fact_id, new_seat_id, new_generation_id, new_branch_id, new_invite_id, new_principal_id
from fireside_channel.domain.ports import EventRepository
from fireside_access.domain.model import Invite, ViewContext
from fireside_access.domain.ports import InviteRepository
from fireside_server.routers.agents import AgentProfileDto, AgentTraceSummaryDto
from fireside_store.entities.rehearsal import AdvanceTaskEntity
from fireside_store.repos.access import SqlInviteRepository
from fireside_rehearsal.domain.model import AdvanceTask
from fireside_export.application import ExportService
from fireside_export.domain.ports import ExportJobRepository
from fireside_import.application.common import ImportCommonService
from fireside_import.application.review import ImportReviewService
from fireside_import.application.runner import ImportRunnerService
from fireside_import.domain.job import Chunk, ImportItem
from fireside_import.domain.ports import ImportRepository
from fireside_mediagen import MediaCallContext
from fireside_media.application.compose import MediaComposeService
from fireside_media.domain.asset import References
from fireside_media.domain.generation import PromptDraft
from fireside_store.repos.import_ import SqlImportRepository
from fireside_store.repos.export import SqlExportJobRepository
from fireside_store.repos.rehearsal import SqlActRecordRepository
from fireside_store.repos.curation import SqlConflictRepository
from fireside_world.domain.effective import effective_facts
from fireside_world.application.worlds import WorldService
from fireside_world.domain.model import FactDraft, Provenance
from fireside_timeline.application.service import TimelineService
from fireside_timeline.domain.ports import ActRepository
from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ConflictId, EntityId, PrincipalId, SeatId, TaskId

async def correct(worlds: WorldService, timeline: TimelineService, imports: ImportCommonService, exports: ExportService, review: ImportReviewService, events: EventRepository, acts: ActRepository, invite: Invite, view: ViewContext, profile: AgentProfileDto, trace: AgentTraceSummaryDto, advance: AdvanceTaskEntity, invites: InviteRepository) -> None:
    await worlds.get_world(new_world_id())
    await timeline.get_act(new_act_id())
    FactDraft(world_id=new_world_id(), layer="world", statement="fact", provenance=Provenance(kind="handwritten", author_role="driver"))
    await imports.get_job(new_import_id())
    await exports.get_export(new_export_id())
    await review.accept_items(new_import_id(), [new_import_item_id()])
    await events.visible(new_seat_id(), [new_act_id()], (new_act_id(), 0))
    depths: dict[ActId, int] = await acts.depth_of([new_act_id()])
    head: ActId | None = await timeline.head_act_id(new_branch_id())
    present: list[SeatId] | None = await SqlActRecordRepository().present_seat_ids(new_act_id())
    conflicts: list[ConflictId] = await SqlConflictRepository().open_for_lineage(new_channel_id(), [new_act_id()])
    effective_facts([], [], new_channel_id(), [new_act_id()])
    References(entity_avatar_ids=(new_entity_id(),))
    Chunk(job_id=new_import_id(), index=0, text="text", sha256="hash")
    ImportItem(id=new_import_item_id(), job_id=new_import_id(), kind="entity", dedupe_key="key", created_at=datetime.now(UTC))
    MediaCallContext(job_id=new_generation_id())
    claimed: PrincipalId | None = invite.claimed_by
    entity: EntityId | None = view.effective_entity_id
    profile_id: AgentProfileId = profile.id
    trace_id: AgentTraceId = trace.id
    task_id: TaskId = advance.id
    await invites.mark_claimed(new_invite_id(), new_principal_id(), datetime.now(UTC))

async def incorrect(worlds: WorldService, timeline: TimelineService, imports: ImportCommonService, exports: ExportService, review: ImportReviewService, runner: ImportRunnerService, export_repo: ExportJobRepository, import_repo: ImportRepository, events: EventRepository, compose: MediaComposeService, invites: InviteRepository, task: AdvanceTask, profile: AgentProfileDto, trace: AgentTraceSummaryDto) -> None:
    await worlds.get_world(new_channel_id())
    await timeline.get_act(new_entity_id())
    FactDraft(world_id=new_act_id(), layer="world", statement="fact", provenance=Provenance(kind="handwritten", author_role="driver"))
    await imports.get_job(new_export_id())
    await exports.get_export(new_world_id())
    await exports.delete_export(new_import_id())
    await review.accept_items(new_import_id(), [new_fact_id()])
    await runner.resume_import(new_act_id())
    await export_repo.get(new_import_id())
    await import_repo.get_item(new_entity_id())
    await events.visible(new_seat_id(), [new_act_id()], (new_world_id(), 0))
    Chunk(job_id=new_export_id(), index=0, text="text", sha256="hash")
    ImportItem(id=new_import_item_id(), job_id=new_export_id(), kind="entity", dedupe_key="key", created_at=datetime.now(UTC))
    MediaCallContext(job_id=new_export_id())
    await SqlImportRepository().get_job(new_export_id())
    await SqlExportJobRepository().delete(new_import_id())
    effective_facts([], [], new_channel_id(), [new_entity_id()])
    References(entity_avatar_ids=(new_fact_id(),))
    await compose.polish_draft(PromptDraft(text="draft"), purpose="portrait", world_id=new_world_id(), job_id=new_export_id())
    Invite(id=new_invite_id(), channel_id=new_channel_id(), seat_id=new_seat_id(), token_hash="hash", expires_at=datetime.now(UTC), created_at=datetime.now(UTC), claimed_by=new_world_id())
    await invites.mark_claimed(new_invite_id(), new_entity_id(), datetime.now(UTC))
    await SqlInviteRepository().mark_claimed(new_invite_id(), new_world_id(), datetime.now(UTC))
    await worlds.get_world(profile.id)
    await timeline.get_act(trace.id)
    AdvanceTaskEntity(id=new_world_id(), branch_id=new_branch_id(), channel_id=new_channel_id(), status="queued", data=task, created_at=datetime.now(UTC), updated_at=datetime.now(UTC))
""")
    result = subprocess.run(
        [
            str(Path(sys.executable).with_name("pyrefly")),
            "check",
            "--config",
            str(backend / "pyproject.toml"),
            "--output-format",
            "json",
            str(source),
        ],
        cwd=backend,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    report = json.JSONDecoder().raw_decode(result.stdout)[0]
    assert len(report["errors"]) == 25, result.stdout
    assert {error["name"] for error in report["errors"]} == {"bad-argument-type"}
    incorrect_line = next(
        i for i, line in enumerate(source.read_text().splitlines(), 1) if line.startswith("async def incorrect")
    )
    assert all(error["line"] > incorrect_line for error in report["errors"])
