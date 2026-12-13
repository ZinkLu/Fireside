"""Story Table document-backed visual pointers, spoiler-free projection, and caching."""

from __future__ import annotations

import hashlib
import json

import pytest
from fireside_kernel.errors import ValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.tools import TurnDeps
from fireside_models.events import GameEventAppended, GameUpdated
from fireside_models.ids import EntityId, new_media_asset_id
from fireside_models.llm import CallContext
from fireside_models.media import FaceFocus, MediaAsset, MediaProvenance
from fireside_models.play import EventVisibility, Scene, SpeakAction, VoiceAction
from fireside_models.world import CharacterMeta, TreeNode
from fireside_authoring.service.modules import ModuleService
from fireside_play.service.agent_tools import TurnTools, documents_by_path
from fireside_play.service.games import GameService
from fireside_play.service.rule_tools import RuleToolService
from fireside_play.service.table import TableService
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.worlds import WorldService

from tests.support.env import make_env


def _asset(world_id, clock, name: str, *, width: int = 800, height: int = 1000) -> MediaAsset:
    now = clock.now()
    return MediaAsset(
        id=new_media_asset_id(),
        world_id=world_id,
        kind="image",
        role="portrait",
        blob_ref=hashlib.sha256(name.encode()).hexdigest(),
        mime="image/png",
        size_bytes=512,
        width=width,
        height=height,
        title=name,
        provenance=MediaProvenance(kind="uploaded"),
        created_at=now,
        updated_at=now,
    )


async def _fixture(tmp_path):
    """Build a module with illustrated players, a hidden seated NPC, unseated extras (two of them sharing an alias),
    two places, and a secret clue."""
    env = await make_env(tmp_path)
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    worlds = await env.load(WorldService)
    games = await env.load(GameService)
    tables = await env.load(TableService)
    rules = await env.load(RuleToolService)

    async with env.write() as repos:
        ws = await modules.create(title="Harbor Visuals")
        wid = ws.world.id
        assets: dict[str, MediaAsset] = {}
        for label in ("mara", "quinn", "oren", "keeper", "ada", "bea", "tavern", "vault", "letter"):
            asset = _asset(wid, env.clock, label)
            await repos.media_assets.add(asset)
            assets[label] = asset

        docs: dict[str, EntityId] = {}
        for key, name, aliases, seat_role in (
            ("mara", "Mara", ("Watch",), "player"),
            ("quinn", "Quinn", (), "player"),
            ("oren", "Oren", ("Scribe",), "npc"),
            ("keeper", "Bell Keeper", ("Old Lantern",), None),
            ("ada", "Ada", ("Twin",), None),
            ("bea", "Bea", ("Twin",), None),
        ):
            ent = await entities.create_entity(
                wid,
                name=name,
                doc_type="character",
                aliases=aliases,
                avatar_ref=assets[key].id,
                meta=CharacterMeta(seat=seat_role) if seat_role else None,
            )
            docs[key] = ent.id

        for key, name in (("tavern", "Harbor Tavern"), ("vault", "Sunken Vault"), ("letter", "Wax Letter")):
            ent = await entities.create_entity(wid, name=name, doc_type="text", avatar_ref=assets[key].id)
            docs[key] = ent.id

        # Put Harbor Tavern in a folder so AI GM path resolution is exercised too.
        world = await worlds.get_world(wid)
        folder_id = "dir_places"
        tree = (
            TreeNode(id=folder_id, kind="folder", name="Places"),
            *(
                node.model_copy(update={"parent_id": folder_id}) if node.id == docs["tavern"] else node
                for node in world.file_tree
            ),
        )
        await worlds.update_world(wid, file_tree=tree)

        version = await modules.save_version(ws.module.id)
        game = await games.open(version.id)
        seat_rows = await repos.seats.for_game(game.id)
        seats = {s.name: s for s in seat_rows}

    return env, games, tables, rules, game, version, seats, docs, assets


