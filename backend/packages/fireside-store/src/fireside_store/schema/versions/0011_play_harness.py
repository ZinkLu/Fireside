"""Converge the play harness data: one turn-based pace, document-keyed runtime state, no knowledge copies.

- `games.pace` keeps `paused`; the former `free` and `turns` paces both become `active`.
- `games.plan` becomes the Director-owned `director_brief`; `gm_persona` and the channel bookkeeping are added.
  Existing games mark their current history as already judged and already seen by the Director, so the
  upgrade does not replay judgments or schedule a backlog of Director runs.
- `game_state` is keyed by document instead of seat: shared rows keep the empty key and seat rows move to the
  seat's character document. A seat without a document keeps its seat ID as the key, so no value is lost.
- `game_knowledge` is dropped. Character self-knowledge duplicated the seat's own document. Every revealed entry
  already has its reveal event; an entry without one gets a backfilled private reveal event first.
"""

from __future__ import annotations

import json
from collections import defaultdict

import sqlalchemy as sa
from alembic import op

revision = "0011_play_harness"
down_revision = "0010_story_reading_cursors"
branch_labels = None
depends_on = None

_GAMES = """
CREATE TABLE games_new (
    id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    module_version_id TEXT NOT NULL,
    title TEXT NOT NULL,
    rules TEXT NOT NULL,
    status TEXT NOT NULL,
    pace TEXT NOT NULL,
    scene_json TEXT NOT NULL DEFAULT '{}',
    director_brief TEXT NOT NULL DEFAULT '',
    gm_persona TEXT NOT NULL DEFAULT '',
    channel_json TEXT NOT NULL DEFAULT '{}',
    pending_speakers_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    pending_roll_json TEXT,
    rule_snapshot_id TEXT,
    client_key TEXT,
    CONSTRAINT pk_games PRIMARY KEY (id),
    CONSTRAINT ck_games_status CHECK (status IN ('active','ended')),
    CONSTRAINT ck_games_pace CHECK (pace IN ('active','paused')),
    CONSTRAINT ck_games_pending_speakers_json CHECK (json_valid(pending_speakers_json)),
    CONSTRAINT ck_games_channel_json CHECK (json_valid(channel_json)),
    CONSTRAINT ck_games_pending_roll_json CHECK (pending_roll_json IS NULL OR json_valid(pending_roll_json)),
    CONSTRAINT fk_games_module_version_id_module_versions
        FOREIGN KEY(module_version_id) REFERENCES module_versions (id),
    CONSTRAINT fk_games_rule_snapshot_id_rule_snapshots FOREIGN KEY(rule_snapshot_id) REFERENCES rule_snapshots (id)
)
"""

_GAME_STATE = """
CREATE TABLE game_state_new (
    game_id TEXT NOT NULL,
    doc_key TEXT NOT NULL,
    "key" TEXT NOT NULL,
    value TEXT,
    updated_at TEXT NOT NULL,
    CONSTRAINT pk_game_state PRIMARY KEY (game_id, doc_key, "key"),
    CONSTRAINT fk_game_state_game_id_games FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE
)
"""


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _backfill_reveals(conn: sa.Connection) -> None:
    """Give every revealed knowledge entry a reveal event before the copies are dropped."""
    gms = dict(conn.execute(sa.text("SELECT game_id, id FROM seats WHERE role = 'gm'")).fetchall())
    reveals: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
    for game_id, text, visibility in conn.execute(
        sa.text("SELECT game_id, text, visibility_json FROM game_events WHERE kind = 'reveal'")
    ).fetchall():
        reveals[game_id].append((text, set(json.loads(visibility).get("seat_ids", []))))
    rows = conn.execute(
        sa.text(
            "SELECT id, game_id, seat_id, title, text, created_at FROM game_knowledge "
            "WHERE source = 'revealed' ORDER BY game_id, created_at, id"
        )
    ).fetchall()
    for entry_id, game_id, seat_id, title, text, created_at in rows:
        if any(text == known and seat_id in readers for known, readers in reveals[game_id]):
            continue
        gm = gms.get(game_id)
        readers = [i for i in (gm, seat_id) if i]
        seq = conn.execute(
            sa.text("SELECT COALESCE(MAX(seq), 0) + 1 FROM game_events WHERE game_id = :game"), {"game": game_id}
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO game_events (id, game_id, seq, kind, text, visibility_json, detail_json, created_at,"
                " author_seat_id) VALUES (:id, :game, :seq, 'reveal', :text, :visibility, :detail, :created, :gm)"
            ),
            {
                "id": "gev_" + entry_id.removeprefix("gkn_"),
                "game": game_id,
                "seq": seq,
                "text": text,
                "visibility": _dump({"kind": "seats", "seat_ids": readers}),
                "detail": _dump({"knowledge_title": title, "shared": [seat_id]}),
                "created": created_at,
                "gm": gm,
            },
        )
        reveals[game_id].append((text, set(readers)))


