"""持久化作者创作会话和待审阅的世界观变更。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_world_authoring"
down_revision: str | None = "0003_story_themes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "authoring_sessions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    op.create_index("ix_authoring_sessions_world_id", "authoring_sessions", ["world_id"])
    op.create_table(
        "authoring_messages",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("authoring_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    op.create_index("ix_authoring_messages_session_id", "authoring_messages", ["session_id"])
    op.create_table(
        "authoring_proposals",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("authoring_sessions.id", ondelete="CASCADE")),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    op.create_index("ix_authoring_proposals_world_id", "authoring_proposals", ["world_id"])
    op.create_index("ix_authoring_proposals_session_id", "authoring_proposals", ["session_id"])


def downgrade() -> None:
    op.drop_table("authoring_proposals")
    op.drop_table("authoring_messages")
    op.drop_table("authoring_sessions")