async def test_projection_enforces_spoiler_boundary_for_seats_places_reveals_and_npcs(tmp_path):
    env, games, tables, _rules, game, _version, seats, docs, assets = await _fixture(tmp_path)
    try:
        mara, quinn, oren = seats["Mara"], seats["Quinn"], seats["Oren"]

        # Initially: Mara & Quinn are on scene, Oren (NPC) is off scene, no place set, no events.
        async with env.read():
            mara_v = await games.view(game.id, mara)
            gm_v = await games.view(game.id, seats["GM"])
        assert mara_v.scene_place is None
        assert set(mara_v.images) == {docs["mara"], docs["quinn"]}
        assert docs["oren"] not in mara_v.images, "Hidden off-scene NPC must never leak"
        assert docs["tavern"] not in mara_v.images and docs["vault"] not in mara_v.images
        assert docs["letter"] not in mara_v.images
        # Even the GM only gets the three viewer-scoped sources (all known seats, no unvisited places/docs).
        assert set(gm_v.images) == {docs["mara"], docs["quinn"], docs["oren"]}

        # Move to Harbor Tavern with ONLY Quinn on scene (Mara is away).
        async with env.write():
            await tables.set_scene(game.id, place=docs["tavern"], members=[quinn.id])
            await tables.speak_as(game.id, "old lantern", speech="Keep your lamp low.")
            await tables.gm_roll(game.id, "Scribe", formula="1d20", secret=True)
            await tables.reveal(
                game.id, seats=[mara.id], title="Sealed Note", text="Broken wax seal.", doc=docs["letter"]
            )

        async with env.read():
            seats = {s.name: s for s in await env.repos.seats.for_game(game.id)}
            mara_v = await games.view(game.id, seats["Mara"])
            quinn_v = await games.view(game.id, seats["Quinn"])
            gm_v = await games.view(game.id, seats["GM"])
            mara_reveals = await env.repos.game_events.visible(game.id, seats["Mara"].id, kinds=("reveal",))

        # Mara is away: scene_place is None, tavern/keeper/quinn/oren must NOT leak,
        # but her own portrait and her private reveal doc ARE included.
        assert mara_v.scene_place is None
        assert set(mara_v.images) == {docs["mara"], docs["letter"]}
        assert mara_v.images[docs["letter"]].key == assets["letter"].blob_ref
        # The clue attachment lives on the reveal event only and never overwrites the notebook.
        assert [(e.detail.knowledge_title, e.detail.doc) for e in mara_reveals] == [("Sealed Note", docs["letter"])]
        assert seats["Mara"].note == ""

        # Quinn is on scene: sees Quinn, Tavern (current place), and Bell Keeper (spoke on scene via alias).
        # Must NOT see Mara (away), Oren (hidden secret roll), Vault (unvisited), or Letter (Mara's private clue).
        assert quinn_v.scene_place == docs["tavern"]
        assert set(quinn_v.images) == {docs["quinn"], docs["tavern"], docs["keeper"]}

        # GM sees all seats, Tavern, Bell Keeper, and Letter — still NOT unvisited Sunken Vault.
        assert gm_v.scene_place == docs["tavern"]
        assert set(gm_v.images) == {
            docs["mara"],
            docs["quinn"],
            docs["oren"],
            docs["tavern"],
            docs["keeper"],
            docs["letter"],
        }
        assert docs["vault"] not in gm_v.images
    finally:
        await env.db.dispose()


