"""Move character seats into typed document metadata and retire module cast and seat goals.

`documents.meta_json` holds the typed metadata of the system-special document types. The seat of every seated
character is backfilled from `modules.cast_json` before the cast column and the seat goal column are dropped.
Frozen module versions keep their stored content and stay readable through backward-compatible deserialization.
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0007_typed_document_meta"
down_revision = "0006_shared_scene"
branch_labels = None
depends_on = None

# SQLite refuses to drop a column that a CHECK constraint mentions, and rebuilding the table in place would
# cascade into module_versions, authoring_sessions and sample_installs. The migration connection runs without
# foreign key enforcement, so copying into a new table and swapping it in leaves every child reference intact.
_MODULES_WITHOUT_CAST = """
CREATE TABLE modules_new (
    id TEXT NOT NULL,
    world_id TEXT NOT NULL,
    title TEXT NOT NULL,
    seed TEXT NOT NULL,
    revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_world_id TEXT,
    rules TEXT DEFAULT '' NOT NULL,
    sources_json TEXT DEFAULT '[]' NOT NULL,
    CONSTRAINT pk_modules PRIMARY KEY (id),
    CONSTRAINT ck_modules_revision CHECK (revision >= 1),
    CONSTRAINT ck_modules_title CHECK (length(trim(title)) > 0),
    CONSTRAINT uq_modules_world_id UNIQUE (world_id),
    CONSTRAINT fk_modules_world_id_worlds FOREIGN KEY(world_id) REFERENCES worlds (id)
)
"""


def upgrade() -> None:
    op.execute("ALTER TABLE documents ADD COLUMN meta_json TEXT")
    conn = op.get_bind()
    for world_id, cast_json in conn.execute(sa.text("SELECT world_id, cast_json FROM modules")).fetchall():
        for member in json.loads(cast_json or "[]"):
            entity_id = member.get("entity_id")
            if not entity_id:
                continue
            seat = member.get("role") if member.get("role") in ("player", "npc") else "player"
            conn.execute(
                sa.text(
                    "UPDATE documents SET meta_json = :meta WHERE id = :id AND container_id = :container"
                    " AND doc_type = 'character'"
                ),
                {
                    "meta": json.dumps({"seat": seat}, ensure_ascii=False, separators=(",", ":")),
                    "id": entity_id,
                    "container": world_id,
                },
            )
    op.execute(_MODULES_WITHOUT_CAST)
    op.execute(
        "INSERT INTO modules_new (id, world_id, title, seed, revision, created_at, updated_at, source_world_id,"
        " rules, sources_json) SELECT id, world_id, title, seed, revision, created_at, updated_at, source_world_id,"
        " rules, sources_json FROM modules"
    )
    op.execute("DROP TABLE modules")
    op.execute("ALTER TABLE modules_new RENAME TO modules")
    op.execute("ALTER TABLE seats DROP COLUMN goal")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the typed document metadata migration.")
