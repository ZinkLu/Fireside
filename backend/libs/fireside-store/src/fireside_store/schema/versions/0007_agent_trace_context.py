"""Agent 调用记录新增上下文构建记录列（context_json）。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_agent_trace_context"
down_revision: str | None = "0006_publications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_traces", sa.Column("context_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_traces") as batch:
        batch.drop_column("context_json")