async def test_runtime_doc_pointers_on_posts_rolls_scene_changes_and_agent_tools(tmp_path):
    env, games, tables, rules, game, version, seats, docs, _assets = await _fixture(tmp_path)
    try:
        mara, gm = seats["Mara"], seats["GM"]

        async with env.write():
            # Place-only scene change (empty title/time) still emits a scene event with detail.doc.
            await tables.set_scene(game.id, place=docs["tavern"])
            await tables.call_on(game.id, [mara.id])
            post_events = await tables.post(game.id, mara.id, speech="Anyone home?", action="Knocks twice.")
            await tables.request_roll(game.id, mara.id, "Listen", formula="1d20")
            await tables.roll(game.id, mara.id)
            # Improvised non-character NPC still works with detail.doc=None.
            (stranger,) = await tables.speak_as(game.id, "Passing Sailor", speech="Storm's coming.")
            # Case-insensitive alias match on speak_as (a human GM's /npc-lines) and gm_roll.
            (keeper_line,) = await tables.speak_as(game.id, "OLD LANTERN", speech="Step inside.")
            keeper_roll = await tables.gm_roll(game.id, "bell keeper", formula="1d6")
            # Clearing place emits a scene event with detail.doc=None.
            await tables.set_scene(game.id, place=None)

        assert all(event.detail.doc == docs["mara"] for event in post_events)
        assert stranger.detail.doc is None
        assert keeper_line.detail.doc == docs["keeper"]
        assert keeper_roll.detail.doc == docs["keeper"]

        async with env.read():
            all_events = await env.repos.game_events.visible(game.id, None)
        scene_events = [e for e in all_events if e.kind == "scene"]
        assert [(e.text, e.detail.doc) for e in scene_events] == [("", docs["tavern"]), ("", None)]
        mara_roll = next(e for e in all_events if e.kind == "roll" and e.author_seat_id == mara.id)
        assert mara_roll.detail.doc == docs["mara"]

        # Exercise AI GM tools: update_scene(place=...) by path, name, clear; give_clue(doc=...).
        index = documents_by_path(version.content)
        assert "Places/Harbor Tavern" in index
        tools = TurnTools(
            await games.game(game.id),
            gm,
            version.content,
            tables,
            rules,
            env.write,
            0,
            EventVisibility(kind="scene"),
            all_events[-1].seq,
        )
        deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=gm.id), config=AgentsConfig())
        await tools.update_scene(deps, title="The Hearth", place="Places/Harbor Tavern")
        assert (await games.game(game.id)).scene == Scene(title="The Hearth", place=docs["tavern"])
        # Omitting place preserves the current place.
        await tools.update_scene(deps, time="Midnight")
        assert (await games.game(game.id)).scene == Scene(title="The Hearth", time="Midnight", place=docs["tavern"])
        # Empty string clears place.
        await tools.update_scene(deps, place="")
        assert (await games.game(game.id)).scene == Scene(title="The Hearth", time="Midnight", place=None)
        # Unknown doc raises ValidationError so the model can correct itself.
        with pytest.raises(ValidationError):
            await tools.update_scene(deps, place="No Such Room")
        # give_clue resolves doc by name and attaches to the reveal event only.
        await tools.give_clue(deps, title="Letter", text="The wax is unbroken.", doc="Wax Letter", seats=["Mara"])
        async with env.read():
            reveals = [e for e in await env.repos.game_events.visible(game.id, mara.id) if e.kind == "reveal"]
        assert reveals[-1].detail.doc == docs["letter"]
    finally:
        await env.db.dispose()


async def test_opening_uses_the_location_picture_instead_of_the_caption_only_title_page(tmp_path):
    env, games, tables, rules, game, version, seats, docs, assets = await _fixture(tmp_path)
    try:
        modules = await env.load(ModuleService)
        entities = await env.load(EntityService)
        async with env.write():
            # Like Spring Pavilion, the public opening mentions several places and its illustrations reach the
            # GM only as captions. Its cover is separate from the inn's own location picture.
            await entities.update_entity(
                version.content.front_page_id,
                body_markdown=(
                    "Two travelers meet at Harbor Tavern.\n\n"
                    f"![The distant vault](asset:{assets['vault'].id})\n\n"
                    f"![The tavern hearth](asset:{assets['tavern'].id})"
                ),
                avatar_ref=assets["vault"].id,
            )
            opening = await modules.save_version(game.module_id)
            game = await games.open(opening.id)
            seats = {s.name: s for s in await env.repos.seats.for_game(game.id)}
        tools = TurnTools(
            game, seats["GM"], opening.content, tables, rules, env.write, 0, EventVisibility(kind="scene"), 0
        )
        deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=seats["GM"].id), config=AgentsConfig())
        page = json.loads(await tools.read_doc(deps, "Title Page"))
        assert "[image: The tavern hearth]" in page["body"]
        assert "med_" not in json.dumps(page)
        env.events.clear()
        with pytest.raises(ValidationError, match="title page.*location document"):
            await tools.update_scene(deps, title="The Hearth", place="Title Page", add_members=["Oren"])
        assert (await games.game(game.id)).scene == Scene()
        assert not (await games.seat(game.id, seats["Oren"].id)).on_scene
        assert env.events == []
        assert page["is_front_page"] is True

        location = json.loads(await tools.read_doc(deps, "Places/Harbor Tavern"))
        assert location["has_avatar"] is True
        await tools.update_scene(deps, title="The Hearth", place="Places/Harbor Tavern")
        async with env.read():
            view = await games.view(game.id, seats["Mara"])
        assert view.scene_place == docs["tavern"]
        assert view.scene_place != opening.content.front_page_id
        assert view.images[view.scene_place].key == assets["tavern"].blob_ref
        assert opening.content.front_page_id not in view.images
    finally:
        await env.db.dispose()


