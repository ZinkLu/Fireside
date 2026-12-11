"""Pin public world editions and track copy-on-write document references."""

from alembic import op

revision = "0002_world_sources"
down_revision = "0001_v2_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE world_snapshots (id TEXT PRIMARY KEY, edition_json TEXT NOT NULL)")
    op.execute(
        "CREATE TABLE world_snapshot_documents (snapshot_id TEXT NOT NULL REFERENCES world_snapshots(id), "
        "document_id TEXT NOT NULL, document_json TEXT NOT NULL, PRIMARY KEY(snapshot_id, document_id))"
    )
    op.execute("ALTER TABLE modules ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]'")
    op.execute("ALTER TABLE documents ADD COLUMN source_snapshot_id TEXT REFERENCES world_snapshots(id)")
    op.execute("ALTER TABLE documents ADD COLUMN source_document_id TEXT")
    op.execute("ALTER TABLE documents ADD COLUMN overridden BOOLEAN NOT NULL DEFAULT 0")
    op.execute(
        "CREATE UNIQUE INDEX uq_world_reference ON documents(container_id, source_snapshot_id, source_document_id) "
        "WHERE source_snapshot_id IS NOT NULL"
    )


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the world source migration.")
