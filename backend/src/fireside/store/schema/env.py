"""Run Alembic on the connection that owns the migration transaction."""

from __future__ import annotations

import logging

from alembic import context
from fireside_kernel.context import write_transaction
from sqlalchemy import create_engine

import fireside.store.entities  # noqa: F401 - Importing registers all entities in Base.metadata.
from fireside.store.orm.base import Base
from fireside.store.orm.engine import foreign_key_problems, install_sqlite_events, sqlite_url

logger = logging.getLogger("fireside.store.alembic")
config = context.config
target_metadata = Base.metadata


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite schema changes use Alembic batch table reconstruction.
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    db = context.get_x_argument(as_dictionary=True).get("db")
    url = sqlite_url(db, driver="pysqlite") if db else (config.get_main_option("sqlalchemy.url") or "")
    engine = create_engine(url)
    install_sqlite_events(engine, enforce_foreign_keys=False)
    token = write_transaction.set(True)
    try:
        with engine.begin() as conn:
            context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
            with context.begin_transaction():
                context.run_migrations()
            problems = foreign_key_problems(conn)
            if problems:
                raise RuntimeError(f"migration foreign_key_check failed: {problems[:10]}")
    finally:
        write_transaction.reset(token)
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported; run against a database")
run_migrations_online()
