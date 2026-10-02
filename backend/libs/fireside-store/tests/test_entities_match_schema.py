"""ORM 实体与 SQL 迁移（0001 + 0040 + 0070）建出的最终 schema 完全一致。

用旧迁移器建一个全新的库，再用 Alembic 的 ``compare_metadata`` 对比 ``Base.metadata``（含列类型与 server_default）。
只过滤下面几类**已知、与 schema 本身无关**的差异，每一类都写明理由；其余差异一律算失败。
"""

import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Integer, UniqueConstraint, create_engine, inspect

import fireside_store.entities  # noqa: F401 - 注册全部实体
import asyncio

from fireside_store.database import Database
from fireside_store.orm.base import Base

#: 不由 ORM 管理的表：FTS5 虚表及其影子表（触发器维护）、旧迁移器的版本表（改由 Alembic 管理）。
FTS_TABLES = ("facts_fts", "events_fts")


def _unmanaged(table: str) -> bool:
    return table in ("schema_migrations", "alembic_version") or any(
        table == t or table.startswith(f"{t}_") for t in FTS_TABLES
    )


@pytest.fixture(scope="module")
def db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """经 Alembic 基线（schema/baseline/schema.sql）建库：同时验证基线与实体一一对应。"""
    path = tmp_path_factory.mktemp("schema") / "fireside.db"

    async def _migrate() -> None:
        db = Database(path)
        await db.migrate()
        await db.dispose()

    asyncio.run(_migrate())
    return path


def _pragma_fks(path: Path) -> dict[tuple[str, tuple[str, ...]], tuple[str, tuple[str, ...], str]]:
    """``PRAGMA foreign_key_list``：(表, 本地列) → (被引用表, 被引用列, ON DELETE)。"""
    conn = sqlite3.connect(path)
    try:
        out: dict[tuple[str, tuple[str, ...]], tuple[str, tuple[str, ...], str]] = {}
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for table in tables:
            groups: dict[int, list[tuple[Any, ...]]] = {}
            for row in conn.execute(f"PRAGMA foreign_key_list('{table}')"):
                groups.setdefault(row[0], []).append(row)
            for rows in groups.values():
                rows.sort(key=lambda r: r[1])
                out[(table, tuple(r[3] for r in rows))] = (rows[0][2], tuple(r[4] for r in rows), rows[0][6])
        return out
    finally:
        conn.close()


def _fk_key(fk: ForeignKeyConstraint) -> tuple[str, tuple[str, ...], str, tuple[str, ...]]:
    return (
        fk.table.name,
        tuple(c.name for c in fk.columns),
        fk.referred_table.name,
        tuple(e.column.name for e in fk.elements),
    )


def _filter(diffs: list[Any], path: Path) -> list[Any]:
    engine = create_engine(f"sqlite:///{path}")
    insp = inspect(engine)
    reflected_uniques = {
        (t, tuple(uq["column_names"]))
        for t in insp.get_table_names()
        if not _unmanaged(t)
        for uq in insp.get_unique_constraints(t)
        if uq["name"] is None
    }
    engine.dispose()

    remaining: list[Any] = []
    fk_removed: dict[tuple[str, tuple[str, ...], str, tuple[str, ...]], ForeignKeyConstraint] = {}
    fk_added: dict[tuple[str, tuple[str, ...], str, tuple[str, ...]], ForeignKeyConstraint] = {}
    for diff in diffs:
        if isinstance(diff, list):  # 列级修改：[(op, schema, table, column, info, old, new)]
            op, _schema, table, column, _info, old, new = diff[0]
            col = Base.metadata.tables[table].c[column]
            # SQLite 怪癖：单列非 INTEGER 主键（``id TEXT PRIMARY KEY``）没写 NOT NULL 时，反射出来是可空的；
            # 实体里主键当然不可空（SQLAlchemy 主键列默认 nullable=False）。只放行这一种。
            if (
                len(diff) == 1
                and op == "modify_nullable"
                and col.primary_key
                and len(col.table.primary_key.columns) == 1
                and not isinstance(col.type, Integer)
                and (old, new) == (True, False)
            ):
                continue
            remaining.append(diff)
            continue
        op, obj = diff[0], diff[1]
        if op == "remove_table" and _unmanaged(obj.name):
            continue
        # SQLite 反射不出列级 ``REFERENCES … ON DELETE …`` 的选项（options 恒为空），于是带 ondelete 的外键被
        # 报成 remove_fk + add_fk。先配对收集，下面用 PRAGMA foreign_key_list 严格核对 ON DELETE。
        if op == "remove_fk":
            fk_removed[_fk_key(obj)] = obj
            continue
        if op == "add_fk":
            fk_added[_fk_key(obj)] = obj
            continue
        # SQLite 只给 ``CONSTRAINT name UNIQUE`` 形式反射名字；列级 ``UNIQUE`` 反射出来 name=None，而实体侧按命名约定
        # 有名字，Alembic 按名字找不到就报 add_constraint。只要库里有同列的匿名唯一约束就算一致。
        if (
            op == "add_constraint"
            and isinstance(obj, UniqueConstraint)
            and (obj.table.name, tuple(c.name for c in obj.columns)) in reflected_uniques
        ):
            continue
        remaining.append(diff)

    pragma = _pragma_fks(path)
    for key in set(fk_removed) | set(fk_added):
        if key not in fk_removed or key not in fk_added:
            remaining.append(("unpaired_fk", key))
            continue
        meta = fk_added[key]
        table, cols, ref_table, ref_cols = key
        want = (ref_table, ref_cols, (meta.ondelete or "NO ACTION").upper())
        if pragma.get((table, cols)) != want:
            remaining.append(("fk_ondelete_mismatch", key, pragma.get((table, cols)), want))
    return remaining


