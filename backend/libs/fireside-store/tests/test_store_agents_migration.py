"""0070：events 表重建后数据、受众、全文检索与不可变触发器都还在；独白受众 CHECK 生效。"""

import sqlite3

import pytest
from fireside_channel.application import events as ch_events
from fireside_channel.domain.model import Author, Content
from fireside_rehearsal.application.cast import UowCastProvider
from fireside_store.db import Database
from fireside_store.testing import make_env, seed


def test_upgrade_preserves_events(tmp_path, monkeypatch):
    """旧库（只到 0040）里有事件 → 升级到 0070 后事件、受众、全文检索、行号都还在。"""
    from fireside_kernel.clock import FrozenClock
    from fireside_store.testing import Env
    from fireside_store.uow import UnitOfWorkFactory

    all_migrations = Database.available_migrations()
    monkeypatch.setattr(Database, "available_migrations", staticmethod(lambda: [m for m in all_migrations if m[0] < 70]))
    db = Database(tmp_path / "old.db")
    db.migrate()
    clock = FrozenClock()
    env = Env(db=db, uow=UnitOfWorkFactory(db, clock=clock), clock=clock)
    s = seed(env)
    with env.uow() as u:
        e = ch_events.append_event(
            u, UowCastProvider(u), channel_id=s.channel_id, act_id=s.act_id, kind="speech",
            author=Author.seat(s.seat_ids["张三"]), content=Content(text="旧库里的一句话"),
        )
        u.commit()
    conn = db.connect()
    before = conn.execute("SELECT rowid, id, text FROM events ORDER BY rowid").fetchall()
    conn.close()

    monkeypatch.setattr(Database, "available_migrations", staticmethod(lambda: all_migrations))
    report = db.migrate()
    assert report.applied == ["0070_agents.sql"] and report.backup  # 旧库升级前自动备份
    conn = db.connect()
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    after = conn.execute("SELECT rowid, id, text FROM events ORDER BY rowid").fetchall()
    assert [tuple(r) for r in after] == [tuple(r) for r in before]
    assert conn.execute("SELECT count(*) FROM events_fts WHERE events_fts MATCH '旧库里'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM event_audience WHERE event_id=?", (e.id,)).fetchone()[0] > 0
    with pytest.raises(sqlite3.IntegrityError):  # 不可变触发器重建了
        conn.execute("UPDATE events SET text='改' WHERE id=?", (e.id,))


def test_events_survive_rebuild_and_monologue_audience_check():
    env = make_env()
    s = seed(env)
    zhang = s.seat_ids["张三"]
    with env.uow() as u:
        e = ch_events.append_event(
            u, UowCastProvider(u), channel_id=s.channel_id, act_id=s.act_id, kind="speech",
            author=Author.seat(zhang), content=Content(text="雾里有灯"),
        )
        t = ch_events.append_event(
            u, UowCastProvider(u), channel_id=s.channel_id, act_id=s.act_id, kind="inner_monologue",
            author=Author.seat(zhang), content=Content(text="他在说谎"),
        )
        u.commit()
    assert t.audience_seat_ids == (zhang,)
    conn = env.db.connect()
    assert conn.execute("SELECT count(*) FROM events_fts WHERE events_fts MATCH '雾里有'").fetchone()[0] == 1
    aud = {r[0] for r in conn.execute("SELECT seat_id FROM event_audience WHERE event_id=?", (t.id,))}
    assert aud == {zhang}
    # 绕过领域代码直接写一条受众不对的独白 → 数据库 CHECK 拒绝
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO events(id, channel_id, act_id, seq, kind, author_kind, author_seat_id, text, audience_json,"
            " created_at) VALUES ('evt_x', ?, ?, 99, 'inner_monologue', 'seat', ?, 'x', ?, '2026-01-01T00:00:00Z')",
            (s.channel_id, s.act_id, zhang, f'["{zhang}", "{s.driver_seat_id}"]'),
        )
    assert e.id
