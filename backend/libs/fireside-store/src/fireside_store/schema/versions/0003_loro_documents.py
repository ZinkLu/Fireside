"""Migrate collaborative document bodies from Yjs to Loro snapshots + incremental delta log."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from fireside_docs.domain.collaboration import initial_body_state

revision = "0003_loro_documents"
down_revision = "0002_world_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE documents ADD COLUMN body_loro BLOB NOT NULL DEFAULT X''")
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, body_markdown, source_snapshot_id, overridden FROM documents")).fetchall()
    for doc_id, body_markdown, source_snapshot_id, overridden in rows:
        if source_snapshot_id is not None and not overridden:
            continue
        conn.execute(
            sa.text("UPDATE documents SET body_loro = :blob WHERE id = :id"),
            {"id": doc_id, "blob": initial_body_state(body_markdown or "")},
        )
    op.execute("ALTER TABLE documents DROP COLUMN body_yjs")
    op.execute(
        "CREATE TABLE document_body_updates ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, "
        "entity_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE, "
        "update_blob BLOB NOT NULL)"
    )
    op.execute("CREATE INDEX idx_document_body_updates_entity ON document_body_updates(entity_id, id)")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the Loro document migration.")
