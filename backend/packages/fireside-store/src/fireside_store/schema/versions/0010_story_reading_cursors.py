"""Persist Story Table reading progress for each authenticated game viewer."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_story_reading_cursors"
down_revision = "0009_module_cover_ref"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "game_reading_cursors",
        sa.Column("game_id", sa.Text(), nullable=False),
        sa.Column("principal_id", sa.Text(), nullable=False),
        sa.Column("last_read_seq", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("last_read_seq >= 0", name="ck_game_reading_cursors_last_read_seq"),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["principal_id"], ["principals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("game_id", "principal_id"),
    )


def downgrade() -> None:
    op.drop_table("game_reading_cursors")
