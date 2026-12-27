"""Keep the metered cache reads with each completed agent run."""

from alembic import op

revision = "0019_trace_cache_reads"
down_revision = "0018_session_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE agent_traces ADD COLUMN tokens_cache_read INTEGER NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE agent_traces DROP COLUMN tokens_cache_read")
