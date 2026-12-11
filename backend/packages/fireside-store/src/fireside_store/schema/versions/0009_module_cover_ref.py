"""Add optional cover_ref column to modules."""

from __future__ import annotations

from alembic import op

revision = "0009_module_cover_ref"
down_revision = "0008_drop_seat_avatar_ref"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE modules ADD COLUMN cover_ref TEXT")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the module cover migration.")
