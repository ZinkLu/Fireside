"""fireside-store：SQLAlchemy 异步 ORM（实体、仓储）、会话上下文与事务、Alembic 迁移、本机文件适配器。

常用入口::

    from fireside_store import Database, SqlRepositories, transaction, transaction_scope

    db = Database(path); await db.migrate(); db.bind(bus=bus, clock=clock)
    repos = SqlRepositories(clock)

    @transaction
    async def handler(...): await some_use_case(repos, ...)
"""

from fireside_store.database import Database, MigrationReport
from fireside_store.orm.session import add_post_commit_hook, close_current_session, get_current_session, setup_db
from fireside_store.orm.transaction import transaction, transaction_scope
from fireside_store.repositories import SqlRepositories

__all__ = [
    "Database",
    "MigrationReport",
    "SqlRepositories",
    "add_post_commit_hook",
    "close_current_session",
    "get_current_session",
    "setup_db",
    "transaction",
    "transaction_scope",
]
