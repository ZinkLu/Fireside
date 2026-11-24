"""Compare a fresh baseline database with the declared ORM metadata."""

import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Integer, UniqueConstraint, create_engine, inspect

import fireside_store.entities  # noqa: F401
import asyncio

from fireside_store.database import Database
from fireside_store.orm.base import Base


def _unmanaged(table: str) -> bool:
    return table == "alembic_version" or table == "rule_document_fts" or table.startswith("rule_document_fts_")


@pytest.fixture(scope="module")
def db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Create a fresh database using the Alembic baseline."""
    path = tmp_path_factory.mktemp("schema") / "fireside.db"

    async def _migrate() -> None:
        db = Database(path)
        await db.migrate()
        await db.dispose()

    asyncio.run(_migrate())
    return path


def _pragma_fks(path: Path) -> dict[tuple[str, tuple[str, ...]], tuple[str, tuple[str, ...], str]]:
    """Map each local foreign key to its target table, column and deletion policy."""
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
        if isinstance(diff, list):
            op, _schema, table, column, _info, old, new = diff[0]
            col = Base.metadata.tables[table].c[column]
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
        if op == "remove_fk":
            fk_removed[_fk_key(obj)] = obj
            continue
        if op == "add_fk":
            fk_added[_fk_key(obj)] = obj
            continue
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


def test_entities_match_migrated_schema(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True, "compare_server_default": True})
        diffs = compare_metadata(ctx, Base.metadata)
    engine.dispose()
    remaining = _filter(diffs, db_path)
    assert remaining == [], "\n".join(repr(d) for d in remaining)


def test_all_foreign_keys_match_pragma(db_path: Path) -> None:
    pragma = _pragma_fks(db_path)
    expected = {}
    for table in Base.metadata.tables.values():
        for fk in table.foreign_key_constraints:
            _, cols, ref_table, ref_cols = _fk_key(fk)
            expected[(table.name, cols)] = (ref_table, ref_cols, (fk.ondelete or "NO ACTION").upper())
    actual = {k: v for k, v in pragma.items() if not _unmanaged(k[0])}
    assert actual == expected


def _norm_sql(sql: object) -> str:
    """Normalize whitespace when comparing constraint predicates."""
    return re.sub(r"\s*,\s*", ",", re.sub(r"\s+", " ", str(sql))).strip()


def test_check_constraints_match(db_path: Path) -> None:
    engine = create_engine(f"sqlite:///{db_path}")
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        reflected = sorted(_norm_sql(c["sqltext"]) for c in insp.get_check_constraints(table.name))
        declared = sorted(_norm_sql(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint))
        assert declared == reflected, table.name
    engine.dispose()


def test_partial_index_predicates_match(db_path: Path) -> None:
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
