"""创作会话固定引擎与模型；既有会话保留内置引擎。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_authoring_engine"
down_revision: str | None = "0008_voice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("authoring_sessions", sa.Column("loop", sa.Text(), nullable=False, server_default="pydantic_ai"))
    op.add_column("authoring_sessions", sa.Column("model", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("authoring_sessions", "model")
    op.drop_column("authoring_sessions", "loop")
