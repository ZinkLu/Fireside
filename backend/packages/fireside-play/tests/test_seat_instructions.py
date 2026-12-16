"""An AI seat's frozen instructions (#172, #180): the seat base, the posture of its role, the adventure's public
introduction and the seat's card.

Every seat shares the base and the introduction. The posture follows the seat's role: a player character is a
companion who leaves the party's pivotal calls to the human players, a seated NPC an independent figure who follows
its own card. The introduction is the module version's title and its front page, the text every player reads in the
lobby. What the GM prepares from never reaches a seat: the module's premise and its other documents, the Director's
brief, the GM's notes and the bound rules stay out by construction. Nothing in the text changes during a game, so the
prompt prefix it opens stays cached from one seat turn to the next.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import text

from fireside_llm.testing import TestProviderControl
from fireside_models.ids import EntityId, MediaAssetId, ModuleVersionId, RuleSnapshotId, WorldId
from fireside_models.llm import Purpose
from fireside_models.media import MediaAsset, MediaProvenance
from fireside_models.play import Game, SeatPlan
from fireside_models.rule import RuleDocument, RuleSnapshot
from fireside_models.world import TreeNode
from fireside_authoring.service.modules import ModuleService
from fireside_play.prompts import SEAT_BASE, SEAT_POSTURES
from fireside_play.service.turns import TurnService
from fireside_store.orm.session import get_current_session
from fireside_authoring.service.entities import EntityService
from tests.support.env import SECRET, SELF_NOTE, WORLD_FACT
from tests.support.prompts import frozen_reference

TITLE = "The Midnight Letter"
#: The front page as its author wrote it, with a picture the play models never receive as a file.
FRONT_PAGE = (
    "Fog has shut the Gray Harbor road; only the watch house still shows a lamp.\n\n"
    "![The lighthouse at dusk](asset:med_dusk01)\n\n"
    "## Who comes tonight\n\n"
    "Two travelers knock with news of a letter nobody admits to writing."
)
#: The same page as a play model reads it: the picture becomes its caption.
INTRODUCTION = (
    "Fog has shut the Gray Harbor road; only the watch house still shows a lamp.\n\n"
    "[image: The lighthouse at dusk]\n\n"
    "## Who comes tonight\n\n"
    "Two travelers knock with news of a letter nobody admits to writing."
)
#: What only the GM's side holds: the premise, a GM document, the bound rules, the Director's brief and GM notes.
PREMISE = "Oren forged the harbor master's seal to cover the smugglers."
HANDBOOK = "The ledger in the cellar names every smuggler on the night watch."
CORE_RULES = "A natural twenty on a contested check always succeeds."
BRIEF = "## Now\nOren slips out through the cellar before the second bell."
GM_NOTE = "The cellar door sticks, and Oren knows it."
GM_ONLY = (PREMISE, HANDBOOK, CORE_RULES, BRIEF, GM_NOTE, WORLD_FACT)
MARA = {"name": "Mara", "role": "player", "summary": "A harbor watch officer", "body_markdown": SELF_NOTE}


def _picture(world_id: WorldId, asset_id: str) -> MediaAsset:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return MediaAsset(
        id=MediaAssetId(asset_id),
        world_id=world_id,
        kind="image",
        role="scene",
        blob_ref="d" * 64,
        mime="image/png",
        size_bytes=512,
        width=800,
        height=600,
        title=asset_id,
        provenance=MediaProvenance(kind="uploaded"),
        created_at=now,
        updated_at=now,
    )


async def _adventure(bench, front_page: str = FRONT_PAGE) -> ModuleVersionId:
    """Save a version of the bench module with this front page, a GM premise and a GM handbook beside the cast."""
    modules = await bench.env.load(ModuleService)
    entities = await bench.env.load(EntityService)
    world_id = bench.seeded.world_id
    async with bench.env.write() as repos:
        module = (await modules.get(bench.seeded.module_id)).module
        await repos.media_assets.add(_picture(world_id, "med_dusk01"))
        await entities.update_entity(module.front_page_id, body_markdown=front_page)
        await entities.create_entity(world_id, name="GM Handbook", body_markdown=HANDBOOK)
        await modules.update(module.id, expected_revision=module.revision, seed=PREMISE)
        return (await modules.save_version(module.id)).id


async def _open(bench, version_id: ModuleVersionId, *plans: SeatPlan) -> Game:
    async with bench.env.write():
        game = await bench.games.open(version_id, plans=plans)
    bench.opened.append(game.id)
    return game


async def _prepare_as_gm(bench, game: Game) -> None:
    """Bind rules with a core document, and give the GM a Director brief and notes as play would."""
    core = RuleDocument(
        id=EntityId("ent_seat_core"),
        container_id=bench.seeded.world_id,
        name="Core",
        attributes={"core": True},
        body_markdown=CORE_RULES,
        path="Core",
    )
    snapshot = RuleSnapshot(
        id=RuleSnapshotId("rsn_seat_rules"),
        system="seat",
        title="Seat Rules",
        fingerprint="seat",
        doc_types=(),
        file_tree=(TreeNode(id=core.id, kind="file"),),
        documents=(core,),
    )
    gm = (await bench.seats(game.id))["GM"]
    async with bench.env.write() as repos:
        await repos.rule_snapshots.archive(snapshot)
        # A game binds its rule snapshot when it opens; bind this one directly.
        await get_current_session().execute(
            text("UPDATE games SET rule_snapshot_id = :sid WHERE id = :gid"), {"sid": snapshot.id, "gid": game.id}
        )
        await bench.table.write_director_brief(game.id, BRIEF, through_seq=0)
        await bench.table.write_note(game.id, gm.id, GM_NOTE)


def _seat_requests() -> list[tuple[str, str]]:
    """Answer every AI seat turn with a line of speech and record the instructions and the prompt it was sent."""
    seen: list[tuple[str, str]] = []

    def respond(messages, seed) -> str:
        system = messages[0].content if messages[0].role == "system" else ""
        seen.append((system, messages[-1].content))
        return "<speech>Keep the lamp lit until the second bell.</speech>"

    TestProviderControl.register_responder(Purpose.seat_turn, respond)
    return seen


async def _turn(bench, game: Game, name: str) -> None:
    """Give this seat the floor and run its AI turn."""
    seat = (await bench.seats(game.id))[name]
    async with bench.env.write():
        await bench.table.call_on(game.id, [seat.id])
    async with bench.env.read():
        await bench.turns.run(game.id, seat.id)


def _sections(instructions: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """The seat base with its role's posture, the decoded adventure introduction and the decoded character reference."""
    base, rest = instructions.split("\n\nPublic adventure introduction\n", 1)
    adventure, card = rest.split("\n\nCharacter reference\n", 1)
    return base, json.loads(adventure), json.loads(card)