@pytest.mark.parametrize(
    "repeat",
    [
        {},
        {"title": " The Hearth ", "time": " Midnight "},
        {"place": "Places/Harbor Tavern"},
        {"place": "Harbor Tavern", "image": "avatar"},
        {"add_members": ["Mara"], "remove_members": ["Oren"]},
    ],
)
async def test_repeated_scene_write_preserves_the_image_and_does_not_wake_the_director(tmp_path, repeat):
    env, games, tables, rules, game, version, seats, docs, assets = await _fixture(tmp_path)
    try:
        tools = TurnTools(
            game, seats["GM"], version.content, tables, rules, env.write, 0, EventVisibility(kind="scene"), 0
        )
        deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=seats["GM"].id), config=AgentsConfig())
        await tools.update_scene(deps, title="The Hearth", time="Midnight", place="Harbor Tavern", image="avatar")
        before = await games.game(game.id)
        env.events.clear()

        # Repetitions have distinct tool keys, so this checks semantic no-ops rather than retry deduplication.
        await tools.update_scene(deps, **repeat)
        await tools.update_scene(deps, **repeat)
        assert (await games.game(game.id)) == before
        async with env.read():
            scenes = await env.repos.game_events.visible(game.id, None, kinds=("scene",))
        assert len(scenes) == 1
        assert before.scene == Scene(
            title="The Hearth", time="Midnight", place=docs["tavern"], image=assets["tavern"].id
        )
        # GameRoom subscribes to both of these events to trigger its Director lane.
        assert not any(isinstance(event, (GameUpdated, GameEventAppended)) for event in env.events)
    finally:
        await env.db.dispose()


@pytest.mark.parametrize("clear", [{"place": ""}, {"place": "", "image": ""}, {"image": ""}])
async def test_one_tool_call_clears_sticky_visuals_and_repeated_clears_are_silent(tmp_path, clear):
    env, games, tables, rules, game, version, seats, docs, _assets = await _fixture(tmp_path)
    try:
        tools = TurnTools(
            game, seats["GM"], version.content, tables, rules, env.write, 0, EventVisibility(kind="scene"), 0
        )
        deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=seats["GM"].id), config=AgentsConfig())
        await tools.update_scene(deps, title="The Hearth", time="Midnight", place="Harbor Tavern", image="avatar")
        reply = await tools.update_scene(deps, **clear)
        cleared = await games.game(game.id)
        expected_place = None if "place" in clear else docs["tavern"]
        assert cleared.scene == Scene(title="The Hearth", time="Midnight", place=expected_place)
        async with env.read():
            scenes = await env.repos.game_events.visible(game.id, None, kinds=("scene",))
        assert len(scenes) == 2
        assert scenes[-1].detail.doc == expected_place and scenes[-1].detail.image is None

        env.events.clear()
        await tools.update_scene(deps, **clear)
        await tools.update_scene(deps, image="")
        assert (await games.game(game.id)) == cleared
        assert env.events == []
        async with env.read():
            assert len(await env.repos.game_events.visible(game.id, None, kinds=("scene",))) == 2
        expected_visuals = (
            "place: none, image: none" if expected_place is None else "place: Harbor Tavern, image: default"
        )
        assert expected_visuals in reply
    finally:
        await env.db.dispose()


