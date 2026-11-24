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
from fireside_kernel.ids import AgentTraceId, EntityId, PrincipalId, SeatId, new_entity_id, new_game_id, new_invite_id, new_module_id, new_principal_id, new_seat_id, new_world_id
from fireside_access.domain.model import Invite
from fireside_access.domain.ports import InviteRepository
from fireside_media.domain.asset import References
from fireside_play.application import GameService, TableService
from fireside_play.domain.ports import GameEventRepository
from fireside_server.routers.agents import AgentTraceSummaryDto
from fireside_store.repos.access import SqlInviteRepository
from fireside_world.application import ModuleService, WorldService

async def correct(worlds: WorldService, modules: ModuleService, games: GameService, table: TableService, events: GameEventRepository, invite: Invite, trace: AgentTraceSummaryDto, invites: InviteRepository) -> None:
    await worlds.get_world(new_world_id())
    await modules.get(new_module_id())
    await games.game(new_game_id())
    await table.narrate(new_game_id(), "text")
    await events.visible(new_game_id(), new_seat_id())
    References(entity_avatar_ids=(new_entity_id(),))
    claimed: PrincipalId | None = invite.claimed_by
    trace_id: AgentTraceId = trace.id
    await invites.mark_claimed(new_invite_id(), new_principal_id(), datetime.now(UTC))

async def incorrect(worlds: WorldService, modules: ModuleService, games: GameService, table: TableService, events: GameEventRepository, invites: InviteRepository, trace: AgentTraceSummaryDto) -> None:
    await worlds.get_world(new_game_id())
    await modules.get(new_world_id())
    await games.game(new_seat_id())
    await games.seat(new_game_id(), new_entity_id())
    await table.narrate(new_seat_id(), "text")
    await events.visible(new_seat_id(), new_seat_id())
    References(entity_avatar_ids=(new_seat_id(),))
    Invite(id=new_invite_id(), game_id=new_world_id(), seat_id=new_seat_id(), token_hash="hash", expires_at=datetime.now(UTC), created_at=datetime.now(UTC))
    await invites.mark_claimed(new_invite_id(), new_entity_id(), datetime.now(UTC))
    await SqlInviteRepository().mark_claimed(new_invite_id(), new_world_id(), datetime.now(UTC))
    await worlds.get_world(trace.id)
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
    assert len(report["errors"]) == 11, result.stdout
    assert {error["name"] for error in report["errors"]} == {"bad-argument-type"}
    incorrect_line = next(
        i for i, line in enumerate(source.read_text().splitlines(), 1) if line.startswith("async def incorrect")
    )
    assert all(error["line"] > incorrect_line for error in report["errors"])
