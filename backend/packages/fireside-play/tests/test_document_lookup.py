"""The table's document lookup: one search over everything a game binds, and references that take no prefix."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

import pytest
from fireside_kernel.errors import ValidationError
from sqlalchemy import text

from fireside_agents.config import AgentsConfig
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import TurnDeps
from fireside_llm._pai import _TestModelFunction, get_current_metering
from fireside_llm.testing import TestProviderControl
from fireside_models.ids import EntityId, MediaAssetId
from fireside_models.llm import CallContext, Purpose
from fireside_models.media import MediaAsset, MediaProvenance
from fireside_models.module import ModuleContent
from fireside_models.play import Game, Seat
from fireside_models.world import TreeNode, WorldSource
from fireside_authoring.service.modules import ModuleService
from fireside_play.service.agent_tools import TurnTools
from fireside_authoring.service.rules import RuleService, parse_rule_folder
from fireside_store.orm.session import get_current_session
from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.references import WorldReferenceService
from fireside_authoring.service.worlds import WorldService
from tests.support.cjk import (
    AT,
    CHECK,
    COUNTER,
    DISADVANTAGE,
    HIDDEN,
    PERCEPTION,
    ROLL,
    RULE_LABEL,
    SILVER_NOTE,
    UNDER,
    WHEN,
    WIDE_COLON,
    WORLD_LABEL,
)
from tests.support.prompts import frozen_reference
from tests.support.public_output import narration

RULES = (
    (
        "rule.md",
        "---\nsystem: harbor-rules\ntitle: Harbor Rules\ndoc_types:\n"
        "  - {key: creature, label: Creature, description: A stat block}\n"
        "  - {key: item, label: Item}\n"
        "  - {key: spell, label: Spell}\n---\n",
    ),
    (
        "Playing the Game/D20 Tests.md",
        "---\nattributes: {core: true}\n---\nRoll a d20 and add the modifier. A lit lantern lets a failed test be "
        "rolled again.",
    ),
    ("Combat.md", "Initiative, turns and the lantern rule."),
    (f"{PERCEPTION}{CHECK}.md", f"{HIDDEN}{WHEN}{ROLL}D20"),
)
BUOYS = 16


@dataclass(frozen=True)
class Table:
    game: Game
    seats: dict[str, Seat]
    tools: TurnTools
    deps: TurnDeps
    source: WorldSource
    ids: dict[str, EntityId]

    async def found(self, query: str, doc_type: str | None = None) -> dict:
        return json.loads(await self.tools.search_docs(self.deps, query, doc_type))

    async def refs(self, query: str, doc_type: str | None = None) -> list[str]:
        return [row["ref"] for row in (await self.found(query, doc_type))["results"]]

    async def read(self, ref: str) -> dict:
        return json.loads(await self.tools.read_doc(self.deps, ref))

    async def listed(self, **filters) -> dict:
        return json.loads(await self.tools.list_docs(self.deps, **filters))

    async def refused(self, ref: str) -> ValidationError:
        with pytest.raises(ValidationError) as error:
            await self.tools.read_doc(self.deps, ref)
        return error.value


async def _tools(bench, game_id, *, role=None, doc_types: tuple[str, ...] = ()) -> TurnTools:
    seat = (await bench.seats(game_id))["GM"]
    async with bench.env.read() as repos:
        game = await bench.games.game(game_id)
        content = (await bench.games.version(game)).content
        vis = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game_id)
    turns = bench.turns
    return TurnTools(
        game,
        seat,
        content,
        bench.table,
        turns.rule_tool_service,
        turns.transaction,
        last,
        vis,
        last,
        role=role,
        doc_types=doc_types,
    )


async def _avatar(bench, world_id) -> MediaAssetId:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    asset = MediaAsset(
        id=MediaAssetId("med_harbormap01"),
        world_id=world_id,
        kind="image",
        role="scene",
        blob_ref="a" * 64,
        mime="image/png",
        size_bytes=512,
        width=800,
        height=600,
        title="Harbor Map",
        provenance=MediaProvenance(kind="uploaded"),
        created_at=now,
        updated_at=now,
    )
    await bench.env.repos.media_assets.add(asset)
    return asset.id


async def _library_table(bench) -> Table:
    """A table whose adventure binds a world and a rule set, rewrites one world document and refers to another."""
    env = bench.env
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    worlds = await env.load(WorldService)
    module_id, world_id = bench.seeded.module_id, bench.seeded.world_id
    ids: dict[str, EntityId] = {}
    async with env.write() as repos:
        installed_rule = await (await env.load(RuleService)).install(parse_rule_folder(RULES))
        rule_snapshot = await repos.rule_snapshots.get(installed_rule.active_snapshot_id)
        for doc in rule_snapshot.documents:
            ids[f"rule:{doc.path}"] = doc.id
        lore = await worlds.create_world(name="Harbor Lore", rules="harbor-rules")
        for name, fields in (
            ("Beacon", {"aliases": ("Lighthouse",), "body_markdown": "The beacon burns whale oil through the night."}),
            (
                "Sea Serpent",
                {
                    "doc_type": "creature",
                    "attributes": {"hp": 30},
                    "summary": "A coiled terror of the deep.",
                    "body_markdown": "It hunts by the harbor lantern.",
                },
            ),
            (SILVER_NOTE, {"doc_type": "item", "body_markdown": f"{SILVER_NOTE}{HIDDEN}{AT}{COUNTER}{UNDER}"}),
            ("Combat", {"body_markdown": "How the harbor guard fights."}),
            ("Pier", {"body_markdown": "Planks over black water."}),
            *((f"Buoy {n}", {"body_markdown": "A bell buoy."}) for n in range(1, BUOYS + 1)),
        ):
            ids[f"world:{name}"] = (await entities.create_entity(lore.id, name=name, **fields)).id

        world = await worlds.get_world(world_id)
        folder = TreeNode(id="dir_scenes", kind="folder", name="Scenes")
        await worlds.update_world(world_id, file_tree=(folder, *world.file_tree))
        watch = f"{PERCEPTION}{DISADVANTAGE}. The watch carries a lantern."
        ids["Night Watch"] = (
            await entities.create_entity(world_id, name="Night Watch", body_markdown=watch, parent_id=folder.id)
        ).id
        ids["Lantern"] = (
            await entities.create_entity(
                world_id, name="Lantern", summary="Brass and glass." + "x" * 100, body_markdown="Brass and glass."
            )
        ).id
        ids["Harbor Map"] = (
            await entities.create_entity(
                world_id,
                name="Harbor Map",
                avatar_ref=await _avatar(bench, world_id),
                body_markdown="A chart of the coves.\n\n![Cove sketch](asset:med_harbormap01)\n",
            )
        ).id

        workspace = await modules.get(module_id)
        bound = await modules.update(
            module_id,
            expected_revision=workspace.module.revision,
            rules="harbor-rules",
            library_world_ids=(lore.id,),
        )
        (source,) = bound.module.sources
        references = await env.load(WorldReferenceService)
        beacon = await references.bind(world_id, source.snapshot_id, ids["world:Beacon"])
        await entities.update_entity(beacon.id, body_markdown="The beacon is dark tonight.")
        ids["Beacon"] = beacon.id
        ids["Pier"] = (await references.bind(world_id, source.snapshot_id, ids["world:Pier"])).id
        version = await modules.save_version(module_id)
        game = await bench.games.open(version.id, plans=(bench.me(),))
    bench.opened.append(game.id)
    seats = await bench.seats(game.id)
    deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=seats["GM"].id), config=AgentsConfig())
    return Table(game=game, seats=seats, tools=await _tools(bench, game.id), deps=deps, source=source, ids=ids)


async def _everything(bench, game_id) -> dict[str, object]:
    """Every row a tool call could change: the game, its seats, events, runtime state, sessions and the index."""
    async with bench.env.read() as repos:
        session = get_current_session()
        indexed = await session.execute(text("SELECT count(*), max(rowid) FROM snapshot_document_fts"))
        sessions = await session.execute(text("SELECT * FROM seat_agent_sessions ORDER BY seat_id"))
        messages = await session.execute(text("SELECT * FROM seat_agent_messages ORDER BY seat_id, position"))
        instructions = await session.execute(text("SELECT * FROM seat_agent_instructions ORDER BY seat_id, key"))
        return {
            "game": (await bench.games.game(game_id)).model_dump(),
            "seats": [seat.model_dump() for seat in await repos.seats.for_game(game_id)],
            "events": [event.model_dump() for event in await repos.game_events.visible(game_id, None)],
            "state": [item.model_dump() for item in await repos.game_state.for_game(game_id)],
            "sessions": [tuple(row) for row in sessions],
            "messages": [tuple(row) for row in messages],
            "instructions": [tuple(row) for row in instructions],
            "index": tuple(indexed.one()),
        }


async def test_one_search_covers_the_adventure_its_worlds_and_its_rules_and_ranks_names_first(bench):
    table = await _library_table(bench)
    found = await table.found("lantern")
    assert set(found) == {"results"}
    assert all(set(row) == {"ref", "name", "doc_type", "excerpt"} for row in found["results"])
    rows = {row["ref"]: row for row in found["results"]}
    # The document named for the word comes first; the others only mention it, in whichever layer they are.
    assert found["results"][0] == {
        "ref": "Lantern",
        "name": "Lantern",
        "doc_type": "text",
        "excerpt": "Brass and glass." + "x" * 100,
    }
    rule_combat_id = table.ids["rule:Combat"]
    assert set(rows) == {
        "Lantern",
        "Scenes/Night Watch",
        "Harbor Lore/Sea Serpent",
        "Playing the Game/D20 Tests",
        rule_combat_id,
    }
    assert rows["Harbor Lore/Sea Serpent"] == {
        "ref": "Harbor Lore/Sea Serpent",
        "name": "Sea Serpent",
        "doc_type": "creature",
        "excerpt": "It hunts by the harbor lantern.",
    }
    assert rows["Playing the Game/D20 Tests"]["doc_type"] == rows[rule_combat_id]["doc_type"] == "rule"
    assert not any(ref.startswith(("rule:", "world:")) for ref in rows)
    assert "lit lantern lets a failed test" in rows["Playing the Game/D20 Tests"]["excerpt"]
    # An English phrase, in any case, finds the rule document named for it ahead of the one that mentions the die.
    assert await table.refs("D20 Tests") == ["Playing the Game/D20 Tests"]
    assert await table.refs("d20") == ["Playing the Game/D20 Tests", PERCEPTION + CHECK]
    # Every reference a search returns reads that document back.
    for query in ("lantern", "harbor", "combat", "pier", "buoy", SILVER_NOTE):
        for row in (await table.found(query))["results"]:
            read = await table.read(row["ref"])
            assert (read["name"], read["doc_type"]) == (row["name"], row["doc_type"]), row


async def test_chinese_material_is_found_by_term_phrase_and_single_character(bench):
    table = await _library_table(bench)
    # A two-character term: the world document named for it, and nothing that only shares one character.
    assert await table.refs(SILVER_NOTE) == [f"Harbor Lore/{SILVER_NOTE}"]
    assert await table.refs(PERCEPTION) == [PERCEPTION + CHECK, "Scenes/Night Watch"]
    assert await table.refs(DISADVANTAGE) == ["Scenes/Night Watch"]
    # A phrase written without spaces, and a single character from the middle of one.
    assert await table.refs(f"{HIDDEN}{AT}{COUNTER}{UNDER}") == [f"Harbor Lore/{SILVER_NOTE}"]
    assert set(await table.refs(HIDDEN)) == {f"Harbor Lore/{SILVER_NOTE}", PERCEPTION + CHECK}
    assert await table.refs(COUNTER[1]) == [f"Harbor Lore/{SILVER_NOTE}"]
    note = (await table.found(COUNTER))["results"][0]
    assert note["doc_type"] == "item" and COUNTER in note["excerpt"]
    # A Chinese rule document reads back without a prefix, and its name alone is enough.
    rule = await table.read(PERCEPTION + CHECK)
    assert (rule["doc_type"], rule["body"]) == ("rule", f"{HIDDEN}{WHEN}{ROLL}D20")


async def test_a_world_document_the_adventure_rewrites_or_refers_to_is_found_and_read_once(bench):
    table = await _library_table(bench)
    beacon = await table.found("beacon")
    assert beacon["results"] == [
        {"ref": "Beacon", "name": "Beacon", "doc_type": "text", "excerpt": "The beacon is dark tonight."}
    ]
    # What only the world's own text says is not found: the adventure's text stands for it.
    assert await table.refs("whale oil") == [] and await table.refs("dark tonight") == ["Beacon"]
    assert await table.refs("Lighthouse") == ["Beacon"]
    world = table.source
    for ref in (
        "Beacon",
        "Lighthouse",
        f"{world.name}/Beacon",
        f"{world.snapshot_id}/{table.ids['world:Beacon']}",
        table.ids["world:Beacon"],
        table.ids["Beacon"],
    ):
        assert (await table.read(ref))["body"] == "The beacon is dark tonight.", ref
    assert (await table.refused(f"world:{world.name}/Beacon")).message.startswith("No document")
    assert (await table.refused("world:Beacon")).message.startswith("No document")
    # A document the adventure refers to without changing it is one document too.
    assert await table.refs("planks") == ["Pier"]
    assert (await table.read(f"{world.name}/Pier"))["body"] == "Planks over black water."
    # Runtime values live on the adventure's document, whichever reference names it.
    async with bench.env.write():
        await bench.table.set_state(table.game.id, f"{world.name}/Beacon", "lit", False)
    assert (await table.read("Lighthouse"))["attributes"] == {"lit": False}


async def test_doc_type_keeps_one_type_and_an_unknown_one_lists_the_valid_types(bench):
    table = await _library_table(bench)
    assert set(await table.refs("harbor")) == {"Mara", "Quinn", "Tavern", "Harbor Map", "Harbor Lore/Sea Serpent"} | {
        "Harbor Lore/Combat"
    }
    assert set(await table.refs("harbor", "character")) == {"Mara", "Quinn"}
    assert await table.refs("harbor", "creature") == ["Harbor Lore/Sea Serpent"]
    assert await table.refs("harbor", " Creature ") == ["Harbor Lore/Sea Serpent"]
    assert set(await table.refs("lantern", "rule")) == {"Playing the Game/D20 Tests", table.ids["rule:Combat"]}
    assert await table.refs("lantern", "item") == []
    assert await table.refs(SILVER_NOTE, "item") == [f"Harbor Lore/{SILVER_NOTE}"]
    assert await table.refs("lantern", "  ") == await table.refs("lantern")
    # A layer is not a type, and neither is a type the rules define but no document has.
    for unknown in ("world", "module", "spell", "all"):
        with pytest.raises(ValidationError) as refused:
            await table.tools.search_docs(table.deps, "harbor", unknown)
        assert refused.value.message == (
            f"No document of this game has doc_type {unknown!r}. Its available_doc_types are: character, creature, "
            "item, text, rule. Pass one of them, or omit doc_type to search every type."
        )
        assert refused.value.details == {"available_doc_types": ["character", "creature", "item", "text", "rule"]}
    with pytest.raises(ValidationError, match="Supply search words"):
        await table.tools.search_docs(table.deps, "   ")


# ---------------------------------------------------------------- browsing the library

#: A rule package with no core document: no overview reaches any prefix, so its chapters are found by listing them.
PLAIN_RULES = (
    ("rule.md", "---\nsystem: plain-rules\ntitle: Plain Rules\n---\n"),
    ("Checks.md", "Roll two dice and add the skill."),
    ("Harm/Wounds.md", "Each wound costs one point."),
    ("Harm/Healing.md", "Rest heals one wound a night."),
)


async def test_list_docs_pages_through_the_adventure_its_worlds_and_its_rules_in_one_fixed_order(bench):
    table = await _library_table(bench)
    # The adventure's documents in its file tree's order, the rewritten Beacon and the referred Pier included.
    module = ["Title Page", "Mara", "Quinn", "Oren", "Tavern", "Scenes/Night Watch", "Lantern", "Harbor Map"]
    module += ["Beacon", "Pier"]
    # Then each bound world's documents by name, without the two the adventure holds now; then the rules' chapters
    # in their file tree's order.
    world = [*sorted(f"Harbor Lore/Buoy {n}" for n in range(1, BUOYS + 1)), "Harbor Lore/Combat"]
    world += ["Harbor Lore/Sea Serpent", f"Harbor Lore/{SILVER_NOTE}"]
    rule = ["Playing the Game/D20 Tests", table.ids["rule:Combat"], PERCEPTION + CHECK]
    everything = await table.listed(limit=50)
    assert [item["ref"] for item in everything["items"]] == [*module, *world, *rule]
    assert (everything["total"], everything["has_more"]) == (32, False)
    # Every ref reads the document it lists, the adventure's own text for a world document it rewrote.
    for item in everything["items"]:
        read = await table.read(item["ref"])
        assert (read["name"], read["doc_type"]) == (item["name"], item["doc_type"]), item
    assert (await table.read("Beacon"))["body"] == "The beacon is dark tonight."
    # Only a seated character carries its seat.
    assert [(item["ref"], item["seat"]) for item in everything["items"] if "seat" in item] == [
        ("Mara", "player"),
        ("Quinn", "player"),
        ("Oren", "npc"),
    ]
    assert all(set(item) <= {"ref", "name", "doc_type", "seat"} for item in everything["items"])

    # A page holds 30 documents unless asked otherwise, and pages of any size join into the same listing.
    first = await table.listed()
    assert (first["items"], first["total"], first["has_more"]) == (everything["items"][:30], 32, True)
    pages = [await table.listed(offset=offset, limit=7) for offset in range(0, 32, 7)]
    assert [item for page in pages for item in page["items"]] == everything["items"]
    assert [(page["total"], page["has_more"]) for page in pages] == [(32, True)] * 4 + [(32, False)]
    assert (
        await table.listed(offset=32) == await table.listed(offset=99) == {"items": [], "total": 32, "has_more": False}
    )

    # A scope keeps one layer and a doc_type one type, together or alone, each paged and counted on its own.
    for scope, refs in (("module", module), ("world", world), ("rule", rule)):
        layer = await table.listed(scope=scope, limit=50)
        assert ([item["ref"] for item in layer["items"]], layer["total"]) == (refs, len(refs)), scope
    assert await table.listed(doc_type="character") == {
        "items": [
            {"ref": "Mara", "name": "Mara", "doc_type": "character", "seat": "player"},
            {"ref": "Quinn", "name": "Quinn", "doc_type": "character", "seat": "player"},
            {"ref": "Oren", "name": "Oren", "doc_type": "character", "seat": "npc"},
        ],
        "total": 3,
        "has_more": False,
    }
    page = await table.listed(scope="module")
    assert (
        next(row["summary"] for row in page["items"] if row["ref"] == "Lantern")
        == ("Brass and glass." + "x" * 100)[:80]
    )
    texts = await table.listed(doc_type="text", scope="world", offset=2, limit=3)
    assert ([item["ref"] for item in texts["items"]], texts["total"], texts["has_more"]) == (world[2:5], 17, True)
    assert [item["ref"] for item in (await table.listed(doc_type="rule"))["items"]] == rule
    assert await table.listed(doc_type="creature", scope="module") == {"items": [], "total": 0, "has_more": False}
    assert await table.listed(doc_type=" Creature ") == await table.listed(doc_type="creature")
    assert await table.listed(doc_type="  ") == first
    # A type no document has, and a page out of bounds, are refused as search refuses them.
    with pytest.raises(ValidationError, match="Its available_doc_types are: character, creature, item, text, rule."):
        await table.listed(doc_type="spell")
    for page in ({"offset": -1}, {"limit": 0}, {"limit": 51}):
        with pytest.raises(ValidationError, match="Pass an offset of 0 or more and a limit from 1 to 50."):
            await table.listed(**page)


async def test_list_docs_is_offered_with_a_bounded_page_and_the_games_doc_types(bench):
    table = await _library_table(bench)
    keys = await _doc_type_keys(bench, table.game)
    tools = (await _tools(bench, table.game.id, doc_types=keys)).catalogue()
    listing = next(tool for tool in tools if tool.name == "list_docs")
    properties = listing.parameters["properties"]
    assert list(properties) == ["doc_type", "scope", "offset", "limit"]
    assert listing.parameters.get("required", []) == []
    assert properties["doc_type"]["anyOf"] == [{"enum": list(keys), "type": "string"}, {"type": "null"}]
    assert properties["scope"]["anyOf"] == [{"enum": ["module", "world", "rule"], "type": "string"}, {"type": "null"}]
    assert {key: properties["offset"][key] for key in ("type", "minimum", "default")} == {
        "type": "integer",
        "minimum": 0,
        "default": 0,
    }
    assert {key: properties["limit"][key] for key in ("type", "minimum", "maximum", "default")} == {
        "type": "integer",
        "minimum": 1,
        "maximum": 50,
        "default": 30,
    }
    # The argument model holds the page to those bounds and the filters to their values before the tool runs.
    host = ToolHost(tools, TurnDeps(role="gm", ctx=table.deps.ctx, config=AgentsConfig(), max_tool_calls=20))
    for arguments in ({"offset": -1}, {"limit": 0}, {"limit": 51}, {"scope": "rules"}, {"doc_type": "spell"}):
        reply = await host.call("list_docs", arguments)
        assert reply.is_error and reply.text.startswith("Tool list_docs failed with invalid arguments"), arguments
    reply = await host.call("list_docs", {"scope": "rule", "limit": 2})
    assert not reply.is_error, reply.text
    assert json.loads(reply.text)["has_more"] is True


async def test_a_rulebook_without_an_overview_is_browsed_by_chapter_and_an_extra_holds_no_seat(bench):
    env, module_id, world_id = bench.env, bench.seeded.module_id, bench.seeded.world_id
    modules = await env.load(ModuleService)
    async with env.write():
        await (await env.load(RuleService)).install(parse_rule_folder(PLAIN_RULES))
        workspace = await modules.get(module_id)
        await modules.update(module_id, expected_revision=workspace.module.revision, rules="plain-rules")
        ferryman = await (await env.load(EntityService)).create_entity(
            world_id, name="Ferryman", doc_type="character", body_markdown="He poles the ferry."
        )
        version = await modules.save_version(module_id)
        game = await bench.games.open(version.id, plans=(bench.me(),))
    bench.opened.append(game.id)
    seats = await bench.seats(game.id)
    async with env.read():
        content = (await bench.games.version(game)).content
        gm = frozen_reference(await bench.turns.narrator_instructions(game, content, list(seats.values())))
    # No chapter is core, so even the front-stage GM holds no core rules: its reference counts the chapters only.
    assert "core_rules" not in gm
    assert gm["library_counts"] == {
        "module": {"doc_types": {"character": 4, "text": 2}},
        "rule": {"title": "Plain Rules", "doc_types": {"rule": 3}},
    }
    tools = await _tools(bench, game.id)
    deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=seats["GM"].id), config=AgentsConfig())
    chapters = json.loads(await tools.list_docs(deps, scope="rule"))
    assert [item["ref"] for item in chapters["items"]] == ["Checks", "Harm/Wounds", "Harm/Healing"]
    for item, body in zip(chapters["items"], [body for path, body in PLAIN_RULES[1:]], strict=True):
        assert json.loads(await tools.read_doc(deps, item["ref"]))["body"] == body
    # An unseated character is an extra: listed with its type, it carries no seat and is not seated cast.
    cast = json.loads(await tools.list_docs(deps, doc_type="character"))
    assert [(item["ref"], item.get("seat")) for item in cast["items"]] == [
        ("Mara", "player"),
        ("Quinn", "player"),
        ("Oren", "npc"),
        ("Ferryman", None),
    ]
    assert ferryman.name not in {row["name"] for row in gm["seated_cast"]}


async def test_the_frozen_reference_keeps_its_size_however_many_documents_the_adventure_holds(bench):
    env, module_id, world_id = bench.env, bench.seeded.module_id, bench.seeded.world_id
    modules, entities = await env.load(ModuleService), await env.load(EntityService)
    references: list[str] = []
    for rooms in (0, 60):
        async with env.write():
            for n in range(rooms):
                await entities.create_entity(world_id, name=f"Room {n}", body_markdown="A bare room off the hall.")
            version = await modules.save_version(module_id)
            game = await bench.games.open(version.id, plans=(bench.me(),))
        bench.opened.append(game.id)
        seats = list((await bench.seats(game.id)).values())
        async with env.read():
            content = (await bench.games.version(game)).content
            references.append(await bench.turns.reference(game, content, seats))
    small, large = (json.loads(reference) for reference in references)
    # The adventure binds no world and no rules, so its counts name the module alone and nothing is core.
    assert list(small) == ["adventure", "premise", "seated_cast", "library_counts"]
    assert small["library_counts"] == {"module": {"doc_types": {"character": 3, "text": 2}}}
    # Sixty more documents change one count, not the size of the reference.
    assert large["library_counts"] == {"module": {"doc_types": {"character": 3, "text": 62}}}
    assert large | {"library_counts": small["library_counts"]} == small
    assert len(references[1]) - len(references[0]) == 1


@pytest.fixture
def advertised(monkeypatch) -> list[tuple[Purpose, str]]:
    """The tool definitions each request to the offline model carried, as JSON, with the request's purpose."""
    seen: list[tuple[Purpose, str]] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        seen.append(
            (
                get_current_metering().purpose,
                json.dumps([asdict(tool) for tool in info.function_tools], ensure_ascii=False),
            )
        )
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    return seen


