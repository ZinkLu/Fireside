"""The play harness migration converges populated pre-migration games without changing what anyone could see."""

from __future__ import annotations

import json
import sqlite3

from alembic import command
from fireside_agents.host import AgentHost
from fireside_agents.service.conversations import FiresideConversationStore
from fireside_llm.config import LlmConfig
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_models.ids import EntityId, GameId, PrincipalId, SeatId
from fireside_models.play import Step
from fireside_play.service.director import DirectorService
from fireside_play.service.games import GameService
from fireside_store.database import alembic_config
from fireside_store.orm.transaction import transaction_scope

from tests.support.env import make_env

NOW = "2026-12-03T08:00:00Z"
LATER = "2026-12-03T09:00:00Z"
OWNER = PrincipalId("prn_harness_owner")
WORLD = "wld_harness"
MODULE = "mod_harness"
VERSION = "mvr_harness"
PLAYING = GameId("gam_harness_playing")
PAUSED = GameId("gam_harness_paused")
FREE = GameId("gam_harness_free")
GM = SeatId("seat_harness_gm")
MARA = SeatId("seat_harness_mara")
QUINN = SeatId("seat_harness_quinn")
OREN = SeatId("seat_harness_oren")
PAUSED_GM = SeatId("seat_harness_paused_gm")
FREE_GM = SeatId("seat_harness_free_gm")
MARA_DOC = EntityId("ent_harness_mara")
OREN_DOC = EntityId("ent_harness_oren")
CLOCK_DOC = EntityId("ent_harness_clock")


def _doc(entity_id: str, name: str, attributes: dict[str, object], seat: str | None = None) -> dict[str, object]:
    return {
        "id": entity_id,
        "container_id": WORLD,
        "name": name,
        "doc_type": "character" if seat else "item",
        "aliases": [],
        "summary": "",
        "avatar_ref": None,
        "attributes": attributes,
        "body_markdown": f"{name}.",
        "source": None,
        "meta": {"seat": seat} if seat else None,
    }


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
    "entities": [
        _doc(MARA_DOC, "Mara", {"hp": 10, "class": "Ranger"}, "player"),
        _doc(OREN_DOC, "Oren", {"hp": 8}, "player"),
        _doc(CLOCK_DOC, "Bell Clock", {"hour": 11}),
    ],
    "file_tree": [
        {"id": doc, "kind": "file", "name": "", "parent_id": None} for doc in (MARA_DOC, OREN_DOC, CLOCK_DOC)
    ],
}


def _vis(kind: str, *seats: str) -> str:
    return json.dumps({"kind": kind, "seat_ids": list(seats)})


EVERYONE = _vis("scene", GM, MARA, QUINN, OREN)