def _readable(instructions: str) -> str:
    """Everything a seat reads in its instructions, with the JSON strings decoded."""
    base, adventure, card = _sections(instructions)
    return "\n".join((base, *adventure.values(), *card.values()))


def _expected(adventure: dict[str, str] | None, card: dict[str, str]) -> str:
    introduction = [f"Public adventure introduction\n{json.dumps(adventure, ensure_ascii=False)}"] if adventure else []
    reference = f"Character reference\n{json.dumps(card, ensure_ascii=False)}"
    return "\n\n".join((SEAT_BASE, SEAT_POSTURES[card["role"]], *introduction, reference))


async def test_an_ai_seat_reads_the_title_and_the_public_front_page_between_the_seat_base_and_its_card(bench):
    game = await _open(bench, await _adventure(bench), bench.human_gm())
    seen = _seat_requests()
    await _turn(bench, game, "Mara")
    # A seated NPC reads the same introduction once the GM brings it on scene.
    oren_id = (await bench.seats(game.id))["Oren"].id
    async with bench.env.write():
        await bench.table.set_scene(game.id, add_members=[oren_id])
    await _turn(bench, game, "Oren")
    (mara, _), (oren, _) = seen
    adventure = {"title": TITLE, "introduction": INTRODUCTION}
    assert mara == _expected(adventure, MARA)
    oren_card = {"name": "Oren", "role": "npc", "summary": "A scribe", "body_markdown": SECRET}
    assert oren == _expected(adventure, oren_card)
    # The player character and the seated NPC share the seat base and the introduction; only the posture of their
    # role sets them apart.
    (mara_base, mara_intro, _), (oren_base, oren_intro, _) = _sections(mara), _sections(oren)
    assert mara_intro == oren_intro == adventure
    assert mara_base == f"{SEAT_BASE}\n\n{SEAT_POSTURES['player']}"
    assert oren_base == f"{SEAT_BASE}\n\n{SEAT_POSTURES['npc']}"
    # The picture reaches the model only as its caption, never as the asset it points at.
    assert "med_dusk01" not in mara and "asset:" not in mara


async def test_an_empty_front_page_leaves_the_title_without_an_empty_introduction(bench):
    # The bench module's front page has no text, as a new module's has.
    game = await bench.open(bench.human_gm())
    seen = _seat_requests()
    await _turn(bench, game, "Mara")
    ((instructions, _),) = seen
    assert instructions == _expected({"title": TITLE}, MARA)
    assert _sections(instructions)[1] == {"title": TITLE} and '"introduction"' not in instructions
    # A front page of blank lines, one missing from the version, or the empty lobby text of a version from before
    # front pages read the same; with no title either, the section is left out altogether.
    async with bench.env.read():
        content = (await bench.games.version(await bench.games.game(game.id))).content
    seat = (await bench.seats(game.id))["Mara"]
    page = content.front_page_id
    blank = tuple(e.model_copy(update={"body_markdown": " \n\n\t\n"}) if e.id == page else e for e in content.entities)
    variants = (
        content.model_copy(update={"entities": blank}),
        content.model_copy(update={"entities": tuple(e for e in content.entities if e.id != page)}),
        content.model_copy(update={"front_page_id": None, "seed": ""}),
    )
    for variant in variants:
        assert bench.turns._seat_instructions(seat, variant) == instructions
    untitled = content.model_copy(update={"title": " "})
    assert bench.turns._seat_instructions(seat, untitled) == _expected(None, MARA)