def _definition(tools: str, name: str = "search_docs") -> dict:
    (tool,) = [tool for tool in json.loads(tools) if tool["name"] == name]
    return tool


def _speak(*names: str) -> str:
    return json.dumps({"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(names)}})


async def _doc_type_keys(bench, game: Game) -> tuple[str, ...]:
    async with bench.env.read():
        content = (await bench.games.version(game)).content
        return await bench.turns.rule_tool_service.doc_type_keys(game, content)


async def test_every_gm_beat_voice_fork_and_director_run_offer_the_games_doc_types_as_one_enum(bench, advertised):
    table = await _library_table(bench)
    game, mara = table.game, table.seats["Mara"]
    async with bench.env.read():
        content = (await bench.games.version(game)).content
        reference = json.loads(await bench.turns.reference(game, content, list(table.seats.values())))
    keys = await _doc_type_keys(bench, game)
    # The rule tools' fixed order: the types of the module and world documents by key, then rule for the rules. The
    # frozen reference counts the documents of the same types, scope by scope, and leaves the list to the schema.
    assert keys == ("character", "creature", "item", "text", "rule")
    assert {key for scope in reference["library_counts"].values() for key in scope["doc_types"]} == set(keys)
    assert "available_doc_types" not in reference
    beats = [_speak("the ferryman", "Mara"), narration("The ferry slides out of the fog."), _speak("Mara")]
    TestProviderControl.register_responder(
        Purpose.gm_turn, lambda messages, seed: beats.pop(0) if beats else narration("The bell tolls once.")
    )
    # The Director prepares the opening; the GM hands the floor to a figure it voices, then to the player.
    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "voice"]
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, speech="Who rang the bell?")
    assert await bench.step(game.id) == "gm"
    sent = {
        purpose: [tools for asked, tools in advertised if asked == purpose]
        for purpose in (Purpose.gm_prep, Purpose.gm_turn, Purpose.gm_voice)
    }
    assert (len(sent[Purpose.gm_prep]), len(sent[Purpose.gm_turn]), len(sent[Purpose.gm_voice])) == (1, 4, 1)
    # Both beats and the voice fork send one catalogue, byte for byte, so one cached prefix serves them all.
    assert len(set(sent[Purpose.gm_turn] + sent[Purpose.gm_voice])) == 1
    gm = _definition(sent[Purpose.gm_turn][0])
    # doc_type offers exactly the game's keys in their order, or null; only the open string's values change.
    open_tool = next(t for t in (await _tools(bench, game.id)).catalogue() if t.name == "search_docs")
    open_doc_type = open_tool.parameters["properties"]["doc_type"]
    assert open_doc_type["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert gm["parameters_json_schema"]["properties"]["doc_type"] == open_doc_type | {
        "anyOf": [{"enum": list(keys), "type": "string"}, {"type": "null"}]
    }
    assert gm["parameters_json_schema"]["required"] == ["query"]
    # list_docs filters by the same enum, and the Director's search and listing are the GM's.
    listing = _definition(sent[Purpose.gm_turn][0], "list_docs")
    assert (
        listing["parameters_json_schema"]["properties"]["doc_type"]["anyOf"]
        == gm["parameters_json_schema"]["properties"]["doc_type"]["anyOf"]
    )
    assert _definition(sent[Purpose.gm_prep][0]) == gm
    assert _definition(sent[Purpose.gm_prep][0], "list_docs") == listing


