"""共享主题模板与各故事的独立主题快照。

Revision ID: 0003_story_themes
Revises: 0002_agent_profile_models
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

logger = logging.getLogger(__name__)
revision: str = "0003_story_themes"
down_revision: str | None = "0002_agent_profile_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "theme_templates",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("spec_json", sa.Text(), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(spec_json)", name="spec_json"),
    )
    op.create_table(
        "story_themes",
        sa.Column("channel_id", sa.Text(), sa.ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("template_id", sa.Text(), sa.ForeignKey("theme_templates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("spec_json", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(spec_json)", name="spec_json"),
        sa.CheckConstraint("source IN ('generated','template','custom')", name="source"),
        sa.CheckConstraint("revision >= 1", name="revision"),
    )


def downgrade() -> None:
    op.drop_table("story_themes")
    op.drop_table("theme_templates")
