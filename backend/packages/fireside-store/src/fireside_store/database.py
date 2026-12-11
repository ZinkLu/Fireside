"""SQLite database lifecycle, backup and validation."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fireside_kernel.clock import Clock
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ValidationError
from fireside_kernel.events import EventBus
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncEngine

from fireside_store.orm.engine import (
    PRAGMAS,
    create_engine_for,
    foreign_key_problems,
    install_sqlite_events,
    sqlite_url,
)
from fireside_store.orm.session import setup_db

logger = logging.getLogger(__name__)

BACKUPS_KEPT = 5
DISPOSE_TIMEOUT_S = 5.0


@dataclass
class MigrationReport:
    applied: list[str] = field(default_factory=list)
    backup: str | None = None


def alembic_config(path: str | Path) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(resources.files("fireside_store") / "schema"))
    cfg.set_main_option("sqlalchemy.url", sqlite_url(path, driver="pysqlite"))
    return cfg


class Database:
    """Own the database file and its asynchronous connection pool."""

    def __init__(self, path: str | Path, *, echo: bool = False, read_only: bool = False) -> None:
        self.path = Path(path).expanduser()
        self.read_only = read_only
        self.engine: AsyncEngine = create_engine_for(self.path, echo=echo, read_only=read_only)

    def bind(self, *, bus: EventBus | None = None, clock: Clock | None = None) -> Database:
        """Bind the database, event bus and clock to the active process."""
        setup_db(self.engine, bus=bus, clock=clock)
        return self

    async def dispose(self) -> None:
        """Close pooled connections within the shutdown deadline."""
        try:
            async with asyncio.timeout(DISPOSE_TIMEOUT_S):
                await self.engine.dispose()
        except TimeoutError:
            logger.warning("database %s did not close within %.0fs", self.path, DISPOSE_TIMEOUT_S)

    def _connect(self) -> sqlite3.Connection:
        if self.read_only:
            return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        for p in PRAGMAS:
            conn.execute(p)
        return conn

    def _current_revision(self) -> str | None:
        if self.read_only:
            with closing(self._connect()) as connection:
                exists = connection.execute("SELECT 1 FROM sqlite_schema WHERE name = 'alembic_version'").fetchone()
                row = connection.execute("SELECT version_num FROM alembic_version").fetchone() if exists else None
            return row[0] if row else None
        engine = create_engine(sqlite_url(self.path, driver="pysqlite"))
        try:
            with engine.connect() as conn:
                return MigrationContext.configure(conn).get_current_revision()
        finally:
            engine.dispose()

    def _head(self) -> str | None:
        return ScriptDirectory.from_config(alembic_config(self.path)).get_current_head()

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
        pending = self.pending()
        if not pending:
            logger.info("database schema up to date (%s)", self._current_revision())
            return report
        if existed:
            report.backup = str(self._pre_migration_backup_sync())
        engine = create_engine(sqlite_url(self.path, driver="pysqlite"))
        install_sqlite_events(engine, enforce_foreign_keys=False)
        # Apply all migrations in one write transaction so SQLite can roll back the schema and version together.
        token = write_transaction.set(True)
        try:
            with engine.begin() as conn:
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                problems = foreign_key_problems(conn)
                if problems:
                    raise ValidationError(
                        "Foreign key check failed. Migration rolled back.", {"problems": problems[:10]}
                    )
        finally:
            write_transaction.reset(token)
            engine.dispose()
        report.applied = pending
        logger.info("migrations applied: %s", pending)
        return report

    async def migrate(self) -> MigrationReport:
        return await asyncio.to_thread(self._migrate_sync)

    def _pre_migration_backup_sync(self) -> Path:
        """Retain the latest protective backup for the current revision."""
        current = self._current_revision() or "unknown"
        prefix = f"{self.path.name}.bak-pre-{current}-"
        backup = self._backup_sync(prefix=prefix)
        for old in self.path.parent.glob(prefix + "*"):
            if old != backup:
                logger.info("replacing stale pre-migration backup %s", old)
                old.unlink(missing_ok=True)
        return backup

    def _backup_sync(self, to: str | Path | None = None, *, prefix: str | None = None) -> Path:
        ts = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
        name_prefix = prefix if prefix is not None else f"{self.path.name}.bak-"
        target = Path(to) if to else self.path.parent / f"{name_prefix}{ts}"
        if target.resolve() == self.path.resolve():
            raise ValidationError("Backup destination must differ from the active database")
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
        if to is None and prefix is None:
            base = self.path
            rotated = [
                old
                for old in base.parent.glob(base.name + ".bak-*")
                if not old.name.startswith(base.name + ".bak-pre-")
            ]
            for old in sorted(rotated)[:-BACKUPS_KEPT]:
                logger.info("pruning old backup %s", old)
                old.unlink(missing_ok=True)
        return target

    async def backup(self, to: str | Path | None = None) -> Path:
        return await asyncio.to_thread(self._backup_sync, to)

    async def restore(self, source: str | Path) -> None:
        source = Path(source).expanduser().resolve()
        await asyncio.to_thread(self.validate_source, source)
        if source == self.path.resolve():
            raise ValidationError("Restore source must differ from the active database")
        await self.dispose()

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
        """Validate integrity and schema revision before restoring a backup."""
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise ValidationError("Backup database not found")
        try:
            with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as conn:
                problems = [row[0] for row in conn.execute("PRAGMA integrity_check") if row[0] != "ok"]
                problems.extend(f"foreign key: {tuple(row)}" for row in conn.execute("PRAGMA foreign_key_check"))
                row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if problems or row is None:
                raise ValidationError("Backup integrity check failed")
            script = ScriptDirectory.from_config(alembic_config(self.path))
            if script.get_revision(row[0]) is None:
                raise ValidationError("Unsupported backup revision")
        except ValidationError:
            raise
        except Exception as exc:  # noqa: BLE001 - Report an unavailable source database without exposing backup contents.
            raise ValidationError("Unreadable or unsupported database backup") from exc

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


__all__ = ["Database", "MigrationReport", "alembic_config"]
