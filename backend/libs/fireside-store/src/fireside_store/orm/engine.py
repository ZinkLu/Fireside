"""异步引擎（aiosqlite）与 SQLite 的连接约定（14-store.md §4.1）。

- 每个连接：WAL、``foreign_keys=ON``、``busy_timeout``、``recursive_triggers=ON``……（与旧实现相同）；
- 事务由我们自己发 ``BEGIN``：驱动的隐式事务关掉（``isolation_level=None``），在引擎的 ``begin`` 事件里
  写事务发 ``BEGIN IMMEDIATE``（一开始就拿写锁）；读路径**不开事务**（逐语句自动提交，每条查询都看到最新已提交
  的数据——等价于 Postgres 的 READ COMMITTED）。读路径若也发 ``BEGIN``，WAL 下首条 SELECT 就会钉住快照，
  长寿命的任务（广播器、推演、连推）在会话结束前都看不到别的任务提交的数据。
  写意图来自 ``fireside_kernel.context.write_transaction``（``@transaction`` 设置）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from fireside_kernel.context import write_transaction
from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine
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
    """``sqlite3.Connection`` / aiosqlite 的同步适配连接里本模块用到的部分。"""

    isolation_level: str | None

    def cursor(self) -> _DbapiCursor: ...


def _on_connect(dbapi_connection: _SqliteDbapiConnection, _record: object) -> None:
    dbapi_connection.isolation_level = None  # 事务由 _on_begin 显式开启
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
    """同步与异步引擎共用（迁移用同步引擎）。"""
    event.listen(sync_engine, "connect", _on_connect)
    event.listen(sync_engine, "begin", _on_begin)


def create_engine_for(path: str | Path, *, echo: bool = False) -> AsyncEngine:
    Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(sqlite_url(path), echo=echo, pool_pre_ping=False)
    install_sqlite_events(engine.sync_engine)
    logger.info("async engine created for %s", path)
    return engine


__all__ = ["PRAGMAS", "create_engine_for", "install_sqlite_events", "sqlite_url"]
