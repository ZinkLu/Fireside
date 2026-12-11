"""A workspace saved while parties could split opens as one shared scene without widening past audiences."""

import json
import sqlite3

from alembic import command
from fireside_models.ids import GameId, SeatId
from fireside_models.play import EventVisibility, GmAction, Scene, SpeakAction
from fireside_play.service.table import TableService
from fireside_store.database import alembic_config
from fireside_store.orm.types import JsonOf

from tests.support.env import make_env

NOW = "2026-11-30T08:00:00Z"
SPLIT, PLAIN = GameId("gam_01J00000000000000000SPLIT"), GameId("gam_01J00000000000000000PLAIN")
GM, MARA, QUINN, OREN = (SeatId(f"seat_01J0000000000000000000{n}") for n in ("0GM", "MAR", "QUI", "ORE"))
LEGACY_ROWS = f"""
INSERT INTO worlds (id, name, created_at, updated_at, rules) VALUES ('wld_legacy', 'Harbor', '{NOW}', '{NOW}', '');
INSERT INTO modules (id, world_id, title, seed, cast_json, revision, created_at, updated_at)
VALUES ('mod_legacy', 'wld_legacy', 'Belfry', '', '[]', 1, '{NOW}', '{NOW}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('mver_legacy', 'mod_legacy', 1, '', 'f', '{{}}', '{NOW}');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, scene_group, scenes, "plan",
    pending_speakers_json, created_at, updated_at)
VALUES
    ('{SPLIT}', 'mod_legacy', 'mver_legacy', 'Split', '', 'active', 'free', 'tower',
     '{{"main":{{"title":"Docks","time":"Night"}},"tower":{{"title":"Bell tower","time":"Dawn"}}}}', '',
     '["{QUINN}"]', '{NOW}', '{NOW}'),
    ('{PLAIN}', 'mod_legacy', 'mver_legacy', 'Plain', '', 'ended', 'free', 'main',
     '{{"main":{{"title":"Café Mañana","time":"Mitternacht · Zwölf"}}}}', '', '[]', '{NOW}', '{NOW}');
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, goal, occupant_kind,
    occupant_name, scene_group, sort_order, created_at, updated_at)
VALUES
    ('{GM}', '{SPLIT}', 'gm', 'GM', '[]', '', '', '', '', 'human', 'Host', 'main', 0, '{NOW}', '{NOW}'),
    ('{MARA}', '{SPLIT}', 'player', 'Mara', '[]', '', '', '', '', 'ai', '', 'main', 1, '{NOW}', '{NOW}'),
    ('{QUINN}', '{SPLIT}', 'player', 'Quinn', '[]', '', '', '', '', 'ai', '', 'tower', 2, '{NOW}', '{NOW}'),
    ('{OREN}', '{SPLIT}', 'npc', 'Oren', '[]', '', '', '', '', 'ai', '', NULL, 3, '{NOW}', '{NOW}');
INSERT INTO game_events (id, game_id, seq, kind, text, visibility_json, detail_json, created_at, author_seat_id)
VALUES
    ('gev_docks', '{SPLIT}', 1, 'narration', 'The docks are quiet.',
     '{{"kind":"scene","group":"main","seat_ids":["{GM}","{MARA}"]}}', '{{}}', '{NOW}', '{GM}'),
    ('gev_tower', '{SPLIT}', 2, 'narration', 'The bell is cracked.',
     '{{"kind":"scene","group":"tower","seat_ids":["{GM}","{QUINN}"]}}', '{{}}', '{NOW}', '{GM}');
"""


async def test_split_games_merge_into_their_active_scene_and_keep_recorded_audiences(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0005_game_pagination")
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_ROWS)
    env = await make_env(tmp_path)
    async with env.read() as repos:
        split, plain = await repos.games.get(SPLIT), await repos.games.get(PLAIN)
        seats = {seat.name: seat.on_scene for seat in await repos.seats.for_game(SPLIT)}
        seen = {seat: [e.text for e in await repos.game_events.visible(SPLIT, seat)] for seat in (MARA, QUINN, OREN)}
        recorded = [e.visibility for e in await repos.game_events.visible(SPLIT, None)]
    assert split is not None and plain is not None
    assert split.scene == Scene(title="Bell tower", time="Dawn")
    # The queued speaker keeps the floor on the active table; the ended one has no floor left.
    assert (split.floor_queue, plain.floor_queue) == ((SpeakAction(seat_id=QUINN), GmAction()), ())
    assert plain.scene == Scene(title="Café Mañana", time="Mitternacht · Zwölf")
    assert seats == {"GM": True, "Mara": True, "Quinn": True, "Oren": False}
    assert seen == {MARA: ["The docks are quiet."], QUINN: ["The bell is cracked."], OREN: []}
    assert recorded == [
        EventVisibility(kind="scene", seat_ids=(GM, MARA)),
        EventVisibility(kind="scene", seat_ids=(GM, QUINN)),
    ]
    with sqlite3.connect(path) as conn:
        columns = {
            table: {row[1] for row in conn.execute(f"PRAGMA table_info({table})")} for table in ("games", "seats")
        }
        scene_json = conn.execute("SELECT scene_json FROM games WHERE id = ?", (PLAIN,)).fetchone()[0]
        stored = [json.loads(row[0]) for row in conn.execute("SELECT visibility_json FROM game_events ORDER BY seq")]
    assert not {"scene_group", "scenes"} & (columns["games"] | columns["seats"])
    assert scene_json == JsonOf(Scene).process_bind_param(plain.scene, None)
    assert [row["group"] for row in stored] == ["main", "tower"]

    tables = await env.load(TableService)
    async with env.write():
        regrouped = await tables.narrate(SPLIT, "The party meets at the bell.")
    assert regrouped.visibility == EventVisibility(kind="scene", seat_ids=(GM, MARA, QUINN))
    await env.db.dispose()
