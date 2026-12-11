"""Create the Fireside v2 SQLite schema and integrity constraints."""

import sqlite3
from importlib import resources

from alembic import op

revision = "0001_v2_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    source = resources.files("fireside_store.schema").joinpath("baseline", "schema.sql").read_text(encoding="utf-8")
    connection = op.get_bind()
    statement = ""
    for line in source.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            connection.exec_driver_sql(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete statement in the baseline schema")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the baseline.")