LEGACY_ROWS = f"""
INSERT INTO principals (id, kind, created_at, display_name) VALUES ('{OWNER}', 'owner', '{NOW}', 'Owner');
INSERT INTO worlds (id, name, created_at, updated_at, rules, kind)
VALUES ('{WORLD}', 'Belfry', '{NOW}', '{NOW}', '', 'module');
INSERT INTO modules (id, world_id, title, seed, revision, created_at, updated_at)
VALUES ('{MODULE}', '{WORLD}', 'Belfry', 'A cracked bell.', 1, '{NOW}', '{NOW}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('{VERSION}', '{MODULE}', 1, 'v1', 'f', '{json.dumps(CONTENT)}', '{NOW}');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, scene_json, "plan",
    pending_speakers_json, created_at, updated_at)
VALUES
    ('{PLAYING}', '{MODULE}', '{VERSION}', 'Belfry', '', 'active', 'turns', '{{"title":"Belfry","time":""}}',
     'Old plan: the bell hides a key.', '["{MARA}"]', '{NOW}', '{LATER}'),
    ('{PAUSED}', '{MODULE}', '{VERSION}', 'Paused', '', 'active', 'paused', '{{}}', '', '[]', '{NOW}', '{NOW}'),
    ('{FREE}', '{MODULE}', '{VERSION}', 'Free', '', 'active', 'free', '{{}}', '', '[]', '{NOW}', '{NOW}');
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, occupant_kind, occupant_name,
    on_scene, sort_order, created_at, updated_at, entity_id, occupant_principal_id)
VALUES
    ('{GM}', '{PLAYING}', 'gm', 'GM', '[]', '', '', 'GM scratch', 'ai', '', 1, 0, '{NOW}', '{NOW}', NULL, NULL),
    ('{MARA}', '{PLAYING}', 'player', 'Mara', '[]', '', 'Mara.', '', 'ai', '', 1, 1, '{NOW}', '{NOW}',
     '{MARA_DOC}', NULL),
    ('{QUINN}', '{PLAYING}', 'player', 'Quinn', '[]', '', '', '', 'ai', '', 1, 2, '{NOW}', '{NOW}', NULL, NULL),
    ('{OREN}', '{PLAYING}', 'player', 'Oren', '[]', '', 'Oren.', '', 'human', 'Owner', 1, 3, '{NOW}', '{NOW}',
     '{OREN_DOC}', '{OWNER}'),
    ('{PAUSED_GM}', '{PAUSED}', 'gm', 'GM', '[]', '', '', '', 'ai', '', 1, 0, '{NOW}', '{NOW}', NULL, NULL),
    ('{FREE_GM}', '{FREE}', 'gm', 'GM', '[]', '', '', '', 'ai', '', 1, 0, '{NOW}', '{NOW}', NULL, NULL);
INSERT INTO game_events (id, game_id, seq, kind, text, visibility_json, detail_json, created_at, author_seat_id)
VALUES
    ('gev_harness_1', '{PLAYING}', 1, 'narration', 'The bell tolls.', '{EVERYONE}', '{{}}', '{NOW}', '{GM}'),
    ('gev_harness_2', '{PLAYING}', 2, 'reveal', 'The bell is cracked.', '{_vis("seats", GM, MARA)}',
     '{{"knowledge_title":"Crack","shared":["{MARA}"]}}', '{NOW}', '{GM}'),
    ('gev_harness_3', '{PLAYING}', 3, 'speech', 'Something is wrong with it.', '{EVERYONE}', '{{}}', '{NOW}',
     '{MARA}'),
    ('gev_harness_4', '{PLAYING}', 4, 'note', 'Old plan: the bell hides a key.', '{_vis("gm_only", GM)}',
     '{{"mechanics":{{"document":"plan"}}}}', '{NOW}', '{GM}'),
    ('gev_harness_free_1', '{FREE}', 1, 'narration', 'Free table.', '{_vis("scene", FREE_GM)}', '{{}}', '{NOW}',
     '{FREE_GM}');
INSERT INTO game_knowledge (id, game_id, seat_id, title, source, text, created_at, updated_at)
VALUES
    ('gkn_harness_self', '{PLAYING}', '{MARA}', 'Mara', 'self', 'Mara.', '{NOW}', '{NOW}'),
    ('gkn_harness_seen', '{PLAYING}', '{MARA}', 'Crack', 'revealed', 'The bell is cracked.', '{NOW}', '{NOW}'),
    ('gkn_harness_orphan', '{PLAYING}', '{OREN}', 'Key', 'revealed', 'A key under the mat.', '{NOW}', '{NOW}'),
    ('gkn_harness_later', '{PLAYING}', '{MARA}', 'Rope', 'revealed', 'The rope is frayed.', '{LATER}', '{LATER}');
INSERT INTO game_state (game_id, seat_key, "key", value, updated_at)
VALUES
    ('{PLAYING}', '', 'alarm', '"ringing"', '{NOW}'),
    ('{PLAYING}', '{MARA}', 'hp', '7', '{NOW}'),
    ('{PLAYING}', '{QUINN}', 'hp', '3', '{NOW}');
INSERT INTO seat_agent_sessions (seat_id, model_id, last_synced_seq, messages_json)
VALUES ('{GM}', 'test:default', 4, '[]'), ('{MARA}', 'test:default', 3, '[]');
INSERT INTO game_reading_cursors (game_id, principal_id, last_read_seq, updated_at)
VALUES ('{PLAYING}', '{OWNER}', 3, '{NOW}');
"""


