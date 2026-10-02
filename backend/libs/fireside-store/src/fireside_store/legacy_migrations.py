"""旧迁移器（Alembic 之前）：只用于把旧库补齐到 0070，然后由 ``Database.migrate`` stamp 成 Alembic 基线。

新的 schema 变化一律写 Alembic 修订（``fireside_store/schema/versions``），不要再往 ``migrations/`` 加文件。
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from fireside_store.orm.engine import PRAGMAS

logger = logging.getLogger(__name__)


def _statements(sql: str) -> list[str]:
    out: list[str] = []
    buf: list[str] = []
    for line in sql.splitlines():
        if line.strip().startswith("--") and not buf:
            continue
        buf.append(line)
        candidate = "\n".join(buf).strip()
        if candidate.endswith(";") and sqlite3.complete_statement(candidate):
            out.append(candidate)
            buf = []
    return out


def available() -> list[tuple[int, str, str]]:
    pkg = resources.files("fireside_store") / "migrations"
    out = []
    for entry in pkg.iterdir():
        if entry.name.endswith(".sql") and entry.name[:4].isdigit():
            out.append((int(entry.name[:4]), entry.name, entry.read_text(encoding="utf-8")))
    return sorted(out)


def upgrade_legacy(path: str | Path) -> list[str]:
    """把旧库补齐到最后一个旧迁移；返回本次应用的文件名。外键在事务外关闭（表重建需要）。"""
    conn = sqlite3.connect(path, isolation_level=None, timeout=5.0)
    applied: list[str] = []
    try:
        for p in PRAGMAS:
            conn.execute(p)
        conn.execute("PRAGMA foreign_keys = OFF")
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for version, name, sql in available():
            if version in done:
                continue
            logger.info("applying legacy migration %s", name)
            conn.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _statements(sql):
                    conn.execute(stmt)
                bad = conn.execute("PRAGMA foreign_key_check").fetchall()
                if bad:
                    raise sqlite3.IntegrityError(f"legacy migration {name} left {len(bad)} foreign key violation(s)")
                conn.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, datetime.now(UTC).isoformat()),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                logger.exception("legacy migration %s failed", name)
                raise
            applied.append(name)
    finally:
        conn.close()
    return applied


__all__ = ["available", "upgrade_legacy"]
