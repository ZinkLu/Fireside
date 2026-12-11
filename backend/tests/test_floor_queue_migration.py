"""The floor queue migration converges populated games: the pending roll and the speakers become one typed queue."""

from __future__ import annotations

import json
import sqlite3

import pytest
from alembic import command
from fireside_models.ids import GameId, PrincipalId, SeatId
from fireside_models.play import ChannelState, GmAction, RollAction, SpeakAction, Step
from fireside_play.service.games import GameService
from fireside_play.service.table import TableService
from fireside_store.database import alembic_config

from tests.support.env import make_env

NOW = "2026-12-07T08:00:00Z"
OWNER = PrincipalId("prn_floor_owner")
WORLD = "wld_floor"
MODULE = "mod_floor"
VERSION = "mvr_floor"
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

#: A human owes a roll while two speakers wait behind it.
ROLLING = GameId("gam_floor_rolling")
#: The channel judge suspended the queue, the table was then paused, and one suspended seat has since left.
JUDGED = GameId("gam_floor_judged")
#: The seat that owed the roll has left the scene.
GONE = GameId("gam_floor_gone")
#: Nothing was pending.
IDLE = GameId("gam_floor_idle")
#: The game is over but its channel still records a suspended queue.
ENDED = GameId("gam_floor_ended")
GAMES = (ROLLING, JUDGED, GONE, IDLE, ENDED)


def _seat(game: GameId, name: str) -> SeatId:
    return SeatId(f"seat_{game.removeprefix('gam_')}_{name.lower()}")


#: Seat name, role, controller and scene presence for every game.
CAST = (("GM", "gm", "ai", 1), ("Mara", "player", "human", 1), ("Quinn", "player", "ai", 1), ("Oren", "npc", "ai", 0))
PENDING_ROLL = {"seat_id": _seat(ROLLING, "Mara"), "formula": "1d20+3", "reason": "Climb", "target": 12}
ABANDONED_ROLL = {
    "seat_id": _seat(GONE, "Oren"),
    "formula": "2d6",
    "reason": "Slip away",
    "target": 9,
    "comparator": "<=",
    "basis": "DEX 14 (+2)",
}
#: Each game's state before the migration: status, pace, pending roll, pending speakers and channel.
LEGACY: dict[GameId, tuple[str, str, dict[str, object] | None, list[str], dict[str, object]]] = {
    ROLLING: (
        "active",
        "active",
        PENDING_ROLL,
        [_seat(ROLLING, "Quinn"), _seat(ROLLING, "Mara")],
        {"judged_seq": 2, "paused_queue": [], "judge_reason": "", "director_seq": 2},
    ),
    JUDGED: (
        "active",
        "paused",
        None,
        [],
        {
            "judged_seq": 2,
            "paused_queue": [_seat(JUDGED, "Quinn"), _seat(JUDGED, "Oren")],
            "judge_reason": "Mara draws steel.",
            "director_seq": 1,
        },
    ),
    GONE: ("active", "active", ABANDONED_ROLL, [], {}),
    IDLE: ("active", "active", None, [], {"judged_seq": 2, "director_seq": 2}),
    ENDED: (
        "ended",
        "active",
        None,
        [],
        {"judged_seq": 2, "paused_queue": [_seat(ENDED, "Quinn")], "judge_reason": "Stale.", "director_seq": 2},
    ),
}


def _vis(game: GameId) -> str:
    return json.dumps({"kind": "scene", "seat_ids": [_seat(game, name) for name, *_ in CAST[:3]]})


