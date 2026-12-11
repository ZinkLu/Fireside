"""The session brief watermark migration: an in-flight GM receives the brief it has not read, and only that one."""

from __future__ import annotations

import json
import sqlite3

from alembic import command
from fireside.agents.host import AgentHost
from fireside.agents.service.conversations import FiresideConversationStore
from fireside.llm.config import LlmConfig
from fireside.llm.gateway import build_gateway
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.testing import TestProviderControl
from fireside.models.ids import GameId, PrincipalId, SeatId
from fireside.models.llm import Purpose
from fireside.play import offline
from fireside.play.service.turns import TurnService
from fireside.store.database import alembic_config
from fireside.store.orm.transaction import transaction_scope

from tests.support.env import make_env
from tests.support.public_output import narration

NOW = "2026-12-08T08:00:00Z"
OWNER = PrincipalId("prn_brief_owner")
WORLD = "wld_brief"
MODULE = "mod_brief"
VERSION = "mvr_brief"
TITLE_PAGE = "ent_brief_title"
CONTENT = {
    "title": "Belfry",
    "seed": "A cracked bell.",
    "rules": "",
    "rule_snapshot_id": None,
    "source_world_id": None,
    "sources": [],
    "world_name": "Belfry",
    "world_description": "",
    "license_note": None,
    "entities": [],
    "file_tree": [],
}
#: The GM's last beat read the latest brief.
READ = GameId("gam_brief_read")
#: The Director replaced the brief after the GM's last beat had read its input.
UNREAD = GameId("gam_brief_unread")
FIRST, SECOND = "## Now\nRing the bell.", "## Now\nClimb the tower."


def _seat(game: GameId, name: str) -> SeatId:
    return SeatId(f"seat_{game}_{name.lower()}")


def _event(game: GameId, seq: int, kind: str, text: str, author: str | None) -> str:
    if author is None:
        visibility = {"kind": "gm_only", "seat_ids": [_seat(game, "GM")]}
        detail = {"mechanics": {"document": "director_brief"}}
    else:
        visibility = {"kind": "scene", "seat_ids": [_seat(game, "GM"), _seat(game, "Mara")]}
        detail = {}
    by = f"'{_seat(game, author)}'" if author else "NULL"
    return (
        f"('gev_{game}_{seq}', '{game}', {seq}, '{kind}', '{text}', '{json.dumps(visibility)}',"
        f" '{json.dumps(detail)}', '{NOW}', {by})"
    )


def _rows() -> str:
    """Two AI-GM tables whose GM sessions both stopped at sequence 3, written before the watermark existed."""
    history = {
        READ: [(1, "narration", "The bell tolls.", "GM"), (2, "note", FIRST, None), (3, "speech", "Listen.", "Mara")],
        UNREAD: [
            (1, "narration", "The bell tolls.", "GM"),
            (2, "note", FIRST, None),
            (3, "speech", "Listen.", "Mara"),
            (4, "note", SECOND, None),
        ],
    }
    games = ",\n".join(
        f"('{game}', '{MODULE}', '{VERSION}', 'Belfry', '', 'active', 'active', '{{}}', '{events[-1][2]}', '',"
        f" '{{\"director_seq\": {len(events)}}}', '[{{\"kind\": \"gm\"}}]', '{NOW}', '{NOW}')"
        for game, events in history.items()
    )
    seats = ",\n".join(
        f"('{_seat(game, 'GM')}', '{game}', 'gm', 'GM', '[]', '', '', '', 'ai', '', 0, '{NOW}', '{NOW}', NULL),\n"
        f"('{_seat(game, 'Mara')}', '{game}', 'player', 'Mara', '[]', '', '', '', 'human', 'Owner', 1, '{NOW}',"
        f" '{NOW}', '{OWNER}')"
        for game in history
    )
    events = ",\n".join(_event(game, *event) for game, rows in history.items() for event in rows)
    sessions = ",\n".join(f"('{_seat(game, 'GM')}', 'test:default', 3, '[]')" for game in history)
    return f"""
INSERT INTO principals (id, kind, created_at, display_name) VALUES ('{OWNER}', 'owner', '{NOW}', 'Owner');
INSERT INTO worlds (id, name, created_at, updated_at, rules, kind)
VALUES ('{WORLD}', 'Belfry', '{NOW}', '{NOW}', '', 'module');
INSERT INTO documents (id, container_id, name, doc_type, aliases_json, summary, attributes_json, body_markdown)
VALUES ('{TITLE_PAGE}', '{WORLD}', 'Title Page', 'text', '[]', '', '{{}}', 'A cracked bell.');
INSERT INTO modules (id, world_id, title, seed, revision, created_at, updated_at, front_page_id)
VALUES ('{MODULE}', '{WORLD}', 'Belfry', 'A cracked bell.', 1, '{NOW}', '{NOW}', '{TITLE_PAGE}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('{VERSION}', '{MODULE}', 1, 'v1', 'f', '{json.dumps(CONTENT)}', '{NOW}');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, scene_json, director_brief,
    gm_persona, channel_json, floor_queue_json, created_at, updated_at)
VALUES {games};
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, occupant_kind, occupant_name,
    sort_order, created_at, updated_at, occupant_principal_id)
VALUES {seats};
INSERT INTO game_events (id, game_id, seq, kind, text, visibility_json, detail_json, created_at, author_seat_id)
VALUES {events};
INSERT INTO seat_agent_sessions (seat_id, model_id, last_synced_seq, messages_json) VALUES {sessions};
"""


async def test_sessions_start_their_brief_watermark_at_their_horizon(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0013_floor_queue")
    with sqlite3.connect(path) as conn:
        conn.executescript(_rows())

    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # Before the watermark, a horizon never moved past a brief it had not delivered.
        sessions = conn.execute(
            "SELECT seat_id, last_synced_seq, brief_seq FROM seat_agent_sessions ORDER BY seat_id"
        ).fetchall()
        assert sessions == [(_seat(READ, "GM"), 3, 3), (_seat(UNREAD, "GM"), 3, 3)]

    env = await make_env(tmp_path)
    gateway = build_gateway(
        LlmConfig(model="test"),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    env.container.bind_instance(AgentHost, AgentHost(gateway, windows=await env.load(FiresideConversationStore)))
    TestProviderControl.reset()
    offline.install()
    try:
        turns = await env.load(TurnService)
        beats: dict[GameId, dict] = {}
        for game in (READ, UNREAD):
            replies = iter([json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Mara"]}})])

            def beat(messages, seed, game=game, replies=replies):
                content = messages[-1].content
                if content.startswith('{"beat"'):
                    beats[game] = json.loads(content)
                return next(replies, narration("The bell answers."))

            TestProviderControl.register_responder(Purpose.gm_turn, beat)
            async with env.read():
                await turns.run(game, _seat(game, "GM"))
        # The first beat after the upgrade receives only the brief its GM has not read, and no stage input repeats.
        assert "director_brief_update" not in beats[READ]
        assert beats[UNREAD]["director_brief_update"] == SECOND
        assert beats[READ]["events"] == beats[UNREAD]["events"] == []
        async with env.read() as repos:
            read, unread = [await repos.seat_turn_cursors.get(_seat(game, "GM")) for game in (READ, UNREAD)]
        assert read is not None and unread is not None
        assert (read.brief_seq, unread.brief_seq) == (3, 4)
    finally:
        TestProviderControl.reset()
        offline.install()
        await env.db.dispose()
