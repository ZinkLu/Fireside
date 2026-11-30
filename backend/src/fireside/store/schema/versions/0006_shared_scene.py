"""Merge split scene groups into one shared scene and keep only scene presence on seats.

Each game keeps the scene of its active group. Every seat that belonged to any group is on scene; a seat
without a group stays away. Events keep the audience recorded in their visibility, and the stale group
name in older visibility records is ignored when they are read.
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0006_shared_scene"
down_revision = "0005_game_pagination"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE games ADD COLUMN scene_json TEXT NOT NULL DEFAULT '{}'")
    conn = op.get_bind()
    for game_id, group, scenes in conn.execute(sa.text("SELECT id, scene_group, scenes FROM games")).fetchall():
        scene = json.loads(scenes).get(group, {})
        conn.execute(
            sa.text("UPDATE games SET scene_json = :scene WHERE id = :id"),
            {"id": game_id, "scene": json.dumps(scene, ensure_ascii=False, separators=(",", ":"))},
        )
    op.execute("ALTER TABLE games DROP COLUMN scenes")
    op.execute("ALTER TABLE games DROP COLUMN scene_group")
    op.execute("ALTER TABLE seats ADD COLUMN on_scene BOOLEAN NOT NULL DEFAULT 1")
    op.execute("UPDATE seats SET on_scene = scene_group IS NOT NULL")
    op.execute("ALTER TABLE seats DROP COLUMN scene_group")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the shared scene migration.")