async def test_a_version_from_before_front_pages_introduces_the_adventure_with_its_old_lobby_text(bench):
    game = await bench.open(bench.human_gm())
    async with bench.env.read():
        content = (await bench.games.version(await bench.games.game(game.id))).content
    seat = (await bench.seats(game.id))["Mara"]
    # Such a version showed its seed in the lobby, so that text is its public introduction.
    legacy = content.model_copy(update={"front_page_id": None, "seed": FRONT_PAGE})
    adventure = {"title": TITLE, "introduction": INTRODUCTION}
    assert bench.turns._seat_instructions(seat, legacy) == _expected(adventure, MARA)
    # With a front page, the seed is the GM's premise and stays out.
    paged = content.model_copy(update={"seed": PREMISE})
    assert PREMISE not in _readable(bench.turns._seat_instructions(seat, paged))


async def test_no_ai_seat_receives_what_the_gm_prepares_from(bench, monkeypatch):
    game = await _open(bench, await _adventure(bench), bench.human_gm())
    await _prepare_as_gm(bench, game)
    seats = await bench.seats(game.id)
    async with bench.env.read():
        game = await bench.games.game(game.id)
        content = (await bench.games.version(game)).content
        frozen = await bench.turns.narrator_instructions(game, content, list(seats.values()))
    # The material is really there for the GM: its frozen reference holds the premise and the bound rules, and the
    # brief and the notes sit on the table.
    reference = frozen_reference(frozen)
    assert reference["premise"] == PREMISE and CORE_RULES in reference["core_rules"]
    assert (game.director_brief, seats["GM"].note) == (BRIEF, GM_NOTE)
    assert {"GM Handbook", "Tavern"} <= {doc.name for doc in content.entities}

    # A seat's instructions are built without the GM's side: compiling its reference would fail the turn.
    async def compile_for_gm(*args, **kwargs):
        raise AssertionError("An AI seat's instructions read the GM's frozen reference.")

    monkeypatch.setattr(TurnService, "reference", compile_for_gm)
    monkeypatch.setattr(TurnService, "narrator_instructions", compile_for_gm)
    seen = _seat_requests()
    async with bench.env.write():
        await bench.table.set_scene(game.id, add_members=[seats["Oren"].id])
    names = ("Mara", "Quinn", "Oren")
    for name in names:
        await _turn(bench, game, name)
    sent = dict(zip(names, (instructions for instructions, _ in seen), strict=True))
    readable = {name: _readable(instructions) for name, instructions in sent.items()}
    for name, instructions in sent.items():
        assert _sections(instructions)[1] == {"title": TITLE, "introduction": INTRODUCTION}
        for secret in GM_ONLY:
            assert secret not in readable[name] and secret not in instructions
    # Each seat reads its own card and no other.
    assert SELF_NOTE in readable["Mara"] and SECRET in readable["Oren"]
    assert SECRET not in readable["Mara"] + readable["Quinn"]
    assert SELF_NOTE not in readable["Quinn"] + readable["Oren"]


async def test_consecutive_turns_of_a_seat_send_byte_identical_instructions(bench):
    game = await _open(bench, await _adventure(bench), bench.human_gm())
    await _prepare_as_gm(bench, game)
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    seen = _seat_requests()
    await _turn(bench, game, "Mara")
    # Play moves on between her turns: narration, a new scene, a new brief, a wound, a private clue, her own
    # notebook and another seat's words.
    async with bench.env.write():
        await bench.table.narrate(game.id, "The bell tolls twice.")
        await bench.table.set_scene(game.id, title="The Cellar", time="Second bell")
        await bench.table.write_director_brief(game.id, "## Now\nThe smugglers row in.", through_seq=0)
        await bench.table.set_state(game.id, "Mara", "hp", 4)
        await bench.table.reveal(game.id, seats=[mara.id], title="Wet boots", text="Someone came up from the cellar.")
        await bench.table.write_note(game.id, mara.id, "Ask Quinn about the ledger.")
    await _turn(bench, game, "Quinn")
    await _turn(bench, game, "Mara")
    (first, opening), (quinn, _), (second, later) = seen
    assert second.encode() == first.encode()
    assert _sections(first)[1] == {"title": TITLE, "introduction": INTRODUCTION}
    # The other seat opens with the same introduction but its own card.
    assert quinn != first and _sections(quinn)[1] == _sections(first)[1]
    # What changed reached her through the turn's prompt instead, with her notebook as it now stands after it.
    assert later != opening and "my_note" not in opening
    prompt, note = later.split("\n\n")
    delta = json.loads(prompt)
    assert (delta["scene"]["title"], delta["my_live_attributes"]["hp"]) == ("The Cellar", 4)
    assert any(event["text"] == "The bell tolls twice." for event in delta["events"])
    assert json.loads(note) == {"my_note": "Ask Quinn about the ledger."}
