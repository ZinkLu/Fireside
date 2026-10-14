"""旧库升级与 0070 的约束：旧迁移器建的库（只到 0040）→ Database.migrate 补齐 0070 并 stamp Alembic 基线；
events 表重建后行号、全文检索、受众、不可变触发器都在；独白受众 CHECK 生效。"""

import sqlite3

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_rehearsal.application import RepoCastProvider
from fireside_store import legacy_migrations
from fireside_store.database import Database
from fireside_store.testing import make_env, seed


async def test_legacy_database_upgrades_and_stamps(tmp_path, monkeypatch):
    # 1) 用"新库"造数据（灰港 + 一句台词），导出成"只到 0040 的旧库"：删掉 0070 新增的表并重建旧 events
    env = await make_env(tmp_path, name="seed.db")
    s = await seed(env)
    events, cast = await env.load(ChannelEventService), await env.load(RepoCastProvider)
    async with env.write():
        e = await events.append_event(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(s.seat_ids["张三"]),
            content=Content(text="旧库里的一句话"),
        )
    await env.db.dispose()

    old = tmp_path / "old.db"
    src = sqlite3.connect(tmp_path / "seed.db")
    src.execute("VACUUM INTO ?", (str(old),))
    src.close()
    conn = sqlite3.connect(old, isolation_level=None)
    conn.execute("DROP TABLE media_voice_lines")
    conn.execute("DROP TABLE media_voice_profiles")
    conn.execute("DROP TABLE work_versions")
    conn.execute("DROP TABLE works")
    conn.execute("DROP TABLE alembic_version")
    conn.execute("DROP TABLE agent_profiles")
    conn.execute("DROP TABLE agent_traces")
    conn.execute("DROP TABLE authoring_messages")
    conn.execute("DROP TABLE authoring_proposals")
    conn.execute("DROP TABLE authoring_sessions")
    conn.execute("DROP TABLE story_themes")
    conn.execute("DROP TABLE theme_templates")
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    conn.executemany(
        "INSERT INTO schema_migrations VALUES (?, ?, '2026-01-01T00:00:00Z')",
        [(1, "0001_init.sql"), (40, "0040_import_export_indexes.sql")],
    )
    before = conn.execute("SELECT rowid, id, text FROM events ORDER BY rowid").fetchall()
    conn.close()

    # 2) 升级：旧迁移器补 0070，stamp 基线，再按 Alembic 升到最新
    db = Database(old)
    report = await db.migrate()
    assert report.stamped_legacy and report.backup
    assert report.applied and report.applied[-1] == "0009_authoring_engine"
    conn = sqlite3.connect(old)
    assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0009_authoring_engine"
    assert conn.execute("SELECT count(*) FROM theme_templates").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM story_themes").fetchone()[0] == 0
    for table in ("authoring_sessions", "authoring_messages", "authoring_proposals"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agent_profiles)")}
    assert {"model", "key_act_model"} <= cols
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("SELECT rowid, id, text FROM events ORDER BY rowid").fetchall() == before
    assert conn.execute("SELECT count(*) FROM events_fts WHERE events_fts MATCH '旧库里'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM event_audience WHERE event_id=?", (e.id,)).fetchone()[0] > 0
    with pytest.raises(sqlite3.IntegrityError):  # 不可变 / 草稿触发器仍在（直接改事件内容被拒）
        conn.execute("UPDATE events SET text='改' WHERE id=?", (e.id,))
    conn.close()
    await db.dispose()
    assert {name for _, name, _ in legacy_migrations.available()} >= {"0070_agents.sql"}


async def test_inner_monologue_audience_check(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    zhang = s.seat_ids["张三"]
    events, cast = await env.load(ChannelEventService), await env.load(RepoCastProvider)
    async with env.write():
        t = await events.append_event(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="inner_monologue",
            author=Author.seat(zhang),
            content=Content(text="他在说谎"),
        )
    assert t.audience_seat_ids == (zhang,)
    with pytest.raises(Exception, match="数据不合法|CHECK"):  # 绕过领域层写一条受众不对的独白 → 数据库 CHECK 拒绝
        async with env.write():
            await env.sql(
                "INSERT INTO events(id, channel_id, act_id, seq, kind, author_kind, author_seat_id, text, audience_json,"
                " created_at) VALUES ('evt_x', ?, ?, 99, 'inner_monologue', 'seat', ?, 'x', ?, '2026-01-01T00:00:00Z')",
                (s.channel_id, s.act_id, zhang, f'["{zhang}", "{s.driver_seat_id}"]'),
            )


def test_rows_with_removed_routing_keys_still_load():
    """D-057 去掉了 channel.settings.tier_overrides 与 occupant.model_tier_override：旧库里留着的键读出时忽略。"""
    from fireside_channel.domain.model import ChannelSettings, Occupant
    from fireside_store.orm.types import JsonOf

    settings = JsonOf(ChannelSettings).process_result_value('{"tier_overrides": {"actor_turn": "strong"}}', None)
    occupant = JsonOf(Occupant).process_result_value('{"kind": "agent", "model_tier_override": "strong"}', None)
    assert settings == ChannelSettings() and occupant == Occupant(kind="agent")
