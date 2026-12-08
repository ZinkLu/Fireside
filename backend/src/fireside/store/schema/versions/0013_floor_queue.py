"""Replace the pending roll and the speaker list with one typed floor queue.

- `games.floor_queue_json` holds the floor actions in order. A game's pending roll comes first, then its queued
  speakers, and an active game's queue is closed by the `gm` sentinel. An ended game's queue is empty. The table
  checks this tail, so no writer can leave an active game without the GM at the end of its queue.
- `channel_json.paused_queue` seat IDs become speak actions; an ended game keeps none.
- A seat that already left the scene owes nothing: leaving now cancels a seat's queued and suspended actions, and
  the upgrade applies the same rule to a roll or a suspended turn that outlived its seat's exit.
- `channel_json.judged_seq` is dropped. A judgment is now due only when a seat speaks while others still wait, so
  the upgrade neither replays past judgments nor holds a queue that was mid-judgment.
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0013_floor_queue"
down_revision = "0012_module_front_page"
branch_labels = None
depends_on = None

_FLOOR_QUEUE_TAIL = (
    "CASE json_array_length(floor_queue_json) WHEN 0 THEN status = 'ended' "
    "ELSE status = 'active' AND json_extract(floor_queue_json, "
    "'$[' || (json_array_length(floor_queue_json) - 1) || '].kind') = 'gm' END"
)

# Each CHECK constraint stays on one line: SQLAlchemy reflects them line by line.
_GAMES = f"""
CREATE TABLE games_new (
    id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    module_version_id TEXT NOT NULL,
    title TEXT NOT NULL,
    rules TEXT NOT NULL,
    status TEXT NOT NULL,
    pace TEXT NOT NULL,
    scene_json TEXT NOT NULL DEFAULT '{{}}',
    director_brief TEXT NOT NULL DEFAULT '',
    gm_persona TEXT NOT NULL DEFAULT '',
    channel_json TEXT NOT NULL DEFAULT '{{}}',
    floor_queue_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    rule_snapshot_id TEXT,
    client_key TEXT,
    CONSTRAINT pk_games PRIMARY KEY (id),
    CONSTRAINT ck_games_status CHECK (status IN ('active','ended')),
    CONSTRAINT ck_games_pace CHECK (pace IN ('active','paused')),
    CONSTRAINT ck_games_floor_queue_json CHECK (json_valid(floor_queue_json)),
    CONSTRAINT ck_games_floor_queue_tail CHECK ({_FLOOR_QUEUE_TAIL}),
    CONSTRAINT ck_games_channel_json CHECK (json_valid(channel_json)),
    CONSTRAINT fk_games_module_version_id_module_versions
        FOREIGN KEY(module_version_id) REFERENCES module_versions (id),
    CONSTRAINT fk_games_rule_snapshot_id_rule_snapshots FOREIGN KEY(rule_snapshot_id) REFERENCES rule_snapshots (id)
)
"""


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _speak(seat_id: str) -> dict[str, object]:
    return {"kind": "speak", "seat_id": seat_id}


def _floor_queue(status: str, roll_json: str | None, speakers_json: str, present: set[str]) -> str:
    """The pending roll first, as it blocked the speakers, then the speakers, closed by the GM sentinel."""
    if status != "active":
        return "[]"
    queue: list[dict[str, object]] = []
    roll = json.loads(roll_json) if roll_json else None
    if roll and roll["seat_id"] in present:
        queue.append(
            {
                "kind": "roll",
                "seat_id": roll["seat_id"],
                "formula": roll["formula"],
                "reason": roll.get("reason", ""),
                "comparator": roll.get("comparator", ">="),
                "target": roll.get("target"),
                "basis": roll.get("basis", ""),
            }
        )
    queue.extend(_speak(seat_id) for seat_id in json.loads(speakers_json) if seat_id in present)
    queue.append({"kind": "gm"})
    return _dump(queue)


def _channel(status: str, channel_json: str, present: set[str]) -> str:
    channel = json.loads(channel_json)
    channel.pop("judged_seq", None)
    paused = [seat_id for seat_id in channel.pop("paused_queue", []) if seat_id in present]
    if status == "active" and paused:
        channel["paused_queue"] = [_speak(seat_id) for seat_id in paused]
    else:
        channel.pop("judge_reason", None)
    return _dump(channel)


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("ALTER TABLE games ADD COLUMN floor_queue_json TEXT")
    on_scene: dict[str, set[str]] = {}
    for game_id, seat_id in conn.execute(
        sa.text("SELECT game_id, id FROM seats WHERE role != 'gm' AND on_scene = 1")
    ).fetchall():
        on_scene.setdefault(game_id, set()).add(seat_id)
    rows = conn.execute(
        sa.text("SELECT id, status, pending_roll_json, pending_speakers_json, channel_json FROM games")
    ).fetchall()
    for game_id, status, roll_json, speakers_json, channel_json in rows:
        present = on_scene.get(game_id, set())
        conn.execute(
            sa.text("UPDATE games SET floor_queue_json = :queue, channel_json = :channel WHERE id = :id"),
            {
                "id": game_id,
                "queue": _floor_queue(status, roll_json, speakers_json, present),
                "channel": _channel(status, channel_json, present),
            },
        )

    conn.exec_driver_sql(_GAMES)
    conn.exec_driver_sql(
        "INSERT INTO games_new (id, module_id, module_version_id, title, rules, status, pace, scene_json,"
        " director_brief, gm_persona, channel_json, floor_queue_json, created_at, updated_at, rule_snapshot_id,"
        " client_key)"
        " SELECT id, module_id, module_version_id, title, rules, status, pace, scene_json, director_brief,"
        " gm_persona, channel_json, floor_queue_json, created_at, updated_at, rule_snapshot_id, client_key FROM games"
    )
    conn.exec_driver_sql("DROP TABLE games")
    conn.exec_driver_sql("ALTER TABLE games_new RENAME TO games")
    conn.exec_driver_sql("CREATE INDEX idx_games_module ON games (module_id)")
    conn.exec_driver_sql("CREATE UNIQUE INDEX uq_games_client_key ON games (client_key)")
    conn.exec_driver_sql("CREATE INDEX idx_games_recent ON games (updated_at, id)")
    conn.exec_driver_sql("CREATE INDEX idx_games_status_recent ON games (status, updated_at, id)")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the floor queue migration.")
