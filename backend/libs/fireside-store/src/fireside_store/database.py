"""数据库句柄（14-store.md §4.1 / §4.8 / §4.12）：异步引擎 + Alembic 迁移 + 备份 / 恢复 / 体检 / 清缓存。

- 运行期走异步引擎（aiosqlite），由 ``setup_db`` 交给会话上下文；
- 迁移、备份、体检是维护操作：用同步 sqlite3 在线程里跑（``asyncio.to_thread``），不占事件循环；
- 旧库（由旧迁移器建、带 ``schema_migrations`` 表）第一次遇到 Alembic 时：先用旧迁移器补齐到 0070，再 ``stamp`` 基线。
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ValidationError
from fireside_kernel.events import EventBus
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncEngine

from fireside_store.orm.engine import PRAGMAS, create_engine_for, install_sqlite_events, sqlite_url
from fireside_store.orm.session import setup_db

logger = logging.getLogger(__name__)

CACHE_TABLES: tuple[str, ...] = ("distill_cache", "monologue_cache", "embedding_cache", "derived_cache")
BACKUPS_KEPT = 5
BASELINE = "0001_baseline"


@dataclass
class MigrationReport:
    applied: list[str] = field(default_factory=list)
    backup: str | None = None
    stamped_legacy: bool = False


def alembic_config(path: str | Path) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(resources.files("fireside_store") / "schema"))
    cfg.set_main_option("sqlalchemy.url", sqlite_url(path, driver="pysqlite"))
    return cfg


class Database:
    """单文件 SQLite（WAL）。测试用 ``tmp_path`` 下的文件，不用内存库（异步多连接下内存库不可靠）。"""

    def __init__(self, path: str | Path, *, echo: bool = False) -> None:
        self.path = Path(path).expanduser()
        self.engine: AsyncEngine = create_engine_for(self.path, echo=echo)

    def bind(self, *, bus: EventBus | None = None, clock: Clock | None = None) -> Database:
        """把本库设为进程的当前库（会话上下文、事件总线、时钟）。"""
        setup_db(self.engine, bus=bus, clock=clock)
        return self

    async def dispose(self) -> None:
        await self.engine.dispose()

    # ------------------------------------------------------------ 同步连接（维护操作）
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        for p in PRAGMAS:
            conn.execute(p)
        return conn

    # ------------------------------------------------------------ 迁移
    def _current_revision(self) -> str | None:
        engine = create_engine(sqlite_url(self.path, driver="pysqlite"))
        try:
            with engine.connect() as conn:
                return MigrationContext.configure(conn).get_current_revision()
        finally:
            engine.dispose()

    def _head(self) -> str | None:
        return ScriptDirectory.from_config(alembic_config(self.path)).get_current_head()

    def _has_legacy_schema(self) -> bool:
        if not self.path.exists():
            return False
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def pending(self) -> list[str]:
        head = self._head()
        current = self._current_revision() if self.path.exists() else None
        if current == head:
            return []
        script = ScriptDirectory.from_config(alembic_config(self.path))
        revs = [r.revision for r in script.iterate_revisions(head, current)]
        return list(reversed(revs))

    def _migrate_sync(self) -> MigrationReport:
        report = MigrationReport()
        existed = self.path.exists() and self.path.stat().st_size > 0
        cfg = alembic_config(self.path)
        if self._has_legacy_schema() and self._current_revision() is None:
            from fireside_store.legacy_migrations import upgrade_legacy

            report.backup = str(self._backup_sync())
            upgrade_legacy(self.path)
            command.stamp(cfg, BASELINE)
            report.stamped_legacy = True
            logger.warning("legacy database detected; upgraded with the old runner and stamped %s", BASELINE)
        pending = self.pending()
        if not pending:
            logger.info("database schema up to date (%s)", self._current_revision())
            return report
        if existed and report.backup is None:
            report.backup = str(self._backup_sync())
        engine = create_engine(sqlite_url(self.path, driver="pysqlite"))
        install_sqlite_events(engine)
        try:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
        finally:
            engine.dispose()
        report.applied = pending
        logger.info("migrations applied: %s", pending)
        return report

    async def migrate(self) -> MigrationReport:
        return await asyncio.to_thread(self._migrate_sync)

    # ------------------------------------------------------------ 维护
    def _backup_sync(self, to: str | Path | None = None) -> Path:
        ts = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
        target = Path(to) if to else Path(f"{self.path}.bak-{ts}")
        if target.resolve() == self.path.resolve():
            raise ValidationError("备份文件不能是当前数据库")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".database-backup-", delete=False) as handle:
            temporary = Path(handle.name)
        temporary.unlink()  # SQLite VACUUM INTO requires a missing or empty destination.
        conn = self._connect()
        try:
            conn.execute("VACUUM INTO ?", (str(temporary),))
            os.replace(temporary, target)
        finally:
            conn.close()
            temporary.unlink(missing_ok=True)
        logger.info("database backed up to %s", target)
        if to is None:
            base = self.path
            for old in sorted(base.parent.glob(base.name + ".bak-*"))[:-BACKUPS_KEPT]:
                logger.info("pruning old backup %s", old)
                old.unlink(missing_ok=True)
        return target

    async def backup(self, to: str | Path | None = None) -> Path:
        return await asyncio.to_thread(self._backup_sync, to)

    async def restore(self, source: str | Path) -> None:
        source = Path(source).expanduser().resolve()
        await asyncio.to_thread(self.validate_source, source)
        if source == self.path.resolve():
            raise ValidationError("恢复文件不能是当前数据库")
        await self.engine.dispose()

        def _restore() -> None:
            if self.path.exists():
                self._backup_sync()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=".restore-", delete=False) as handle:
                temporary = Path(handle.name)
            try:
                shutil.copyfile(source, temporary)
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
            for suffix in ("-wal", "-shm"):
                Path(str(self.path) + suffix).unlink(missing_ok=True)

        await asyncio.to_thread(_restore)
        logger.info("database restored from %s", source)

    def validate_source(self, source: str | Path) -> None:
        """只读验证源库；任何无效文件都在修改当前库之前拒绝。"""
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise ValidationError("备份数据库不存在")
        try:
            with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as conn:
                problems = [row[0] for row in conn.execute("PRAGMA integrity_check") if row[0] != "ok"]
                problems.extend(f"foreign key: {tuple(row)}" for row in conn.execute("PRAGMA foreign_key_check"))
                row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if problems or row is None:
                raise ValidationError("备份数据库完整性检查未通过")
            script = ScriptDirectory.from_config(alembic_config(self.path))
            if script.get_revision(row[0]) is None:
                raise ValidationError("备份数据库版本不受支持")
        except ValidationError:
            raise
        except Exception as exc:  # noqa: BLE001 - 不回显备份内容，只报告源库不可用
            raise ValidationError("无法读取备份数据库，或其版本不受支持") from exc

    def _integrity_sync(self) -> list[str]:
        conn = self._connect()
        try:
            problems = [r[0] for r in conn.execute("PRAGMA integrity_check") if r[0] != "ok"]
            problems += [f"foreign key: {tuple(r)}" for r in conn.execute("PRAGMA foreign_key_check")]
        finally:
            conn.close()
        if problems:
            logger.warning("integrity check found %d problem(s)", len(problems))
        return problems

    async def integrity_check(self) -> list[str]:
        return await asyncio.to_thread(self._integrity_sync)

    def _clear_caches_sync(self) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            for t in CACHE_TABLES:
                conn.execute(f"DELETE FROM {t}")  # noqa: S608 - 表名来自常量
            conn.execute("COMMIT")
        finally:
            conn.close()
        logger.info("derived caches cleared: %s", CACHE_TABLES)

    async def clear_caches(self) -> None:
        await asyncio.to_thread(self._clear_caches_sync)

    async def checkpoint(self) -> None:
        def _cp() -> None:
            conn = self._connect()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()

        await asyncio.to_thread(_cp)

    async def writable(self) -> bool:
        def _probe() -> bool:
            try:
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute("ROLLBACK")
                finally:
                    conn.close()
                return True
            except sqlite3.Error:
                logger.warning("database %s is not writable", self.path, exc_info=True)
                return False

        return await asyncio.to_thread(_probe)


__all__ = ["BASELINE", "CACHE_TABLES", "Database", "MigrationReport", "alembic_config"]
