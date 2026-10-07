"""独立本地作品与固定版本。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_publications"
down_revision: str | None = "0005_authoring_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "works",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("kind IN ('module','script')", name="kind"),
    )
    op.create_table(
        "work_versions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("work_id", sa.Text(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.UniqueConstraint("work_id", "number"),
        sa.UniqueConstraint("work_id", "fingerprint"),
        sa.CheckConstraint("status IN ('published','withdrawn')", name="status"),
        sa.CheckConstraint("number >= 1", name="number"),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )


def downgrade() -> None:
    op.drop_table("work_versions")
    op.drop_table("works")