def _channels(conn: sa.Connection) -> dict[str, str]:
    """Mark existing history as already judged and already seen by the Director."""
    last = dict(conn.execute(sa.text("SELECT game_id, MAX(seq) FROM game_events GROUP BY game_id")).fetchall())
    return {game_id: _dump({"judged_seq": seq, "director_seq": seq}) for game_id, seq in last.items()}


def upgrade() -> None:
    conn = op.get_bind()
    _backfill_reveals(conn)
    channels = _channels(conn)

    conn.exec_driver_sql(_GAMES)
    conn.exec_driver_sql(
        "INSERT INTO games_new (id, module_id, module_version_id, title, rules, status, pace, scene_json,"
        " director_brief, gm_persona, channel_json, pending_speakers_json, created_at, updated_at,"
        " pending_roll_json, rule_snapshot_id, client_key)"
        " SELECT id, module_id, module_version_id, title, rules, status,"
        " CASE pace WHEN 'paused' THEN 'paused' ELSE 'active' END, scene_json, \"plan\", '', '{}',"
        " pending_speakers_json, created_at, updated_at, pending_roll_json, rule_snapshot_id, client_key FROM games"
    )
    for game_id, channel in channels.items():
        conn.execute(
            sa.text("UPDATE games_new SET channel_json = :channel WHERE id = :id"), {"id": game_id, "channel": channel}
        )
    conn.exec_driver_sql("DROP TABLE games")
    conn.exec_driver_sql("ALTER TABLE games_new RENAME TO games")
    conn.exec_driver_sql("CREATE INDEX idx_games_module ON games (module_id)")
    conn.exec_driver_sql("CREATE UNIQUE INDEX uq_games_client_key ON games (client_key)")
    conn.exec_driver_sql("CREATE INDEX idx_games_recent ON games (updated_at, id)")
    conn.exec_driver_sql("CREATE INDEX idx_games_status_recent ON games (status, updated_at, id)")

    conn.exec_driver_sql(_GAME_STATE)
    conn.exec_driver_sql(
        'INSERT INTO game_state_new (game_id, doc_key, "key", value, updated_at)'
        " SELECT state.game_id,"
        " CASE WHEN state.seat_key = '' THEN '' ELSE COALESCE(seats.entity_id, state.seat_key) END,"
        ' state."key", state.value, state.updated_at'
        " FROM game_state AS state LEFT JOIN seats ON seats.id = state.seat_key AND seats.game_id = state.game_id"
        " WHERE true ORDER BY state.updated_at"
        ' ON CONFLICT (game_id, doc_key, "key") DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at'
    )
    conn.exec_driver_sql("DROP TABLE game_state")
    conn.exec_driver_sql("ALTER TABLE game_state_new RENAME TO game_state")

    conn.exec_driver_sql("DROP TABLE game_knowledge")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the play harness migration.")