async def test_play_harness_migration_converges_populated_games(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0010_story_reading_cursors")
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_ROWS)

    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'game_knowledge'").fetchone()
        games = {r["id"]: r for r in conn.execute("SELECT * FROM games")}
        assert {g: (r["pace"], r["director_brief"], r["gm_persona"]) for g, r in games.items()} == {
            PLAYING: ("active", "Old plan: the bell hides a key.", ""),
            PAUSED: ("paused", "", ""),
            FREE: ("active", "", ""),
        }
        # Existing history counts as seen by the Director; a game without events starts fresh. No judgment is
        # owed either: the floor queue marks the one turn the judge must rule on, and none was in flight.
        assert json.loads(games[PLAYING]["channel_json"]) == {"director_seq": 6}
        assert json.loads(games[FREE]["channel_json"]) == {"director_seq": 1}
        assert json.loads(games[PAUSED]["channel_json"]) == {}
        # The queued speaker keeps the floor, ahead of the GM sentinel that closes every active queue.
        assert {g: json.loads(r["floor_queue_json"]) for g, r in games.items()} == {
            PLAYING: [{"kind": "speak", "seat_id": MARA}, {"kind": "gm"}],
            PAUSED: [{"kind": "gm"}],
            FREE: [{"kind": "gm"}],
        }
        # Nothing cascaded away while the tables were rebuilt.
        assert conn.execute("SELECT count(*) FROM seats").fetchone()[0] == 6
        cursors = conn.execute("SELECT game_id, principal_id, last_read_seq FROM game_reading_cursors").fetchall()
        assert [tuple(r) for r in cursors] == [(PLAYING, OWNER, 3)]
        sessions = conn.execute("SELECT seat_id, last_synced_seq FROM seat_agent_sessions ORDER BY seat_id").fetchall()
        assert [tuple(r) for r in sessions] == [(GM, 4), (MARA, 3)]
        # A revealed entry without its reveal event gets one, private to the recipient and the GM.
        events = conn.execute(
            "SELECT seq, kind, text, visibility_json, detail_json, author_seat_id FROM game_events"
            " WHERE game_id = ? ORDER BY seq",
            (PLAYING,),
        ).fetchall()
        assert [(r["seq"], r["kind"], r["text"]) for r in events] == [
            (1, "narration", "The bell tolls."),
            (2, "reveal", "The bell is cracked."),
            (3, "speech", "Something is wrong with it."),
            (4, "note", "Old plan: the bell hides a key."),
            (5, "reveal", "A key under the mat."),
            (6, "reveal", "The rope is frayed."),
        ]
        assert [json.loads(r["visibility_json"]) for r in events[4:]] == [
            {"kind": "seats", "seat_ids": [GM, OREN]},
            {"kind": "seats", "seat_ids": [GM, MARA]},
        ]
        assert [json.loads(r["detail_json"]) for r in events[4:]] == [
            {"knowledge_title": "Key", "shared": [OREN]},
            {"knowledge_title": "Rope", "shared": [MARA]},
        ]
        assert {r["author_seat_id"] for r in events[4:]} == {GM}
        # Seat rows move to the character document; a seat without one keeps its seat key.
        state = conn.execute('SELECT doc_key, "key", value FROM game_state ORDER BY doc_key, "key"').fetchall()
        assert [tuple(r) for r in state] == [("", "alarm", '"ringing"'), (MARA_DOC, "hp", "7"), (QUINN, "hp", "3")]

    env = await make_env(tmp_path)
    gateway = build_gateway(
        LlmConfig(model="test"),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    env.container.bind_instance(AgentHost, AgentHost(gateway, windows=await env.load(FiresideConversationStore)))
    try:
        games = await env.load(GameService)
        director = await env.load(DirectorService)
        async with env.read() as repos:
            seats = {s.id: s for s in await repos.seats.for_game(PLAYING)}
            owner = await games.view(PLAYING, None, OWNER)
            oren = await games.view(PLAYING, seats[OREN], OWNER)
            mara_view = await games.view(PLAYING, seats[MARA])
            assert owner.gm is not None and owner.gm.director_brief == "Old plan: the bell hides a key."
            assert owner.gm.notes == "GM scratch"
            live = {d.name: {i.key: i.value for i in d.state} for d in owner.gm.seats}
            assert live["Mara"] == {"hp": 7, "class": "Ranger"}
            assert live["Quinn"] == {"hp": 3}
            # The shared alarm stays stored under no document, which no view of the table reads any more.
            assert owner.gm.documents == ()
            assert "alarm" not in owner.model_dump_json()
            # Audiences recorded before the migration still hold.
            oren_reveals = await repos.game_events.visible(PLAYING, OREN, kinds=("reveal",))
            mara_reveals = await repos.game_events.visible(PLAYING, MARA, kinds=("reveal",))
            assert [e.text for e in oren_reveals] == ["A key under the mat."]
            assert [e.text for e in mara_reveals] == ["The bell is cracked.", "The rope is frayed."]
            assert oren.me is not None and {i.key: i.value for i in oren.me.state} == {"hp": 8}
            assert mara_view.gm is None
            assert (oren.last_read_seq, oren.unread_count) == (3, 0)
            # The table resumes where it stopped, without replayed judgments or a Director backlog.
            assert await games.next_step(PLAYING) == Step(kind="seat", seat_id=MARA)
            assert await games.next_step(PAUSED) == Step()
            assert await director.due(PLAYING) is None
            assert await director.due(FREE) is None
    finally:
        await env.db.dispose()
