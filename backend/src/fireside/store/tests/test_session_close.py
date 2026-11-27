"""Cancellation during session closure still returns the connection."""

from __future__ import annotations

import asyncio
from pathlib import Path

import anyio
import pytest
from fireside.store.orm.session import close_current_session, get_current_session
from fireside.store.orm.transaction import transaction_scope
from fireside.store.database import Database
from fireside.store.testing import make_env
from sqlalchemy import text


async def test_cancelled_close_returns_the_connection(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    for delay_us in range(0, 100, 5):
        async with transaction_scope():
            await get_current_session().execute(text("UPDATE alembic_version SET version_num = version_num"))
        await get_current_session().execute(text("SELECT 1"))
        with anyio.CancelScope() as scope:
            asyncio.get_running_loop().call_later(delay_us / 1_000_000, scope.cancel)
            await close_current_session()

        assert env.db.engine.pool.checkedout() == 0
        async with asyncio.timeout(5):
            await env.db.engine.dispose()

    assert (await get_current_session().execute(text("SELECT 1"))).scalar_one() == 1
    await close_current_session()
    await env.db.dispose()


async def test_dispose_gives_up_on_a_connection_that_never_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "fireside.db")
    await db.dispose()
    monkeypatch.setattr("fireside.store.database.DISPOSE_TIMEOUT_S", 0.01)

    class StuckEngine:
        async def dispose(self) -> None:
            await asyncio.Event().wait()

    monkeypatch.setattr(db, "engine", StuckEngine())

    async with asyncio.timeout(5):
        await db.dispose()


async def test_child_cannot_close_its_parent_session(tmp_path):
    env = await make_env(tmp_path)
    parent = get_current_session()
    await parent.execute(text("SELECT 1"))
    await asyncio.create_task(close_current_session())
    assert parent.in_transaction()
    await close_current_session()
    assert env.db.engine.pool.checkedout() == 0
    await env.db.dispose()
