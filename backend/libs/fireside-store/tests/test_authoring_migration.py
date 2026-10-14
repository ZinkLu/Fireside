"""0005：创作会话 / 消息 / 提案从 data_json 搬到按字段的列——数据原样保留，降级再升级也不丢。"""

import sqlite3
from datetime import UTC, datetime, timedelta

from alembic import command
from fireside_authoring.domain.model import AuthoringMessage, AuthoringSession, Citation, Operation, Proposal
from fireside_kernel.clock import FrozenClock
from fireside_kernel.events import InProcessEventBus
from fireside_store.database import Database, alembic_config
from fireside_store.orm.engine import install_sqlite_events, sqlite_url
from fireside_store.orm.session import close_current_session
from fireside_store.repositories import SqlRepositories
from pydantic import TypeAdapter
from sqlalchemy import create_engine

NOW = datetime(2026, 10, 4, 1, 2, 3, 456789, tzinfo=UTC)


def _migrate_to(path, revision, *, down=False):
    cfg = alembic_config(path)
    engine = create_engine(sqlite_url(path, driver="pysqlite"))
    install_sqlite_events(engine)
    try:
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            (command.downgrade if down else command.upgrade)(cfg, revision)
    finally:
        engine.dispose()


def _fixtures():
    session = AuthoringSession(id="aus_1", world_id="wld_1", title="港口创作", created_at=NOW, updated_at=NOW)
    cite = Citation(kind="world", id="wld_1", label="北境", excerpt="冬季漫长。")
    applied = Proposal(
        id="aup_1",
        world_id="wld_1",
        session_id="aus_1",
        status="applied",
        summary="补一座灯塔",
        operations=(Operation(action="create_entity", kind="place", name="灯塔"),),
        citations=(cite,),
        base_revision="rev",
        created_at=NOW,
        resolved_at=NOW + timedelta(minutes=1),
        applied_operation_indexes=(0,),
        result_ids=("ent_1",),
        revision=2,
    )
    pending = Proposal(
        id="aup_2",
        world_id="wld_1",
        session_id=None,
        status="pending",
        summary="世界框架",
        operations=(Operation(action="update_world", description="新的简介"),),
        citations=(),
        base_revision="rev2",
        created_at=NOW,
    )
    messages = (
        AuthoringMessage(id="aum_1", session_id="aus_1", role="user", content="给港口添加灯塔", created_at=NOW),
        AuthoringMessage(
            id="aum_2",
            session_id="aus_1",
            role="assistant",
            content="请审阅",
            proposal_id="aup_1",
            citations=(cite,),
            created_at=NOW,
        ),
    )
    return session, (applied, pending), messages


def _insert_blob_rows(path, session, proposals, messages):
    """照 0004 的写法：整份领域对象序列化进 data_json。"""
    dump = lambda tp, v: TypeAdapter(tp).dump_json(v).decode()  # noqa: E731
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        "INSERT INTO worlds (id, name, description, created_at, updated_at) VALUES ('wld_1', '北境', '', ?, ?)",
        (NOW.isoformat(), NOW.isoformat()),
    )
    conn.execute(
        "INSERT INTO authoring_sessions (id, world_id, updated_at, data_json) VALUES (?, ?, ?, ?)",
        (session.id, session.world_id, "2026-10-04T01:02:03.456789Z", dump(AuthoringSession, session)),
    )
    for p in proposals:
        conn.execute(
            "INSERT INTO authoring_proposals (id, world_id, session_id, data_json) VALUES (?, ?, ?, ?)",
            (p.id, p.world_id, p.session_id, dump(Proposal, p)),
        )
    for m in messages:
        conn.execute(
            "INSERT INTO authoring_messages (id, session_id, data_json) VALUES (?, ?, ?)",
            (m.id, m.session_id, dump(AuthoringMessage, m)),
        )
    conn.close()


async def _read_back(path):
    db = Database(path)
    clock = FrozenClock()
    db.bind(bus=InProcessEventBus(), clock=clock)
    repos = SqlRepositories(clock)
    try:
        return (
            await repos.authoring_sessions.get("aus_1"),
            await repos.authoring_proposals.by_world("wld_1"),
            await repos.authoring_messages.by_session("aus_1"),
        )
    finally:
        await close_current_session()
        await db.dispose()


async def test_blob_rows_move_to_columns_and_survive_a_round_trip(tmp_path):
    path = tmp_path / "fireside.db"
    _migrate_to(path, "0004_world_authoring")
    session, proposals, messages = _fixtures()
    _insert_blob_rows(path, session, proposals, messages)

    report = await Database(path).migrate()
    assert report.applied == [
        "0005_authoring_columns",
        "0006_publications",
        "0007_agent_trace_context",
        "0008_voice",
        "0009_authoring_engine",
    ]
    got_session, got_proposals, got_messages = await _read_back(path)
    assert got_session == session
    assert {p.id: p for p in got_proposals} == {p.id: p for p in proposals}
    assert got_messages == messages
    conn = sqlite3.connect(path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(authoring_proposals)")}
    assert {"status", "revision", "operations_json", "resolved_at"} <= cols and "data_json" not in cols
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}.isdisjoint(
        {"_authoring_sessions_old", "_authoring_messages_old", "_authoring_proposals_old"}
    )
    conn.close()

    _migrate_to(path, "0004_world_authoring", down=True)
    conn = sqlite3.connect(path)
    blobs = dict(conn.execute("SELECT id, data_json FROM authoring_proposals"))
    conn.close()
    assert {k: TypeAdapter(Proposal).validate_json(v) for k, v in blobs.items()} == {p.id: p for p in proposals}
    _migrate_to(path, "head")
    got_session, got_proposals, got_messages = await _read_back(path)
    assert got_session == session and got_messages == messages
    assert {p.id: p for p in got_proposals} == {p.id: p for p in proposals}