async def test_the_argument_model_refuses_a_doc_type_outside_the_games_keys_and_the_rule_tools_still_check_it(bench):
    table = await _library_table(bench)
    keys = await _doc_type_keys(bench, table.game)
    deps = TurnDeps(role="gm", ctx=table.deps.ctx, config=AgentsConfig(), max_tool_calls=20)
    host = ToolHost((await _tools(bench, table.game.id, doc_types=keys)).catalogue(), deps)

    async def refs(host: ToolHost, **doc_type: str | None) -> list[str]:
        reply = await host.call("search_docs", {"query": "harbor", **doc_type})
        assert not reply.is_error, reply.text
        return [row["ref"] for row in json.loads(reply.text)["results"]]

    # A key keeps its type; a null or omitted doc_type searches every type.
    assert await refs(host, doc_type="creature") == ["Harbor Lore/Sea Serpent"]
    every = await refs(host)
    assert await refs(host, doc_type=None) == every and len(every) == 6
    # Anything else, another spelling of a key or its label included, is refused by the argument model.
    for given in ("Creature", " creature", "world", "spell", ""):
        refused = await host.call("search_docs", {"query": "harbor", "doc_type": given})
        assert refused.is_error and refused.text == (
            "Tool search_docs failed with invalid arguments (1 error):\n"
            "- doc_type: Input should be 'character', 'creature', 'item', 'text' or 'rule' "
            f"[type=literal_error, input={json.dumps(given)}]"
        )
    # The rule tools still check the filter: with no keys doc_type stays open, so a label of a type reaches them
    # and keeps it, and a type no document has is refused with every valid key.
    unchecked = ToolHost((await _tools(bench, table.game.id)).catalogue(), deps)
    assert await refs(unchecked, doc_type=" Creature ") == ["Harbor Lore/Sea Serpent"]
    refused = await unchecked.call("search_docs", {"query": "harbor", "doc_type": "spell"})
    assert refused.is_error and refused.text.startswith(
        "Tool search_docs failed with ValidationError E_VALIDATION: No document of this game has doc_type 'spell'. "
        "Its available_doc_types are: character, creature, item, text, rule."
    )


