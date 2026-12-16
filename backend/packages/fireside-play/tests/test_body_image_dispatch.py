"""Play-model image projection across all 9 entry points and viewer-scoped GM document-image dispatch."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from fireside_kernel.errors import ValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.tools import TurnDeps
from fireside_models.ids import EntityId, MediaAssetId, RuleSnapshotId, stable_id
from fireside_models.llm import CallContext
from fireside_models.media import MediaAsset, MediaProvenance
from fireside_models.play import EventVisibility
from fireside_models.rule import RuleDocument, RuleSnapshot, rule_fingerprint
from fireside_models.world import CharacterMeta, Entity, TreeNode, WorldEdition, WorldSnapshot
from fireside_authoring.service.modules import ModuleService
from fireside_play.service.agent_tools import TurnTools
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.worlds import WorldService


def _deps() -> TurnDeps:
    return TurnDeps(role="gm", ctx=CallContext(), config=AgentsConfig())


async def _add_image_asset(env, world_id, asset_id: str, digest_char: str) -> MediaAssetId:
    mid = MediaAssetId(asset_id)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    asset = MediaAsset(
        id=mid,
        world_id=world_id,
        kind="image",
        role="scene",
        blob_ref=digest_char * 64,
        mime="image/png",
        size_bytes=512,
        width=800,
        height=600,
        title=asset_id,
        provenance=MediaProvenance(kind="uploaded"),
        created_at=now,
        updated_at=now,
    )
    await env.repos.media_assets.add(asset)
    return mid


async def _build_fixture(bench):
    env = bench.env
    worlds = await env.load(WorldService)
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    games = bench.games
    table = bench.table
    turns = bench.turns
    rules = turns.rule_tool_service

    async with env.write():
        ws = await modules.create(
            title="Winter Watch",
            seed="Storm approaches.\n\n![Premise Storm](asset:med_premise01)\n\n![](https://secret.example/banner.png)",
        )
        wid = ws.world.id
        mara_body_img = await _add_image_asset(env, wid, "med_marabody01", "1")
        tavern_avatar = await _add_image_asset(env, wid, "med_tavernav01", "2")
        tavern_snow = await _add_image_asset(env, wid, "med_snow01", "3")
        tavern_brawl = await _add_image_asset(env, wid, "med_brawl01", "4")
        clue_img = await _add_image_asset(env, wid, "med_clue01", "5")
        world_img = await _add_image_asset(env, wid, "med_world01", "6")
        rule_img = await _add_image_asset(env, wid, "med_rule01", "7")

        mara = await entities.create_entity(
            wid,
            name="Mara",
            doc_type="character",
            body_markdown=f"Watch officer.\n\n![Silver Badge](asset:{mara_body_img})\n",
            meta=CharacterMeta(seat="player"),
        )
        quinn = await entities.create_entity(
            wid,
            name="Quinn",
            doc_type="character",
            body_markdown="Harbor merchant.",
            meta=CharacterMeta(seat="player"),
        )
        tavern = await entities.create_entity(
            wid,
            name="Tavern",
            doc_type="text",
            avatar_ref=tavern_avatar,
            body_markdown=(
                f"Quiet hearth.\n\n![Snow night](asset:{tavern_snow})\n\n"
                f"![After brawl](asset:{tavern_brawl})\n\n"
                f"Inline ![Inline Sigil](https://cdn.example/sigil.png) and ![](asset:{clue_img}).\n"
            ),
        )
        secret_prop = await entities.create_entity(
            wid,
            name="Brass Key",
            doc_type="text",
            body_markdown=f"Engraved cipher.\n\n![Key closeup](asset:{clue_img})\n",
        )

        # Pinned world snapshot with body image
        atlas = await worlds.create_world(name="Harbor Atlas")
        atlas_doc = await entities.create_entity(
            atlas.id,
            name="Lighthouse",
            body_markdown=f"Coastal tower.\n\n![Fog Lantern](asset:{world_img})\n",
        )
        wsnap = WorldSnapshot(
            edition=WorldEdition(
                world_id=atlas.id, name=atlas.name, file_tree=(TreeNode(id=atlas_doc.id, kind="file"),)
            ),
            documents=(
                Entity(
                    id=atlas_doc.id,
                    container_id=atlas.id,
                    name=atlas_doc.name,
                    body_markdown=atlas_doc.body_markdown,
                ),
            ),
        )
        await env.repos.worlds.save_snapshot(wsnap)

        # Bound rule snapshot with core_markdown + rule doc body image
        rule_core_id = EntityId("ent_rule_core")
        rule_diag_id = EntityId("ent_rule_diag")
        rule_docs = (
            RuleDocument(
                id=rule_core_id,
                container_id=wid,
                name="Core",
                doc_type="text",
                attributes={"core": True},
                body_markdown=f"Core rules.\n\n![Dice Chart](asset:{rule_img})\n",
                path="Core",
            ),
            RuleDocument(
                id=rule_diag_id,
                container_id=wid,
                name="Flanking",
                doc_type="text",
                body_markdown=f"Tactical grid.\n\n![Flanking Diagram](asset:{rule_img})\n",
                path="Combat/Flanking",
            ),
        )
        rule_tree = (TreeNode(id=rule_core_id, kind="file"), TreeNode(id=rule_diag_id, kind="file"))
        fp = rule_fingerprint("testrules", "Test Rules", (), rule_tree, rule_docs)
        rsn = RuleSnapshot(
            id=RuleSnapshotId(stable_id("rsn", fp)),
            system="testrules",
            title="Test Rules",
            fingerprint=fp,
            doc_types=(),
            file_tree=rule_tree,
            documents=rule_docs,
        )
        await env.repos.rule_snapshots.archive(rsn)
        await env.sql(
            "INSERT INTO rules (system, world_id, title, doc_types_json, active_snapshot_id) VALUES (?, ?, ?, ?, ?)",
            ("testrules", wid, "Test Rules", "[]", rsn.id),
        )

        mod_row = await env.repos.modules.get(ws.module.id)
        assert mod_row is not None
        await env.repos.modules.save(mod_row.model_copy(update={"sources": (wsnap.binding,), "rules": "testrules"}))
        version = await modules.save_version(ws.module.id, label="v1")
        game = await games.open(version.id)
        seats = {s.name: s for s in await env.repos.seats.for_game(game.id)}
        await table.write_note(game.id, seats["Mara"].id, f"Note sketch ![Sketch](asset:{mara_body_img})")

    return {
        "env": env,
        "games": games,
        "table": table,
        "rules": rules,
        "turns": turns,
        "game": game,
        "seats": seats,
        "docs": {"mara": mara, "quinn": quinn, "tavern": tavern, "prop": secret_prop, "atlas_doc": atlas_doc},
        "wsnap": wsnap,
        "assets": {
            "mara_body": mara_body_img,
            "tavern_avatar": tavern_avatar,
            "tavern_snow": tavern_snow,
            "tavern_brawl": tavern_brawl,
            "clue": clue_img,
            "world": world_img,
            "rule": rule_img,
        },
    }


async def test_play_model_projection_strips_images_across_all_nine_entry_points(bench):
    fx = await _build_fixture(bench)
    env, games, table, rules, turns, game = fx["env"], fx["games"], fx["table"], fx["rules"], fx["turns"], fx["game"]
    seats = fx["seats"]
    async with env.read():
        content = (await games.version(game)).content

    gm_tools = TurnTools(
        game, seats["GM"], content, table, rules, turns.transaction, 0, EventVisibility(kind="scene"), 0
    )
    deps = _deps()

    # 1. read_doc on a module document
    read_doc = json.loads(await gm_tools.read_doc(deps, "Tavern"))
    assert "[image: Snow night]" in read_doc["body"]
    assert "[image: After brawl]" in read_doc["body"]
    assert "[image: Inline Sigil]" in read_doc["body"]
    assert "[image]" in read_doc["body"]
    assert read_doc["images"] == ["Snow night", "After brawl"]
    assert "med_" not in json.dumps(read_doc) and "https://" not in json.dumps(read_doc)
    read_plain = json.loads(await gm_tools.read_doc(deps, "Quinn"))
    assert "images" not in read_plain

    # 2. read_doc on a bound world document by its canonical path; legacy world: qualifier is refused
    world_name = fx["wsnap"].binding.name
    read_world = json.loads(await gm_tools.read_doc(deps, f"{world_name}/Lighthouse"))
    assert "[image: Fog Lantern]" in read_world["body"]
    assert "med_" not in read_world["body"]
    with pytest.raises(ValidationError, match="No document"):
        await gm_tools.read_doc(deps, f"world:{world_name}/Lighthouse")

    # 3. read_doc on a seated character replaces the retired seat inspection
    inspected = json.loads(await gm_tools.read_doc(deps, "Mara"))
    assert "[image: Silver Badge]" in inspected["body"] and "med_" not in inspected["body"]
    assert inspected["seat"] == {"on_scene": True, "controller": "ai"}

    # 4. read_doc on a bound rule document by its canonical path; legacy rule: qualifier is refused
    rule_doc = json.loads(await gm_tools.read_doc(deps, "Combat/Flanking"))
    assert "[image: Flanking Diagram]" in rule_doc["body"]
    assert "med_" not in rule_doc["body"]
    with pytest.raises(ValidationError, match="No document"):
        await gm_tools.read_doc(deps, "rule:Combat/Flanking")

    # 5 & 6. premise + core_rules in the frozen GM instructions
    narrator_instructions = await turns.narrator_instructions(game, content, list(seats.values()))
    assert "[image: Premise Storm]" in narrator_instructions
    assert "[image: Dice Chart]" in narrator_instructions
    assert "med_premise01" not in narrator_instructions
    assert "med_rule01" not in narrator_instructions
    assert "secret.example" not in narrator_instructions

    # 7. AI seat document in the frozen seat instructions
    mara_instructions = turns._seat_instructions(seats["Mara"], content)
    assert "[image: Silver Badge]" in mara_instructions
    assert "med_marabody01" not in mara_instructions

    # 8. search_docs matches a module document by its image labels, never by a raw asset ID or URL
    async def found(query: str) -> list[dict[str, str]]:
        return json.loads(await gm_tools.search_docs(deps, query))["results"]

    async def refs(query: str) -> list[str]:
        return [row["ref"] for row in await found(query)]

    assert await refs("Snow night") == ["Tavern"]
    assert await refs("med_snow01") == []
    assert await refs("snow01") == []
    assert await refs("cdn.example") == []

    # 9. search_docs matches a bound world document the same way
    assert await refs("Fog Lantern") == [f"{world_name}/Lighthouse"]
    assert await refs("med_world01") == []

    # Bonus: the bound rules never leak or match a raw asset ID either, and no excerpt shows one
    assert await refs("Flanking Diagram") == ["Combat/Flanking"]
    assert await refs("med_rule01") == []
    shown = json.dumps([*await found("Snow night"), *await found("Fog Lantern"), *await found("Flanking Diagram")])
    assert "med_" not in shown and "https://" not in shown and "[image: Snow night]" in shown


async def test_viewer_scoped_body_images_and_gm_dispatch_with_audience_isolation(bench):
    fx = await _build_fixture(bench)
    env, games, table, rules, turns, game = fx["env"], fx["games"], fx["table"], fx["rules"], fx["turns"], fx["game"]
    seats = fx["seats"]
    assets = fx["assets"]
    async with env.read():
        content = (await games.version(game)).content

    # Before dispatch: body images never enter GameView.images; SeatDetail.images is strictly scoped to own seat.
    async with env.read():
        mara_initial = await games.view(game.id, seats["Mara"])
        quinn_initial = await games.view(game.id, seats["Quinn"])
        gm_initial = await games.view(game.id, seats["GM"])

    assert mara_initial.images == {}
    assert mara_initial.me is not None and set(mara_initial.me.images) == {assets["mara_body"]}
    assert quinn_initial.me is not None and quinn_initial.me.images == {}
    assert assets["mara_body"] not in quinn_initial.images
    assert assets["tavern_snow"] not in mara_initial.images
    assert assets["clue"] not in mara_initial.images
    assert gm_initial.gm is not None
    gm_seat_imgs = {s.name: set(s.images) for s in gm_initial.gm.seats}
    assert gm_seat_imgs["Mara"] == {assets["mara_body"]}
    assert gm_seat_imgs["Quinn"] == set()

    gm_tools = TurnTools(
        game, seats["GM"], content, table, rules, turns.transaction, 0, EventVisibility(kind="scene"), 0
    )
    deps = _deps()

    # Raw asset IDs are rejected on GM tools.
    with pytest.raises(ValidationError, match="not by asset ID"):
        await gm_tools.update_scene(deps, place="Tavern", image=assets["tavern_snow"])
    with pytest.raises(ValidationError, match="not by asset ID"):
        await gm_tools.give_clue(deps, doc=assets["tavern_snow"])

    # Put only Mara on scene (Quinn is away) and dispatch Tavern body image "Snow night" as scene background.
    picked = await gm_tools.update_scene(
        deps, title="Winter Tavern", place="Tavern", image="Snow night", remove_members=["Quinn"]
    )
    assert "Snow night" in picked and "med_" not in picked
    async with env.read():
        seats = {s.name: s for s in await env.repos.seats.for_game(game.id)}
        mara_view = await games.view(game.id, seats["Mara"])
        quinn_view = await games.view(game.id, seats["Quinn"])
    assert mara_view.scene_place == fx["docs"]["tavern"].id
    assert mara_view.scene_image == assets["tavern_snow"]
    assert assets["tavern_snow"] in mara_view.images
    assert assets["tavern_brawl"] not in mara_view.images
    # Away Quinn receives neither scene_image nor its ImageView!
    assert quinn_view.scene_place is None
    assert quinn_view.scene_image is None
    assert assets["tavern_snow"] not in quinn_view.images

    # Switch scene visual state by label without repeating place -> resolves against current scene.place!
    switched = await gm_tools.update_scene(deps, image="After brawl")
    assert "After brawl" in switched and "med_" not in switched
    async with env.read():
        mara_after_brawl = await games.view(game.id, seats["Mara"])
    assert mara_after_brawl.scene_image == assets["tavern_brawl"]
    assert assets["tavern_brawl"] in mara_after_brawl.images

    # Clear scene image override -> reverts to place avatar (scene_image is None) and reminds available labels.
    reverted = await gm_tools.update_scene(deps, image="")
    assert "default" in reverted and "Snow night" in reverted and "After brawl" in reverted and "med_" not in reverted
    async with env.read():
        mara_reverted = await games.view(game.id, seats["Mara"])
    assert mara_reverted.scene_place == fx["docs"]["tavern"].id
    assert mara_reverted.scene_image is None

    # A public clue shows an image from a pinned world snapshot document in the story (only Mara is on scene).
    await gm_tools.give_clue(deps, doc="Lighthouse", image="Fog Lantern", text="A pale beam pierces the mist.")
    # A public clue shows an image from a bound rule document by 1-based index.
    await gm_tools.give_clue(deps, doc="Combat/Flanking", image="1", text="Positions around the stairwell.")
    async with env.read():
        mara_story = await games.view(game.id, seats["Mara"])
        quinn_story = await games.view(game.id, seats["Quinn"])
    assert assets["world"] in mara_story.images
    assert assets["rule"] in mara_story.images
    assert assets["world"] not in quinn_story.images
    assert assets["rule"] not in quinn_story.images

    # Private clue with body image to Quinn only: Quinn + GM see it, Mara does not.
    await gm_tools.give_clue(
        deps, seats=["Quinn"], title="Engraved Key", text="A cold brass key.", doc="Brass Key", image="Key closeup"
    )
    async with env.read():
        mara_after_clue = await games.view(game.id, seats["Mara"])
        quinn_after_clue = await games.view(game.id, seats["Quinn"])
        gm_after_clue = await games.view(game.id, seats["GM"])
    assert assets["clue"] not in mara_after_clue.images
    assert assets["clue"] in quinn_after_clue.images
    assert assets["clue"] in gm_after_clue.images


async def test_a_clue_from_a_world_document_with_several_images_shows_one_only_when_it_is_named(bench):
    env = bench.env
    worlds = await env.load(WorldService)
    entities = await env.load(EntityService)
    modules = await env.load(ModuleService)
    module_id = bench.seeded.module_id
    async with env.write():
        atlas = await worlds.create_world(name="Harbor Atlas")
        soundings = await _add_image_asset(env, atlas.id, "med_soundings01", "8")
        tides = await _add_image_asset(env, atlas.id, "med_tides01", "9")
        await entities.create_entity(
            atlas.id,
            name="Harbor Chart",
            body_markdown=(
                f"Depths of the cove.\n\n![Cove soundings](asset:{soundings})\n\n![Tide table](asset:{tides})\n"
            ),
        )
        workspace = await modules.get(module_id)
        await modules.update(module_id, expected_revision=workspace.module.revision, library_world_ids=(atlas.id,))
        version = await modules.save_version(module_id)
        game = await bench.games.open(version.id)
    bench.opened.append(game.id)
    seats = await bench.seats(game.id)
    async with env.read() as repos:
        content = (await bench.games.version(game)).content
        visibility = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game.id)
    tools = TurnTools(
        game,
        seats["GM"],
        content,
        bench.table,
        bench.turns.rule_tool_service,
        bench.turns.transaction,
        last,
        visibility,
        last,
    )
    deps = _deps()

    # Asked for no image, the clue goes out with its text alone: none of the world document's images is picked.
    await tools.give_clue(deps, title="Shoals", text="The cove shoals at low tide.", doc="Harbor Chart")
    # An image named by index or by label still shows.
    await tools.give_clue(deps, text="The tide turns at dusk.", doc="Harbor Chart", image="2")
    await tools.give_clue(deps, text="Depths in fathoms.", doc="Harbor Chart", image="Cove soundings")
    async with env.read() as repos:
        reveals = [event for event in await repos.game_events.visible(game.id, None) if event.kind == "reveal"]
    assert [(event.text, event.detail.doc, event.detail.image) for event in reveals] == [
        ("The cove shoals at low tide.", None, None),
        ("The tide turns at dusk.", None, tides),
        ("Depths in fathoms.", None, soundings),
    ]