def _base_rows() -> str:
    """Rows written while the play harness had not shipped; later migrations carry them to the floor queue's base."""
    games = ",\n".join(
        f"('{game}', '{MODULE}', '{VERSION}', '{game}', '', 'active', 'turns', '{{}}', '', '[]', '{NOW}', '{NOW}')"
        for game in GAMES
    )
    seats = ",\n".join(
        f"('{_seat(game, name)}', '{game}', '{role}', '{name}', '[]', '', '', '', '{controller}',"
        f" '{'Owner' if controller == 'human' else ''}', {on_scene}, {order}, '{NOW}', '{NOW}', NULL,"
        f" {repr(str(OWNER)) if controller == 'human' else 'NULL'})"
        for game in GAMES
        for order, (name, role, controller, on_scene) in enumerate(CAST)
    )
    events = ",\n".join(
        f"('gev_{game}_{seq}', '{game}', {seq}, '{kind}', '{text}', '{_vis(game)}', '{{}}', '{NOW}',"
        f" '{_seat(game, author)}')"
        for game in GAMES
        for seq, (kind, text, author) in enumerate(
            (("narration", "The bell tolls.", "GM"), ("speech", "Something is wrong with it.", "Quinn")), start=1
        )
    )
    return f"""
INSERT INTO principals (id, kind, created_at, display_name) VALUES ('{OWNER}', 'owner', '{NOW}', 'Owner');
INSERT INTO worlds (id, name, created_at, updated_at, rules, kind)
VALUES ('{WORLD}', 'Belfry', '{NOW}', '{NOW}', '', 'module');
INSERT INTO modules (id, world_id, title, seed, revision, created_at, updated_at)
VALUES ('{MODULE}', '{WORLD}', 'Belfry', 'A cracked bell.', 1, '{NOW}', '{NOW}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('{VERSION}', '{MODULE}', 1, 'v1', 'f', '{json.dumps(CONTENT)}', '{NOW}');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, scene_json, "plan",
    pending_speakers_json, created_at, updated_at)
VALUES {games};
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, occupant_kind, occupant_name,
    on_scene, sort_order, created_at, updated_at, entity_id, occupant_principal_id)
VALUES {seats};
INSERT INTO game_events (id, game_id, seq, kind, text, visibility_json, detail_json, created_at, author_seat_id)
VALUES {events};
INSERT INTO game_state (game_id, seat_key, "key", value, updated_at) VALUES ('{ROLLING}', '', 'alarm', '"ringing"', '{NOW}');
INSERT INTO seat_agent_sessions (seat_id, model_id, last_synced_seq, messages_json)
VALUES ('{_seat(ROLLING, "GM")}', 'test:default', 2, '[]');
INSERT INTO game_reading_cursors (game_id, principal_id, last_read_seq, updated_at)
VALUES ('{ROLLING}', '{OWNER}', 1, '{NOW}');
"""


CHILD_TABLES = ("seats", "game_events", "game_state", "seat_agent_sessions", "game_reading_cursors")


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in CHILD_TABLES}