async def test_material_without_document_types_leaves_doc_type_an_open_string(bench):
    game = await bench.open()
    rules = bench.turns.rule_tool_service
    async with bench.env.read():
        assert await rules.doc_type_keys(game, ModuleContent(title="Bare")) == ()
    # No keys never advertise an empty enum: doc_type is the open string a game's types would narrow.
    schemas = [
        json.dumps(
            next(t for t in (await _tools(bench, game.id, **given)).catalogue() if t.name == "search_docs").parameters
        )
        for given in ({}, {"doc_types": ()})
    ]
    assert schemas[0] == schemas[1] and '"enum"' not in schemas[0]
    narrowed = await _tools(bench, game.id, doc_types=await _doc_type_keys(bench, game))
    search = next(t for t in narrowed.catalogue() if t.name == "search_docs")
    assert search.parameters["properties"]["doc_type"]["anyOf"][0] == {"enum": ["character", "text"], "type": "string"}


async def test_a_search_says_when_it_found_nothing_only_part_of_the_query_or_too_much(bench):
    table = await _library_table(bench)
    assert await table.found("kraken") == {
        "results": [],
        "note": "Nothing matches. Try a name, an alias or fewer words.",
    }
    assert (await table.found("kraken", "creature"))["note"] == (
        "Nothing matches. Try a name, an alias or fewer words, or drop the doc_type filter."
    )
    partial = await table.found("serpent kraken")
    assert [row["ref"] for row in partial["results"]] == ["Harbor Lore/Sea Serpent"]
    assert partial["note"] == "No document has every word of the query; these have some of them."
    buoys = await table.found("buoy")
    assert len(buoys["results"]) == 15 and len({row["ref"] for row in buoys["results"]}) == 15
    assert buoys["note"] == "More documents match; add words or filter by doc_type to narrow them."
    assert "note" not in await table.found("buoy 7")


