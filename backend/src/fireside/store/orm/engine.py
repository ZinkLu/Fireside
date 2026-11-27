"""Runtime and migration SQLite engine configuration."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from fireside_kernel.context import write_transaction
from sqlalchemy import event
from sqlalchemy.engine import URL, Connection, Engine
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

logger = logging.getLogger(__name__)

PRAGMAS: tuple[str, ...] = (
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 5000",
    "PRAGMA temp_store = MEMORY",
    "PRAGMA recursive_triggers = ON",
)


def sqlite_url(path: str | Path, *, driver: str = "aiosqlite") -> str:
    return f"sqlite+{driver}:///{Path(path).expanduser()}"


class _DbapiCursor(Protocol):
    def execute(self, operation: str, /) -> object: ...
    def close(self) -> object: ...


class _SqliteDbapiConnection(Protocol):
    """Minimal interface shared by SQLite connection adapters."""

    isolation_level: str | None

    def cursor(self) -> _DbapiCursor: ...


def _on_connect(dbapi_connection: _SqliteDbapiConnection, _record: object) -> None:
    dbapi_connection.isolation_level = None  # _on_begin explicitly starts the transaction.
    cursor = dbapi_connection.cursor()
    try:
        for pragma in PRAGMAS:
            cursor.execute(pragma)
    finally:
        cursor.close()


def _on_begin(conn: Connection) -> None:
    if write_transaction.get():
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def install_sqlite_events(sync_engine: Engine) -> None:
    """Configure foreign keys, transaction boundaries and busy handling."""
    event.listen(sync_engine, "connect", _on_connect)
    event.listen(sync_engine, "begin", _on_begin)


def foreign_key_problems(conn: Connection) -> list[tuple[object, ...]]:
    return [tuple(row) for row in conn.exec_driver_sql("PRAGMA foreign_key_check")]


def create_engine_for(path: str | Path, *, echo: bool = False, read_only: bool = False) -> AsyncEngine:
    if read_only:
        url = URL.create(
            "sqlite+aiosqlite", database=Path(path).expanduser().resolve().as_uri(), query={"mode": "ro", "uri": "true"}
        )
        return create_async_engine(url, echo=echo)
    Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(sqlite_url(path), echo=echo, pool_pre_ping=False)
    install_sqlite_events(engine.sync_engine)
    logger.info("async engine created for %s", path)
    return engine


__all__ = [
    "PRAGMAS",
    "create_engine_for",
    "foreign_key_problems",
    "install_sqlite_events",
    "sqlite_url",
]
