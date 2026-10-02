"""Alembic 环境（14-store.md §4.8）。只用同步 sqlite3 驱动跑迁移；连接由 ``Database.migrate`` 经
``config.attributes["connection"]`` 传入（程序化调用），命令行 ``alembic`` 直接用 ``sqlalchemy.url``。"""

from __future__ import annotations

import logging

from alembic import context
from sqlalchemy import create_engine

import fireside_store.entities  # noqa: F401 - 导入即登记全部实体到 Base.metadata
from fireside_store.orm.base import Base
from fireside_store.orm.engine import install_sqlite_events, sqlite_url

logger = logging.getLogger("fireside_store.alembic")
config = context.config
target_metadata = Base.metadata


def _include_object(obj: object, name: str | None, type_: str, reflected: bool, compare_to: object) -> bool:
    # FTS 虚表及其影子表、旧迁移器的记录表不归 ORM 管
    if type_ == "table" and name and ("_fts" in name or name == "schema_migrations"):
        return False
    return True


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=_include_object,
            render_as_batch=True,  # SQLite 改表走批量重建
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    db = context.get_x_argument(as_dictionary=True).get("db")
    url = sqlite_url(db, driver="pysqlite") if db else (config.get_main_option("sqlalchemy.url") or "")
    engine = create_engine(url)
    install_sqlite_events(engine)
    with engine.connect() as conn:
        context.configure(
            connection=conn, target_metadata=target_metadata, include_object=_include_object, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported; run against a database")
run_migrations_online()
