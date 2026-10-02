"""基线：执行 ``schema/baseline/schema.sql``（表、索引、视图、FTS、触发器）。

Revision ID: 0001_baseline
Revises:
Create Date: 2026-10-02
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from importlib import resources

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _statements(sql: str) -> list[str]:
    """按语句切分（处理 CREATE TRIGGER … BEGIN … END; 块）。"""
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


def upgrade() -> None:
    sql = (resources.files("fireside_store.schema") / "baseline" / "schema.sql").read_text(encoding="utf-8")
    bind = op.get_bind()
    for stmt in _statements(sql):
        # 走驱动原样执行：触发器里的 "ERR:E_…:table" 不能被当成绑定参数
        bind.exec_driver_sql(stmt)


def downgrade() -> None:
    raise NotImplementedError("基线不可回退；从备份恢复")
