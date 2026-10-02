"""SQLite 连接、PRAGMA、迁移、备份、完整性检查、缓存清理（14-store.md §4.1 / §4.8 / §4.12）。"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

logger = logging.getLogger(__name__)

_PRAGMAS = (
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 5000",
    "PRAGMA temp_store = MEMORY",
    "PRAGMA recursive_triggers = ON",
)

CACHE_TABLES = ("distill_cache", "monologue_cache", "embedding_cache", "derived_cache")
BACKUPS_KEPT = 5


@dataclass
class MigrationReport:
    applied: list[str] = field(default_factory=list)
    backup: str | None = None


class Database:
    """单文件 SQLite（WAL）。``path=':memory:'`` 时使用共享内存库（测试）。

    写事务串行：进程内一把写锁（``write_lock``），写 UoW 在 ``BEGIN IMMEDIATE`` 前获取。
    """

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self.write_lock = threading.RLock()
        self._memory_keepalive: sqlite3.Connection | None = None
        if self.path == ":memory:":
            # 每个 Database 实例一个独立的共享内存库
            self.path = f"file:fireside-mem-{id(self)}?mode=memory&cache=shared"
            self._memory_keepalive = self.connect()
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

    @property
    def is_memory(self) -> bool:
        return self._memory_keepalive is not None

    def connect(self, *, readonly: bool = False) -> sqlite3.Connection:
        uri = self.path.startswith("file:")
        conn = sqlite3.connect(self.path, uri=uri, check_same_thread=False, isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        for p in _PRAGMAS:
            if self.is_memory and "journal_mode" in p:
                continue
            conn.execute(p)
        if readonly:
            conn.execute("PRAGMA query_only = ON")
        return conn

    # ------------------------------------------------------------ 迁移
    @staticmethod
    def available_migrations() -> list[tuple[int, str, str]]:
        pkg = resources.files("fireside_store") / "migrations"
        out = []
        for entry in pkg.iterdir():
            name = entry.name
            if name.endswith(".sql") and name[:4].isdigit():
                out.append((int(name[:4]), name, entry.read_text(encoding="utf-8")))
        return sorted(out)

    def applied_versions(self, conn: sqlite3.Connection) -> set[int]:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        return {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}

    def pending_migrations(self) -> list[str]:
        conn = self.connect()
        try:
            applied = self.applied_versions(conn)
            return [name for v, name, _ in self.available_migrations() if v not in applied]
        finally:
            conn.close()

    def migrate(self) -> MigrationReport:
        """只应用缺失版本；幂等。存在旧库且有待应用版本时先备份（AC-STO-01）。"""
        report = MigrationReport()
        with self.write_lock:
            conn = self.connect()
            try:
                applied = self.applied_versions(conn)
                pending = [(v, n, sql) for v, n, sql in self.available_migrations() if v not in applied]
                if not pending:
                    logger.info("database schema up to date (%d migration(s) applied)", len(applied))
                    return report
                if applied and not self.is_memory:
                    report.backup = str(self.backup())
                # 表重建类迁移（SQLite 改不了 CHECK）需要外键关闭：DROP TABLE 的隐式删除不能级联。
                # 外键开关在事务内无效，所以在事务外关；每个迁移提交前跑 foreign_key_check 兜底。
                conn.execute("PRAGMA foreign_keys = OFF")
                for version, name, sql in pending:
                    logger.info("applying migration %s", name)
                    try:
                        conn.execute("BEGIN IMMEDIATE")
                        for stmt in _split_sql(sql):
                            conn.execute(stmt)
                        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                        if violations:
                            raise sqlite3.IntegrityError(
                                f"migration {name} left {len(violations)} foreign key violation(s): "
                                f"{[tuple(v) for v in violations[:5]]}"
                            )
                        conn.execute(
                            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                            (version, name, _now()),
                        )
                        conn.execute("COMMIT")
                    except Exception:
                        conn.execute("ROLLBACK")
                        logger.exception("migration %s failed; database left at previous version", name)
                        raise
                    report.applied.append(name)
            finally:
                conn.close()
        logger.info("migrations applied: %s", report.applied)
        return report

    # ------------------------------------------------------------ 维护
    def backup(self, to: str | Path | None = None) -> Path:
        if self.is_memory:
            raise RuntimeError("cannot back up an in-memory database")
        ts = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        target = Path(to) if to else Path(f"{self.path}.bak-{ts}")
        if target.exists():
            target.unlink()
        conn = self.connect()
        try:
            conn.execute("VACUUM INTO ?", (str(target),))
        finally:
            conn.close()
        logger.info("database backed up to %s", target)
        if to is None:
            self._prune_backups()
        return target

    def _prune_backups(self) -> None:
        base = Path(self.path)
        backups = sorted(base.parent.glob(base.name + ".bak-*"))
        for old in backups[:-BACKUPS_KEPT]:
            logger.info("pruning old backup %s", old)
            old.unlink(missing_ok=True)

    def restore(self, source: str | Path) -> None:
        if self.is_memory:
            raise RuntimeError("cannot restore an in-memory database")
        with self.write_lock:
            self.backup()
            shutil.copyfile(source, self.path)
            for suffix in ("-wal", "-shm"):
                Path(self.path + suffix).unlink(missing_ok=True)
        logger.info("database restored from %s", source)

    def integrity_check(self) -> list[str]:
        conn = self.connect()
        try:
            problems = [r[0] for r in conn.execute("PRAGMA integrity_check") if r[0] != "ok"]
            problems += [f"foreign key: {tuple(r)}" for r in conn.execute("PRAGMA foreign_key_check")]
        finally:
            conn.close()
        if problems:
            logger.warning("integrity check found %d problem(s)", len(problems))
        return problems

    def clear_caches(self) -> None:
        with self.write_lock:
            conn = self.connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                for t in CACHE_TABLES:
                    conn.execute(f"DELETE FROM {t}")  # noqa: S608 - 表名来自常量
                conn.execute("COMMIT")
            finally:
                conn.close()
        logger.info("derived caches cleared: %s", CACHE_TABLES)

    def checkpoint(self) -> None:
        if self.is_memory:
            return
        conn = self.connect()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()

    def writable(self) -> bool:
        try:
            with self.write_lock:
                conn = self.connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute("ROLLBACK")
                finally:
                    conn.close()
            return True
        except sqlite3.Error:
            logger.exception("database is not writable")
            return False


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _split_sql(sql: str) -> list[str]:
    """按语句切分（处理 CREATE TRIGGER … BEGIN … END; 块）。"""
    out: list[str] = []
    buf: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") and not buf:
            continue
        buf.append(line)
        candidate = "\n".join(buf).strip()
        if candidate.endswith(";") and sqlite3.complete_statement(candidate):
            out.append(candidate)
            buf = []
    tail = "\n".join(buf).strip()
    if tail and not all(line.strip().startswith("--") for line in buf if line.strip()):
        out.append(tail)
    return out
