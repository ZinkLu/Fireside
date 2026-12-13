"""Track the input each agent session has received apart from its event horizon.

- `seat_agent_sessions.input_seq`: the last event the session's last turn received as input. Stage events another
  writer committed while that turn ran no longer hold the horizon back behind the turn's own events; they wait past
  this mark for the next turn.
- Existing sessions start at their horizon: until now a horizon never moved past stage input it had not delivered.
"""

from __future__ import annotations

from alembic import op

revision = "0017_session_input_seq"
down_revision = "0016_drop_operational_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE seat_agent_sessions ADD COLUMN input_seq INTEGER NOT NULL DEFAULT 0 "
        "CONSTRAINT ck_seat_agent_sessions_input_seq CHECK (input_seq >= 0)"
    )
    op.execute("UPDATE seat_agent_sessions SET input_seq = last_synced_seq")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the session input watermark.")
