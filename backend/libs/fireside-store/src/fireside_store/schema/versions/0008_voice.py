"""声线与稿纸配音：media_voice_profiles / media_voice_lines（19-media.md §2.7 / §2.8）。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_voice"
down_revision: str | None = "0007_agent_trace_context"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "media_voice_profiles",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_key", sa.Text(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), sa.ForeignKey("entities.id", ondelete="CASCADE")),
        sa.Column("sample_asset_id", sa.Text(), sa.ForeignKey("media_assets.id", ondelete="SET NULL")),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
        sa.CheckConstraint("target_key = coalesce(entity_id, 'narrator')", name="target_key"),
    )
    op.create_index("uq_voice_profiles_target", "media_voice_profiles", ["world_id", "target_key"], unique=True)
    op.create_table(
        "media_voice_lines",
        sa.Column("event_id", sa.Text(), sa.ForeignKey("events.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel_id", sa.Text(), nullable=False),
        sa.Column("act_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("asset_id", sa.Text(), sa.ForeignKey("media_assets.id", ondelete="SET NULL")),
        sa.CheckConstraint("status IN ('idle','queued','running','failed')", name="status"),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    op.create_index("idx_voice_lines_channel", "media_voice_lines", ["channel_id", "status"])
    op.create_index("idx_voice_lines_act", "media_voice_lines", ["act_id"])


def downgrade() -> None:
    op.drop_table("media_voice_lines")
    op.drop_table("media_voice_profiles")
