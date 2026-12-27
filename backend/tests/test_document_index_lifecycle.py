"""The document index over its life: written once with each snapshot, never by an edit, level after a rebuild."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text

from fireside_bootstrap.config import load_settings
from fireside_models.document_index import IndexDrift, IndexRebuild, SnapshotRef
from fireside_models.world import CharacterMeta
from fireside_authoring.service.modules import ModuleService
from fireside_play.service.document_index import DocumentIndexService
from fireside_play.service.games import GameService
from fireside_authoring.service.rules import RuleService, parse_rule_folder
from fireside_server.app import create_app
from fireside_store.database import alembic_config
from fireside_store.orm.session import get_current_session
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.worlds import WorldService
from tests.support.cjk import CHECK, HIDDEN, PERCEPTION, ROLL, SILVER_NOTE, WHEN
from tests.support.env import Env, Seeded, make_env, seed

API = "/api/v1"
RULES = (
    ("rule.md", "---\nsystem: harbor-rules\ntitle: Harbor Rules\n---\n"),
    ("Playing the Game/D20 Tests.md", "Roll a d20 and add the modifier."),
    (f"{PERCEPTION}{CHECK}.md", f"{HIDDEN}{WHEN}{ROLL}D20"),
)
ROWS = (
    "SELECT rowid, snapshot_kind, snapshot_id, doc_key, doc_type, ref, name_keys, name_tokens, body_tokens"
    " FROM snapshot_document_fts ORDER BY rowid"
)


@pytest.fixture
async def env(tmp_path) -> AsyncGenerator[Env]:
    env = await make_env(tmp_path)
    yield env
    await env.db.dispose()


async def _rows(env: Env) -> list[tuple]:
    """Every index row with its rowid: a row that was written again would carry a new one."""
    async with env.read():
        return [tuple(row) for row in await get_current_session().execute(text(ROWS))]


def _content(rows: list[tuple]) -> list[tuple]:
    """The index as a search reads it, whatever order its rows were written in."""
    return sorted(row[1:] for row in rows)


def _held(rows: list[tuple]) -> set[tuple[str, str]]:
    return {(row[1], row[2]) for row in rows}


async def _drift(env: Env) -> IndexDrift:
    async with env.read():
        return await (await env.load(DocumentIndexService)).drift()


async def _rebuild(env: Env, *, full: bool = False) -> IndexRebuild:
    async with env.write():
        return await (await env.load(DocumentIndexService)).rebuild(full=full)


async def _sql(env: Env, statement: str, **parameters: object) -> None:
    async with env.write():
        await get_current_session().execute(text(statement), parameters)


async def _bound_table(env: Env) -> tuple[Seeded, dict[str, str]]:
    """A module version that binds a world and pins a rule snapshot, with what the index holds for each."""
    seeded = await seed(env)
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    async with env.write():
        rule = await (await env.load(RuleService)).install(parse_rule_folder(RULES))
        lore = await (await env.load(WorldService)).create_world(name="Harbor Lore")
        await entities.create_entity(lore.id, name="Beacon", body_markdown="The beacon burns whale oil.")
        await entities.create_entity(lore.id, name=SILVER_NOTE, body_markdown="A folded note.")
        workspace = await modules.get(seeded.module_id)
        bound = await modules.update(
            seeded.module_id,
            expected_revision=workspace.module.revision,
            rules=rule.system,
            library_world_ids=(lore.id,),
        )
        version = await modules.save_version(seeded.module_id)
    assert version.content.rule_snapshot_id is not None
    return seeded, {
        "first": seeded.version_id,
        "module": version.id,
        "world": bound.module.sources[0].snapshot_id,
        "rule": version.content.rule_snapshot_id,
        "lore": lore.id,
        "rules_world": rule.world_id,
    }


async def test_a_snapshot_is_indexed_in_the_write_that_stores_it_and_an_edit_writes_nothing(env):
    seeded = await seed(env)
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    worlds = await env.load(WorldService)
    first = await _rows(env)
    assert _held(first) == {("module", seeded.version_id)}
    assert sorted(row[5] for row in first) == ["Mara", "Oren", "Quinn", "Tavern", "Title Page"]

    # Saving a version whose content is the stored one returns that version and writes nothing.
    async with env.write():
        same = await modules.save_version(seeded.module_id)
    assert same.id == seeded.version_id and await _rows(env) == first

    # Editing a workspace stores no snapshot, so nothing reaches the index until a version is saved.
    async with env.write():
        await entities.update_entity(seeded.entity_ids["Tavern"], body_markdown="The cellar holds a brass bell.")
        await entities.create_entity(seeded.world_id, name="Cellar", body_markdown="Casks and cobwebs.")
        lore = await worlds.create_world(name="Harbor Lore")
        beacon = await entities.create_entity(lore.id, name="Beacon", body_markdown="Whale oil.")
        await entities.update_entity(beacon.id, body_markdown="The beacon burns whale oil.")
    assert await _rows(env) == first
    async with env.write():
        second = await modules.save_version(seeded.module_id)
    rows = await _rows(env)
    assert rows[: len(first)] == first and _held(rows[len(first) :]) == {("module", second.id)}
    assert len(rows) == len(first) + 6

    # Pinning a world stores its edition once; pinning the same edition again finds it stored.
    async def pin() -> str:
        async with env.write():
            return (await worlds.pin(lore.id)).snapshot_id

    edition = await pin()
    with_world = await _rows(env)
    assert with_world[: len(rows)] == rows
    assert [(row[1], row[2], row[5]) for row in with_world[len(rows) :]] == [("world", edition, "Harbor Lore/Beacon")]
    assert await pin() == edition and await _rows(env) == with_world
    async with env.write():
        await entities.create_entity(lore.id, name="Pier", body_markdown="Planks over black water.")
    assert await _rows(env) == with_world
    changed = await pin()
    both = await _rows(env)
    # The edition older versions bind stays as it was, beside the new one.
    assert changed != edition and both[: len(with_world)] == with_world
    assert sorted((row[2], row[5]) for row in both[len(with_world) :]) == [
        (changed, "Harbor Lore/Beacon"),
        (changed, "Harbor Lore/Pier"),
    ]
    assert not await _drift(env)


async def test_a_rule_snapshot_is_indexed_when_a_module_version_pins_it_and_only_once(env):
    seeded = await seed(env)
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    before = await _rows(env)
    async with env.write() as repos:
        rule = await (await env.load(RuleService)).install(parse_rule_folder(RULES))
        document = next(doc for doc in await repos.entities.list(rule.world_id) if doc.name == "D20 Tests")
    # A rule workspace derives a snapshot from every edit. None of them is indexed: no game can bind one yet.
    for body in ("Roll twice.", "Roll a d20 and add the modifier.", "Roll and compare."):
        async with env.write():
            await entities.update_entity(document.id, body_markdown=body)
    async with env.read() as repos:
        derived = (await get_current_session().execute(text("SELECT count(*) FROM rule_snapshots"))).scalar_one()
        active = (await repos.rule_snapshots.rule(rule.system)).active_snapshot_id
    assert derived >= 3 and await _rows(env) == before and not await _drift(env)

    async with env.write():
        workspace = await modules.get(seeded.module_id)
        await modules.update(seeded.module_id, expected_revision=workspace.module.revision, rules=rule.system)
        pinned = await modules.save_version(seeded.module_id)
    rows = await _rows(env)
    assert pinned.content.rule_snapshot_id == active
    assert rows[: len(before)] == before
    assert _held(rows[len(before) :]) == {("module", pinned.id), ("rule", active)}
    rule_rows = [row for row in rows if row[1] == "rule"]
    assert sorted((row[4], row[5]) for row in rule_rows) == sorted(
        [("rule", "Playing the Game/D20 Tests"), ("rule", PERCEPTION + CHECK)]
    )
    assert "compare" in next(row[8] for row in rule_rows if row[5].endswith("D20 Tests"))

    # A second version that pins the same snapshot adds its own documents and no rule row.
    async with env.write():
        again = await modules.save_version(seeded.module_id, label="Again")
    more = await _rows(env)
    assert again.id != pinned.id and again.content.rule_snapshot_id == active
    assert more[: len(rows)] == rows and _held(more[len(rows) :]) == {("module", again.id)}
    assert not await _drift(env)


async def test_deleting_a_module_takes_its_versions_and_the_rules_nothing_pins_out_of_the_index(env):
    seeded, held = await _bound_table(env)
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    async with env.write():
        other = await modules.create(title="The Trench", rules="harbor-rules")
        await entities.create_entity(
            other.world.id, name="Diver", doc_type="character", meta=CharacterMeta(seat="player")
        )
        second = await modules.save_version(other.module.id)
    assert second.content.rule_snapshot_id == held["rule"]
    everything = {
        ("module", held["first"]),
        ("module", held["module"]),
        ("module", second.id),
        ("world", held["world"]),
        ("rule", held["rule"]),
    }
    assert _held(await _rows(env)) == everything

    async with env.write():
        await modules.delete(seeded.module_id)
    # The other module still pins the rules, and a stored world edition is never deleted.
    assert _held(await _rows(env)) == everything - {("module", held["first"]), ("module", held["module"])}
    assert not await _drift(env)
    async with env.write():
        await modules.delete(other.module.id)
    assert _held(await _rows(env)) == {("world", held["world"])}
    assert not await _drift(env)


async def test_a_rebuild_indexes_what_is_missing_removes_what_is_stale_and_then_changes_nothing(env):
    _, held = await _bound_table(env)
    original = await _rows(env)
    level = IndexDrift(current=4)
    assert await _drift(env) == level and not level

    await _sql(env, "DELETE FROM snapshot_document_fts WHERE snapshot_kind = 'world'")
    await _sql(
        env,
        "INSERT INTO snapshot_document_fts (snapshot_kind, snapshot_id, doc_key, doc_type, ref, name_keys,"
        " name_tokens, body_tokens) VALUES ('module', 'mvr_gone', 'ent_gone', 'text', 'Gone', '', 'gone', 'gone')",
    )
    drift = await _drift(env)
    assert drift and drift == IndexDrift(
        missing=(SnapshotRef(kind="world", id=held["world"]),),
        stale=(SnapshotRef(kind="module", id="mvr_gone"),),
        current=3,
    )
    assert await _rebuild(env) == IndexRebuild(indexed=1, removed=1, kept=3)
    rebuilt = await _rows(env)
    assert _content(rebuilt) == _content(original) and await _drift(env) == level
    # Level already: a second run writes nothing at all.
    assert await _rebuild(env) == IndexRebuild(kept=4)
    assert await _rows(env) == rebuilt

    # A row lost inside a snapshot the index holds is no missing snapshot; a full rebuild writes every row again.
    await _sql(env, "DELETE FROM snapshot_document_fts WHERE ref = 'Tavern'")
    assert await _drift(env) == level and await _rebuild(env) == IndexRebuild(kept=4)
    assert _content(await _rows(env)) != _content(original)
    assert await _rebuild(env, full=True) == IndexRebuild(indexed=4)
    assert _content(await _rows(env)) == _content(original)
    assert await _rebuild(env, full=True) == IndexRebuild(indexed=4)
    assert _content(await _rows(env)) == _content(original) and await _drift(env) == level


async def test_a_stored_snapshot_that_cannot_be_read_is_reported_and_the_rest_is_indexed(env):
    seeded, held = await _bound_table(env)
    original = await _rows(env)
    await _sql(
        env,
        "INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)"
        " VALUES ('mvr_broken', :module, 99, '', 'broken', :content, '2026-12-08T08:00:00Z')",
        module=seeded.module_id,
        content=json.dumps({"title": "Broken", "entities": [{"id": 5}]}),
    )
    broken = SnapshotRef(kind="module", id="mvr_broken")
    assert (await _drift(env)).missing == (broken,)
    assert await _rebuild(env) == IndexRebuild(kept=4, unreadable=(broken,))
    assert await _rows(env) == original
    assert await _rebuild(env, full=True) == IndexRebuild(indexed=4, unreadable=(broken,))
    assert _content(await _rows(env)) == _content(original)


async def test_the_migration_indexes_the_stored_snapshots_and_retires_the_rule_index(tmp_path):
    env = await make_env(tmp_path)
    try:
        seeded, held = await _bound_table(env)
        modules = await env.load(ModuleService)
        entities = await env.load(EntityService)
        async with env.write() as repos:
            # A table from before rule snapshots were pinned: its game binds one that no module version names.
            game = await (await env.load(GameService)).open(seeded.version_id)
            document = next(doc for doc in await repos.entities.list(held["rules_world"]) if doc.name == "D20 Tests")
            await entities.update_entity(document.id, body_markdown="Roll and compare.")
            legacy = (await repos.rule_snapshots.rule("harbor-rules")).active_snapshot_id
            await get_current_session().execute(
                text("UPDATE games SET rule_snapshot_id = :rule WHERE id = :game"), {"rule": legacy, "game": game.id}
            )
            await modules.get(seeded.module_id)
        assert legacy != held["rule"]
        assert (await _drift(env)).missing == (SnapshotRef(kind="rule", id=legacy),)
        assert await _rebuild(env) == IndexRebuild(indexed=1, kept=4)
        expected = _content(await _rows(env))
        assert {row[1] for row in expected if row[0] == "rule"} == {held["rule"], legacy}
    finally:
        await env.db.dispose()

    # The same workspace as the previous release left it: no snapshot index, the retired rule index in place, and
    # sessions without the input watermark and message tables later revisions add.
    path = tmp_path / "fireside.db"
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE snapshot_document_fts")
        conn.execute(
            "CREATE VIRTUAL TABLE rule_document_fts USING fts5(snapshot_id UNINDEXED, path, name, body_markdown)"
        )
        conn.execute("INSERT INTO rule_document_fts VALUES ('rsn_old', 'Checks', 'Checks', 'Roll for perception.')")
        conn.execute("ALTER TABLE seat_agent_sessions DROP COLUMN input_seq")
        conn.execute("ALTER TABLE agent_traces DROP COLUMN tokens_cache_read")
        conn.execute("DROP TABLE seat_agent_messages")
        conn.execute("DROP TABLE seat_agent_instructions")
        conn.execute("ALTER TABLE seat_agent_sessions ADD COLUMN messages_json TEXT NOT NULL DEFAULT '[]'")
        conn.execute("UPDATE alembic_version SET version_num = '0014_session_brief_seq'")
    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0019_trace_cache_reads",)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "snapshot_document_fts" in tables and not any(name.startswith("rule_document_fts") for name in tables)
        # What the migration wrote is what storing each snapshot writes.
        assert sorted(row[1:] for row in conn.execute(ROWS)) == expected
        found = conn.execute(
            "SELECT ref FROM snapshot_document_fts WHERE snapshot_document_fts MATCH :q AND snapshot_id = :rule",
            {"q": '"' + PERCEPTION + '"', "rule": held["rule"]},
        ).fetchall()
        assert found == [(PERCEPTION + CHECK,)]

    reopened = await make_env(tmp_path)
    try:
        assert await _drift(reopened) == IndexDrift(current=5)
        assert await _rebuild(reopened) == IndexRebuild(kept=5)
    finally:
        await reopened.db.dispose()


def test_a_workspace_without_snapshots_migrates_to_an_empty_index(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM snapshot_document_fts").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name = 'rule_document_fts'").fetchone() == (0,)


def _cli(home: Path, *args: str) -> tuple[int, dict]:
    exe = Path(sys.executable).parent / "fireside"
    result = subprocess.run(
        [exe, "--home", home, "--json", *args], capture_output=True, text=True, env=os.environ, timeout=120
    )
    assert result.returncode in (0, 3), (args, result.stdout, result.stderr)
    return result.returncode, json.loads(result.stdout)


def test_doctor_reports_a_drifted_index_and_the_cli_rebuilds_it(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.setenv("FIRESIDE_MODEL", "test")
    config = load_settings([], home=tmp_path, overrides={"model": "test"})
    with TestClient(create_app(config), base_url="http://localhost") as client:
        workspace = client.post(f"{API}/modules", json={"title": "Towers", "seed": "The beacon is dark."}).json()
        world = workspace["world"]["id"]
        keeper = {"name": "Keeper", "doc_type": "character", "meta": {"seat": "player"}}
        assert client.post(f"{API}/worlds/{world}/entities", json=keeper).status_code == 201
        note = {"name": SILVER_NOTE, "summary": f"{SILVER_NOTE}{HIDDEN}"}
        assert client.post(f"{API}/worlds/{world}/entities", json=note).status_code == 201
        version = client.post(f"{API}/modules/{workspace['module']['id']}/versions", json={})
        assert version.status_code == 201, version.text
        # The server reports the index with its other health checks.
        checks = {check["name"]: check for check in client.get(f"{API}/doctor").json()["checks"]}
        assert checks["document_index"] == {
            "name": "document_index",
            "ok": True,
            "detail": "indexed snapshots: 1",
            "fix_hint": None,
        }
    path = tmp_path / "fireside.db"
    with sqlite3.connect(path) as conn:
        original = sorted(row[1:] for row in conn.execute(ROWS))
        assert len(original) == 3
        conn.execute("DELETE FROM snapshot_document_fts")
        conn.execute(
            "INSERT INTO snapshot_document_fts (snapshot_kind, snapshot_id, doc_key, doc_type, ref, name_keys,"
            " name_tokens, body_tokens) VALUES ('world', 'wsn_gone', 'ent_gone', 'text', 'Gone', '', 'gone', 'gone')"
        )

    code, report = _cli(tmp_path, "doctor")
    index = next(check for check in report["checks"] if check["name"] == "document_index")
    assert code == 3 and index == {
        "name": "document_index",
        "ok": False,
        "detail": "snapshots not indexed: 1, stale snapshots: 1",
        "fix_hint": "Run fireside index rebuild",
    }
    rebuilt = {"indexed": 1, "removed": 1, "kept": 0, "unreadable": [], "full": False}
    assert _cli(tmp_path, "index", "rebuild") == (0, rebuilt)
    with sqlite3.connect(path) as conn:
        assert sorted(row[1:] for row in conn.execute(ROWS)) == original
    code, report = _cli(tmp_path, "doctor")
    index = next(check for check in report["checks"] if check["name"] == "document_index")
    assert (index["ok"], index["detail"]) == (True, "indexed snapshots: 1")
    full = {"indexed": 1, "removed": 0, "kept": 0, "unreadable": [], "full": True}
    assert _cli(tmp_path, "index", "rebuild", "--full") == (0, full)
    with sqlite3.connect(path) as conn:
        assert sorted(row[1:] for row in conn.execute(ROWS)) == original