async def test_floor_queue_migration_converges_populated_games(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0010_story_reading_cursors")
    with sqlite3.connect(path) as conn:
        conn.executescript(_base_rows())
    command.upgrade(alembic_config(path), "0012_module_front_page")
    with sqlite3.connect(path) as conn:
        for game, (status, pace, roll, speakers, channel) in LEGACY.items():
            conn.execute(
                "UPDATE games SET status = ?, pace = ?, pending_roll_json = ?, pending_speakers_json = ?,"
                " channel_json = ? WHERE id = ?",
                (status, pace, json.dumps(roll) if roll else None, json.dumps(speakers), json.dumps(channel), game),
            )
        before = _counts(conn)
        assert before["seats"] == len(GAMES) * len(CAST) and before["game_events"] == len(GAMES) * 2

    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # Nothing cascaded away while the games table was rebuilt.
        assert _counts(conn) == before
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(games)")}
        assert "floor_queue_json" in columns and not {"pending_roll_json", "pending_speakers_json"} & columns
        games = {row["id"]: row for row in conn.execute("SELECT * FROM games")}
        gm = {"kind": "gm"}
        assert {game: json.loads(row["floor_queue_json"]) for game, row in games.items()} == {
            # The roll blocked the speakers before, so it leads them; fields it never stored take their defaults.
            ROLLING: [
                {"kind": "roll", **PENDING_ROLL, "comparator": ">=", "basis": ""},
                {"kind": "speak", "seat_id": _seat(ROLLING, "Quinn")},
                {"kind": "speak", "seat_id": _seat(ROLLING, "Mara")},
                gm,
            ],
            JUDGED: [gm],
            # The roller already left the scene, and leaving cancels what a seat owed.
            GONE: [gm],
            IDLE: [gm],
            ENDED: [],
        }
        assert {game: json.loads(row["channel_json"]) for game, row in games.items()} == {
            ROLLING: {"director_seq": 2},
            # The suspended queue is typed, without the seat that left; the reason stays with it.
            JUDGED: {
                "paused_queue": [{"kind": "speak", "seat_id": _seat(JUDGED, "Quinn")}],
                "judge_reason": "Mara draws steel.",
                "director_seq": 1,
            },
            GONE: {},
            IDLE: {"director_seq": 2},
            ENDED: {"director_seq": 2},
        }
        assert {game: (row["status"], row["pace"]) for game, row in games.items()} == {
            game: (status, pace) for game, (status, pace, *_) in LEGACY.items()
        }
        # The table itself now refuses a queue that does not end with the GM, and any queue on an ended game.
        for queue, game in (("[]", IDLE), ('[{"kind":"speak","seat_id":"s"}]', IDLE), ('[{"kind":"gm"}]', ENDED)):
            with pytest.raises(sqlite3.IntegrityError, match="ck_games_floor_queue_tail"):
                conn.execute("UPDATE games SET floor_queue_json = ? WHERE id = ?", (queue, game))

    env = await make_env(tmp_path)
    try:
        games_service = await env.load(GameService)
        tables = await env.load(TableService)
        mara, quinn = _seat(ROLLING, "Mara"), _seat(ROLLING, "Quinn")
        async with env.read() as repos:
            seats = {seat.id: seat for seat in await repos.seats.for_game(ROLLING)}
            rolling = await games_service.game(ROLLING)
            assert rolling.floor_queue == (
                RollAction(seat_id=mara, formula="1d20+3", reason="Climb", target=12),
                SpeakAction(seat_id=quinn),
                SpeakAction(seat_id=mara),
                GmAction(),
            )
            assert rolling.channel == ChannelState(director_seq=2)
            # The table shows the same floor as before the upgrade, and the human still owes the roll.
            view = await games_service.view(ROLLING, seats[mara], OWNER)
            assert view.pending_roll is not None
            assert (view.pending_roll.seat_id, view.pending_roll.formula, view.pending_roll.target) == (
                mara,
                "1d20+3",
                12,
            )
            assert view.pending_speakers == (quinn, mara)
            assert await games_service.next_step(ROLLING) == Step()
            judged = await games_service.game(JUDGED)
            assert (judged.floor_queue, judged.channel.judge_reason) == ((GmAction(),), "Mara draws steel.")
            assert judged.channel.paused_queue == (SpeakAction(seat_id=_seat(JUDGED, "Quinn")),)
            # A paused table stays quiet; an idle one and one whose roller left go straight to their AI GM.
            assert await games_service.next_step(JUDGED) == Step()
            for game in (GONE, IDLE):
                assert (await games_service.game(game)).floor_queue == (GmAction(),)
                assert await games_service.next_step(game) == Step(kind="gm", seat_id=_seat(game, "GM"))
            ended = await games_service.game(ENDED)
            assert (ended.floor_queue, ended.channel) == ((), ChannelState(director_seq=2))
            assert await games_service.next_step(ENDED) == Step()
        # Play resumes on the migrated queue: the roll is fulfilled, then the first queued speaker holds the floor.
        async with env.write():
            rolled = await tables.roll(ROLLING, mara)
            await tables.set_pace(JUDGED, "active")
        async with env.read():
            assert rolled.kind == "roll" and rolled.detail.roll is not None and rolled.detail.roll.target == 12
            assert await games_service.next_step(ROLLING) == Step(kind="seat", seat_id=quinn)
            # The resumed table answers the interruption first: its AI GM holds the floor with the queue parked.
            assert await games_service.next_step(JUDGED) == Step(kind="gm", seat_id=_seat(JUDGED, "GM"))
        async with env.write():
            resumed = await tables.call_on(JUDGED, [_seat(JUDGED, "Quinn")])
        assert resumed.floor_queue == (SpeakAction(seat_id=_seat(JUDGED, "Quinn")), GmAction())
        assert resumed.channel == ChannelState(director_seq=1)
    finally:
        await env.db.dispose()