async def test_the_frozen_reference_names_the_cast_and_counts_the_library_and_never_changes_during_play(bench):
    table = await _library_table(bench)
    game, seats = table.game, list(table.seats.values())
    async with bench.env.read():
        content = (await bench.games.version(game)).content
        reference = await bench.turns.reference(game, content, seats)
        instructions = await bench.turns.narrator_instructions(game, content, seats)
    listed = json.loads(reference)
    assert list(listed) == ["adventure", "premise", "seated_cast", "library_counts", "core_rules"]
    assert listed["adventure"] == "The Midnight Letter"
    # Every seated character in seat order with the ref that reads its card; the GM's seat is not cast.
    assert listed["seated_cast"] == [
        {"name": "Mara", "role": "player", "ref": "Mara"},
        {"name": "Quinn", "role": "player", "ref": "Quinn"},
        {"name": "Oren", "role": "npc", "ref": "Oren"},
    ]
    # Each bound source with how many documents of each type it holds: a world document the adventure rewrites or
    # refers to counts once, as the adventure's, so the counts are the totals list_docs pages through.
    assert listed["library_counts"] == {
        "module": {"doc_types": {"character": 3, "text": 7}},
        "world": {"names": ["Harbor Lore"], "doc_types": {"creature": 1, "item": 1, "text": 17}},
        "rule": {"title": "Harbor Rules", "doc_types": {"rule": 3}},
    }
    for scope, counted in listed["library_counts"].items():
        assert (await table.listed(scope=scope))["total"] == sum(counted["doc_types"].values()), scope
    # The documents themselves are listed on demand, never in the prefix.
    for listed_elsewhere in ("Harbor Map", "Night Watch", "Buoy", "Sea Serpent", "directory", "Creature"):
        assert listed_elsewhere not in reference, listed_elsewhere
    assert reference in instructions
    # Play changes the table, never the frozen material: the prefix every later turn is cached under is the same.
    await table.found("lantern")
    await table.read("Sea Serpent")
    await table.tools.update_scene(table.deps, title="Night", place="Scenes/Night Watch", add_members=["Oren"])
    await table.tools.calculate(table.deps, "set_doc('Mara', 'hp', docs['Mara']['hp'] - 3)", "Arrow")
    await table.tools.give_clue(table.deps, title="Chart", text="Three coves.", doc="Harbor Map", image="avatar")
    async with bench.env.write():
        # The reference is derived from the snapshots themselves, so an index that lost its rows does not change it.
        await get_current_session().execute(text("DELETE FROM snapshot_document_fts"))
    async with bench.env.read():
        game = await bench.games.game(game.id)
        seats = list((await bench.seats(game.id)).values())
        assert await bench.turns.reference(game, content, seats) == reference
        assert await bench.turns.narrator_instructions(game, content, seats) == instructions
    # Reading by reference does not depend on the index either.
    assert (await table.read("Harbor Lore/Sea Serpent"))["attributes"] == {"hp": 30}
    assert await table.found("lantern") == {
        "results": [],
        "note": "Nothing matches. Try a name, an alias or fewer words.",
    }


