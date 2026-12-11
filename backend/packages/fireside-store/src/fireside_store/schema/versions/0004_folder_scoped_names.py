"""Allow same-named documents across different folders by dropping container-wide name uniqueness."""

from __future__ import annotations

from alembic import op

revision = "0004_folder_scoped_names"
down_revision = "0003_loro_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX uq_document_name")
    op.execute("CREATE INDEX idx_document_container_name ON documents(container_id, name)")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the folder-scoped document name migration.")
