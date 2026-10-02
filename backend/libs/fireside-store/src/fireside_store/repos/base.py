"""仓储实现的公共工具。"""

from __future__ import annotations

import sqlite3
from typing import Any

from fireside_kernel.clock import iso, parse_iso  # noqa: F401 - 供各仓储复用

from fireside_store.codec import jdump, jload  # noqa: F401


class SqliteRepo:
    def __init__(self, conn: sqlite3.Connection, uow: Any) -> None:
        self.conn = conn
        self.uow = uow

    def now(self) -> str:
        return iso(self.uow.clock.now())  # type: ignore[return-value]

    def one(self, sql: str, params: Any = ()) -> sqlite3.Row | None:
        return self.conn.execute(sql, params).fetchone()

    def all(self, sql: str, params: Any = ()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchall()

    def exec(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, params)


def placeholders(n: int) -> str:
    return ",".join("?" * n)