async def test_the_director_reads_the_gms_reference_without_the_core_rules(bench):
    table = await _library_table(bench)
    game, seats = table.game, list(table.seats.values())
    async with bench.env.read():
        content = (await bench.games.version(game)).content
        gm = frozen_reference(await bench.turns.narrator_instructions(game, content, seats))
        director = frozen_reference(await bench.turns.director_instructions(game, content, seats))
    # The front-stage GM rules at the table with the core rules at hand; the Director reads a chapter when it needs one.
    assert gm["core_rules"] == (
        "# D20 Tests\n\nRoll a d20 and add the modifier. A lit lantern lets a failed test be rolled again."
    )
    assert director == {key: value for key, value in gm.items() if key != "core_rules"}


async def test_a_reference_that_fails_says_which_kind_of_failure_it_is_and_changes_nothing(bench):
    table = await _library_table(bench)
    before = await _everything(bench, table.game.id)

    # Legacy and translated prefixes are treated as plain unknown refs, never parsed or special-cased.
    localized = RULE_LABEL + WIDE_COLON + "D20 Tests"
    for prefixed_ref in (localized, WORLD_LABEL + WIDE_COLON + SILVER_NOTE, "module:Tavern", "rule:Combat"):
        prefixed = await table.refused(prefixed_ref)
        assert prefixed.message == (
            f"No document of this game matches {prefixed_ref!r}. Find it with search_docs(query) or list_docs, "
            "narrowing by doc_type when you know its type, then read it by the ref they return."
        )
        assert prefixed.details == {}
    assert (await table.read("D20 Tests"))["name"] == "D20 Tests"

    # A name two unrelated documents share: each choice comes with its canonical ref (unique path or document_id).
    rule_combat_id = table.ids["rule:Combat"]
    shared = await table.refused("Combat")
    choices = [{"ref": "Harbor Lore/Combat", "doc_type": "text"}, {"ref": rule_combat_id, "doc_type": "rule"}]
    assert shared.details == {"candidates": choices}
    assert shared.message == (
        "'Combat' matches 2 documents. Use the exact ref of the one you mean: " + json.dumps(choices) + "."
    )
    assert [(await table.read(choice["ref"]))["doc_type"] for choice in choices] == ["text", "rule"]
    assert (await table.read("Harbor Lore/Combat"))["body"] == "How the harbor guard fights."
    assert (await table.read(rule_combat_id))["body"] == "Initiative, turns and the lantern rule."

    # No such document: the way to find one, and nothing about what else exists.
    unknown = await table.refused("Kraken")
    assert unknown.message == (
        "No document of this game matches 'Kraken'. Find it with search_docs(query) or list_docs, narrowing by "
        "doc_type when you know its type, then read it by the ref they return."
    )
    assert unknown.details == {}

    # The tools that place a scene or attribute a clue refuse the same references the same way.
    for bad, reason in ((localized, "No document"), ("Combat", "matches 2 documents"), ("Kraken", "No document")):
        with pytest.raises(ValidationError, match=reason):
            await table.tools.update_scene(table.deps, title="Elsewhere", place=bad, add_members=["Oren"])
        with pytest.raises(ValidationError, match=reason):
            await table.tools.give_clue(table.deps, title="Found", text="A finding.", doc=bad, seats=["Mara"])
        with pytest.raises(ValidationError, match=reason):
            async with bench.env.write():
                await bench.table.set_state(table.game.id, bad, "hp", 1)
    assert await _everything(bench, table.game.id) == before


