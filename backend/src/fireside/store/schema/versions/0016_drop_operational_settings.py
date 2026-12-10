"""Drop the retired DB-backed operational settings table.

YAML is the only operational configuration source. This deliberately discards saved provider defaults, agent
templates, loops and preferences instead of restoring or migrating them. Runtime and historical state, including
games, seats and their model_id values, is not touched. Sample installation records remain in sample_installs.
"""

from __future__ import annotations

from alembic import op

revision = "0016_drop_operational_settings"
down_revision = "0015_snapshot_document_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS settings")


def downgrade() -> None:
    raise NotImplementedError("Operational settings were intentionally discarded; restore a backup to recover them.")
