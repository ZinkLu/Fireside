"""Track the Director briefs each agent session has received apart from its event horizon.

- `seat_agent_sessions.brief_seq`: Director briefs up to this sequence number have reached the session. A brief
  written while a GM beat is in flight no longer holds the horizon back; it waits here for the next beat.
- Existing sessions start at their horizon: until now a horizon never moved past a brief it had not delivered.
"""

from __future__ import annotations

from alembic import op

revision = "0014_session_brief_seq"
down_revision = "0013_floor_queue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE seat_agent_sessions ADD COLUMN brief_seq INTEGER NOT NULL DEFAULT 0 "
        "CONSTRAINT ck_seat_agent_sessions_brief_seq CHECK (brief_seq >= 0)"
    )
    op.execute("UPDATE seat_agent_sessions SET brief_seq = last_synced_seq")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the session brief watermark.")