async def test_read_doc_reports_the_doc_type_and_whether_the_document_has_an_avatar(bench):
    table = await _library_table(bench)
    chart = await table.read("Harbor Map")
    assert set(chart) == {"name", "doc_type", "has_avatar", "summary", "attributes", "body", "images"}
    assert (chart["doc_type"], chart["has_avatar"], chart["images"]) == ("text", True, ["Cove sketch"])
    assert "med_" not in json.dumps(chart)
    plain = await table.read("Tavern")
    assert set(plain) == {"name", "doc_type", "has_avatar", "summary", "attributes", "body"}
    assert (plain["doc_type"], plain["has_avatar"]) == ("text", False)
    mara = await table.read("Mara")
    assert (mara["doc_type"], mara["has_avatar"], mara["seat"]) == (
        "character",
        False,
        {"on_scene": True, "controller": "human"},
    )
    serpent = await table.read("Sea Serpent")
    assert (serpent["doc_type"], serpent["has_avatar"], serpent["attributes"]) == ("creature", False, {"hp": 30})
    rule = await table.read("Playing the Game/D20 Tests")
    assert (rule["doc_type"], rule["has_avatar"], rule["attributes"]) == ("rule", False, {"core": True})
    # The avatar the payload reports is the one a clue can show, and a document without one says so first.
    await table.tools.give_clue(table.deps, title="Chart", text="Three coves.", doc="Harbor Map", image="avatar")
    with pytest.raises(ValidationError):
        await table.tools.give_clue(table.deps, title="Hearth", text="Warm.", doc="Tavern", image="avatar")


async def test_material_the_game_does_not_bind_is_never_found_read_or_named(bench):
    table = await _library_table(bench)
    env = bench.env
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    worlds = await env.load(WorldService)
    async with env.write() as repos:
        # Another adventure with its own world and rules, published after this game opened.
        await (await env.load(RuleService)).install(
            parse_rule_folder(
                (
                    ("rule.md", "---\nsystem: deep-rules\ntitle: Deep Rules\n---\n"),
                    ("Forbidden Rite.md", "The kraken answers a lantern lowered into the trench."),
                )
            )
        )
        deep = await worlds.create_world(name="Deep Lore")
        vault = await entities.create_entity(deep.id, name="Sunken Vault", body_markdown="A kraken guards the lantern.")
        other = await modules.create(title="The Trench", rules="deep-rules", library_world_ids=(deep.id,))
        ledger = await entities.create_entity(
            other.world.id, name="Smuggler Ledger", body_markdown="Lantern oil, paid to the kraken."
        )
        await entities.create_entity(other.world.id, name="Diver", doc_type="character", meta=_player())
        version = await modules.save_version(other.module.id)
        (bound,) = version.content.sources
        rows = (
            await get_current_session().execute(text("SELECT DISTINCT snapshot_id FROM snapshot_document_fts"))
        ).all()
        rite = (await repos.rule_snapshots.get(version.content.rule_snapshot_id)).documents[0]
    # The index holds every snapshot, the other adventure's included.
    assert {version.id, bound.snapshot_id, version.content.rule_snapshot_id} <= {row[0] for row in rows}
    assert await table.refs("kraken") == []
    assert set(await table.refs("lantern")) == {
        "Lantern",
        "Scenes/Night Watch",
        "Harbor Lore/Sea Serpent",
        "Playing the Game/D20 Tests",
        table.ids["rule:Combat"],
    }
    for query in ("sunken", "smuggler", "forbidden", "trench", "diver", "Sunken Vault", "Forbidden Rite"):
        assert await table.refs(query) == [], query
    # A query that shares a word with this game's material finds that material and nothing else.
    assert await table.refs("Smuggler Ledger") == ["Tavern"]
    # Browsing lists this game's 32 documents and none of the other adventure's.
    listed = json.dumps(await table.listed(limit=50))
    assert json.loads(listed)["total"] == 32
    for unbound in ("Sunken Vault", "Smuggler Ledger", "Diver", "Forbidden Rite", "Deep Lore", vault.id, rite.id):
        assert unbound not in listed, unbound
    # Their names, paths and IDs read nothing, and the refusal is the one any unknown name gets.
    for ref in (
        "Sunken Vault",
        "Deep Lore/Sunken Vault",
        f"{bound.snapshot_id}/{vault.id}",
        vault.id,
        "world:Sunken Vault",
        "Smuggler Ledger",
        ledger.id,
        "Forbidden Rite",
        "rule:Forbidden Rite",
        rite.id,
    ):
        refusal = await table.refused(ref)
        assert refusal.message == (await table.refused("Nothing Here")).message.replace("Nothing Here", ref), ref
        assert refusal.details == {}
    # The world document the adventure rewrote is not readable beside it, under any reference.
    assert "whale oil" not in json.dumps(
        [await table.read(ref) for ref in ("Beacon", "Harbor Lore/Beacon", table.ids["world:Beacon"])]
    )