# facts.object_id 是多行 CASE 生成列，SQLAlchemy 反射不出其表达式（sqltext 为空），Alembic 因此告警；生成列表达式不参与比较。
@pytest.mark.filterwarnings("ignore:Computed default on facts.object_id cannot be modified")
def test_entities_match_migrated_schema(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True, "compare_server_default": True})
        diffs = compare_metadata(ctx, Base.metadata)
    engine.dispose()
    remaining = _filter(diffs, db_path)
    assert remaining == [], "\n".join(repr(d) for d in remaining)


def test_all_foreign_keys_match_pragma(db_path: Path) -> None:
    """外键的 ON DELETE 逐条核对（不依赖 Alembic 的配对，覆盖不带 ondelete 的外键）。"""
    pragma = _pragma_fks(db_path)
    expected = {}
    for table in Base.metadata.tables.values():
        for fk in table.foreign_key_constraints:
            _, cols, ref_table, ref_cols = _fk_key(fk)
            expected[(table.name, cols)] = (ref_table, ref_cols, (fk.ondelete or "NO ACTION").upper())
    actual = {k: v for k, v in pragma.items() if not _unmanaged(k[0])}
    assert actual == expected


def _norm_sql(sql: object) -> str:
    """只抹平空白差异（迁移文件里多行书写的 CHECK / WHERE）。"""
    return re.sub(r"\s*,\s*", ",", re.sub(r"\s+", " ", str(sql))).strip()


def test_check_constraints_match(db_path: Path) -> None:
    """Alembic 不比较 CHECK；这里按 SQL 文本逐表核对（SQLite 反射能解析出 CHECK 表达式）。"""
    engine = create_engine(f"sqlite:///{db_path}")
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        reflected = sorted(_norm_sql(c["sqltext"]) for c in insp.get_check_constraints(table.name))
        declared = sorted(_norm_sql(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint))
        assert declared == reflected, table.name
    engine.dispose()


def test_partial_index_predicates_match(db_path: Path) -> None:
    """Alembic 不比较部分索引的 WHERE；这里逐个核对。"""
    engine = create_engine(f"sqlite:///{db_path}")
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        reflected = {ix["name"]: ix["dialect_options"].get("sqlite_where") for ix in insp.get_indexes(table.name)}
        for ix in table.indexes:
            declared = ix.dialect_options["sqlite"]["where"]
            got = reflected[ix.name]
            assert (declared is None) == (got is None), ix.name
            if declared is not None:
                assert _norm_sql(declared) == _norm_sql(got), ix.name
    engine.dispose()


def test_table_sets_match(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    tables = {t for t in inspect(engine).get_table_names() if not _unmanaged(t)}
    engine.dispose()
    assert set(Base.metadata.tables) == tables
