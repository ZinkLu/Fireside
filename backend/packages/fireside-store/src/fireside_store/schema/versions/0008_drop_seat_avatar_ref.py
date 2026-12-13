"""Drop seats.avatar_ref now that table portraits project directly from frozen module documents."""

from __future__ import annotations

from alembic import op

revision = "0008_drop_seat_avatar_ref"
down_revision = "0007_typed_document_meta"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE seats DROP COLUMN avatar_ref")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the seat avatar removal migration.")