async def test_the_world_library_and_the_rule_search_of_the_table_find_through_the_same_index(bench):
    table = await _library_table(bench)
    rules = bench.turns.rule_tool_service
    game_id, edition = table.game.id, table.source.snapshot_id

    async def library(query: str) -> list[tuple[str, str]]:
        async with bench.env.read():
            return [(entry.name, entry.document_id) for entry in await rules.search_world(game_id, query)]

    # Without a query the library lists the world, the documents the adventure took over first.
    listed = await library("")
    assert listed[:2] == [("Beacon", table.ids["world:Beacon"]), ("Pier", table.ids["world:Pier"])]
    assert len(listed) == len({key for _, key in listed}) == 5 + BUOYS
    # A query finds world documents only, each once and as the adventure has it.
    assert await library("dark tonight") == [("Beacon", table.ids["world:Beacon"])]
    assert await library("whale oil") == []
    assert await library("lantern") == [("Sea Serpent", table.ids["world:Sea Serpent"])]
    assert await library(SILVER_NOTE[0]) == [(SILVER_NOTE, table.ids[f"world:{SILVER_NOTE}"])]
    assert await library(f"{HIDDEN}{AT}{COUNTER}") == [(SILVER_NOTE, table.ids[f"world:{SILVER_NOTE}"])]
    assert await library("kraken") == []
    async with bench.env.read() as repos:
        assert await rules.search(game_id, PERCEPTION) == PERCEPTION + CHECK
        assert await rules.search(game_id, "d20 test") == "Playing the Game/D20 Tests"
        assert (await rules.search(game_id, "lantern")).split("\n") == ["Combat", "Playing the Game/D20 Tests"]
        assert await rules.search(game_id, "kraken") == "No matching rule documents."
        # The module workspace picks from the world as its edition has it, whatever the module made of it.
        picked = await repos.worlds.search_sources([edition], "beacon")
        assert [(entry.name, entry.aliases, entry.world_name) for entry in picked] == [
            ("Beacon", ("Lighthouse",), "Harbor Lore")
        ]
        assert [entry.name for entry in await repos.worlds.search_sources([edition], "buoy 7")] == ["Buoy 7"]
        assert len(await repos.worlds.search_sources([edition], "buoy")) == BUOYS
        assert len(await repos.worlds.search_sources([edition], "buoy", 5)) == 5
        every = [entry.name for entry in await repos.worlds.search_sources([edition], "")]
        assert every == sorted(every) and len(every) == 5 + BUOYS
        assert await repos.worlds.search_sources([], "beacon") == []
        assert await repos.worlds.source_doc_types([edition]) == ["creature", "item", "text"]


def _player():
    from fireside_models.world import CharacterMeta

    return CharacterMeta(seat="player")


_SYSTEM_SPECIFIC = re.compile(
    r"D&D|5e\b|\bd20\b|\bSRD\b|proficien|\b(?:STR|DEX|CON|INT|WIS|CHA)\b|saving throw|armor class|spell slot"
    r"|\badvantage\b|perception|investigation|initiative",
    re.IGNORECASE,
)


def _described(schema: dict, path: str, root: dict | None = None) -> list[str]:
    """The parameters of a tool schema, nested ones included, that say nothing about themselves."""
    root = schema if root is None else root
    if "$ref" in schema:
        schema = root["$defs"][schema["$ref"].removeprefix("#/$defs/")]
    missing = []
    for name, prop in schema.get("properties", {}).items():
        if not str(prop.get("description", "")).strip():
            missing.append(f"{path}.{name}")
        for nested in (prop, *prop.get("anyOf", ())):
            if isinstance(nested.get("items"), dict):
                missing += _described(nested["items"], f"{path}.{name}[]", root)
    return missing


async def test_every_tool_parameter_is_described_and_no_tool_speaks_of_one_rule_system(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    async with bench.env.read() as repos:
        content = (await bench.games.version(game)).content
        vis = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game.id)
    turns = bench.turns

    def catalogue(seat: str, role: str | None = None):
        tools = TurnTools(
            game,
            seats[seat],
            content,
            bench.table,
            turns.rule_tool_service,
            turns.transaction,
            last,
            vis,
            last,
            role=role,
        )
        return tools.catalogue()

    tools = {tool.name: tool for tool in (*catalogue("GM"), *catalogue("Mara"), *catalogue("GM", "director"))}
    assert set(tools) == {
        "search_docs",
        "list_docs",
        "read_doc",
        "roll_dice",
        "calculate",
        "update_scene",
        "give_clue",
        "handoff",
        "write_note",
        "notify_director",
    }
    for name, tool in tools.items():
        assert tool.description.strip(), name
        assert _described(dict(tool.parameters), name) == [], name
        spoken = json.dumps([tool.description, tool.parameters])
        assert _SYSTEM_SPECIFIC.search(spoken) is None, (name, _SYSTEM_SPECIFIC.search(spoken))
    # The lookup tools take no layer: a query with an optional document type, and a bare reference.
    search, read = tools["search_docs"].parameters, tools["read_doc"].parameters
    assert (list(search["properties"]), search["required"]) == (["query", "doc_type"], ["query"])
    assert (list(read["properties"]), read["required"]) == (["ref"], ["ref"])
    assert "scope" not in json.dumps([search, read]) and "prefix" in read["properties"]["ref"]["description"]
    # A clue's image belongs to its document, and a document's text is never what the players are shown.
    clue = tools["give_clue"].parameters["properties"]
    assert "needs doc" in clue["image"]["description"] and "has_avatar" in clue["image"]["description"]
    assert "Players never see the document's own text" in clue["text"]["description"]


async def test_a_partial_document_name_suggests_up_to_three_readable_refs(bench):
    table = await _library_table(bench)
    error = await table.refused("Serp")
    assert error.details["candidates"] == [{"ref": "Harbor Lore/Sea Serpent", "doc_type": "creature"}]
    candidates = (await table.refused("uoy")).details["candidates"]
    assert len(candidates) == 3
    for row in candidates:
        assert (await table.read(row["ref"]))["name"].startswith("Buoy")