async def test_a_voiced_extra_shows_a_portrait_only_for_an_exact_unique_name_alias_or_path(tmp_path):
    env, games, tables, rules, game, version, seats, docs, _assets = await _fixture(tmp_path)
    try:
        gm, quinn = seats["GM"], seats["Quinn"]
        async with env.read() as repos:
            start = await repos.game_events.last_seq(game.id)
        tools = TurnTools(
            await games.game(game.id),
            gm,
            version.content,
            tables,
            rules,
            env.write,
            start,
            EventVisibility(kind="scene"),
            start,
        )
        deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=gm.id), config=AgentsConfig())

        async def voiced(name: str) -> tuple[str | None, EntityId | None]:
            """Name this figure in a speak handoff, publish its voiced line and return what a player reads."""
            tools.handoff_plan = None
            await tools.handoff(deps, "speak", speakers=[name])
            assert tools.handoff_plan is not None
            (voice,) = tools.handoff_plan.speakers
            assert isinstance(voice, VoiceAction)
            async with env.write():
                await tables.queue_speakers(game.id, [voice])
                await tables.post_voice(game.id, voice, [("speech", f"A line from {name}.")])
            async with env.read() as repos:
                line = (await repos.game_events.visible(game.id, quinn.id, kinds=("speech",)))[-1]
            assert (line.author_seat_id, line.text) == (gm.id, f"A line from {name}.")
            return line.detail.voice, line.detail.doc

        async def portraits() -> set[EntityId]:
            async with env.read():
                return set((await games.view(game.id, quinn)).images)

        # A descriptive label is published as written and points at no document: the keeper stays unrevealed.
        hidden = {docs["keeper"], docs["ada"], docs["bea"]}
        assert await voiced("the stranger") == ("the stranger", None)
        assert await voiced("Keeper") == ("Keeper", None)
        assert await voiced("Bell Keeper's shadow") == ("Bell Keeper's shadow", None)
        # An alias two characters share identifies neither of them.
        assert await voiced("Twin") == ("Twin", None)
        # Another document's path reads as its name but is no portrait.
        assert await voiced("places/harbor tavern") == ("Harbor Tavern", None)
        assert not hidden & await portraits()
        # An exact unique name or alias, in any case, shows that character's portrait under the label given.
        assert await voiced("OLD LANTERN") == ("OLD LANTERN", docs["keeper"])
        assert await voiced("bell keeper") == ("bell keeper", docs["keeper"])
        assert await voiced("Ada") == ("Ada", docs["ada"])
        assert hidden & await portraits() == {docs["keeper"], docs["ada"]}

        # Seated cast is never voiced, by name or alias: an on-scene seat takes the floor itself, and an off-scene
        # one is refused with where it is.
        async with env.read() as repos:
            before = await repos.game_events.last_seq(game.id)
        tools.handoff_plan = None
        await tools.handoff(deps, "speak", speakers=["watch"])
        assert tools.handoff_plan.speakers == (SpeakAction(seat_id=seats["Mara"].id),)
        for name in ("Scribe", "oren"):
            tools.handoff_plan = None
            with pytest.raises(ValidationError, match="Oren is a seated character currently off scene"):
                await tools.handoff(deps, "speak", speakers=[name])
        async with env.read() as repos:
            assert await repos.game_events.last_seq(game.id) == before
        # The hidden seated NPC's portrait never reached the player through a refused line.
        assert docs["oren"] not in await portraits()
    finally:
        await env.db.dispose()


async def test_version_avatar_cache_reuses_frozen_map_while_focus_updates_stay_fresh(tmp_path):
    env, games, _tables, _rules, game, version, seats, docs, assets = await _fixture(tmp_path)
    try:
        async with env.read():
            first = await games.view(game.id, seats["Mara"])
        assert version.id in games._version_avatars
        assert first.images[docs["mara"]].face == "face-200-60-400"

        # Update the asset's face box: cached version map stays, new focus is reflected on next view().
        async with env.write() as repos:
            await repos.media_assets.update_meta(assets["mara"].id, focus=FaceFocus(x=120, y=80, s=300))
        async with env.read():
            second = await games.view(game.id, seats["Mara"])
        assert second.images[docs["mara"]].face == "face-120-80-300"
    finally:
        await env.db.dispose()
