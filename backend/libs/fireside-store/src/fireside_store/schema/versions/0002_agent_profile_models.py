"""Agent 档案的模型覆盖（D-057：模型由 Agent 配置，llm 层只管提供方与密钥）。

Revision ID: 0002_agent_profile_models
Revises: 0001_baseline
Create Date: 2026-10-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_agent_profile_models"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_profiles", sa.Column("model", sa.Text(), nullable=True))
    op.add_column("agent_profiles", sa.Column("key_act_model", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_profiles") as batch:
        batch.drop_column("key_act_model")
        batch.drop_column("model")
