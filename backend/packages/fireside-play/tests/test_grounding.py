"""Source grounding and rule-condition fidelity: what the GM may improvise, what must come from the module, how a
clue reaches exactly its audience, and how a check keeps its target and basis on the record.

These are the deterministic halves of the contract. Whether a live model keeps to it is measured separately.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fireside_kernel.errors import ValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.tools import TurnDeps
from fireside_llm.testing import TestProviderControl
from fireside_models.ids import EntityId, MediaAssetId
from fireside_models.llm import CallContext, Purpose
from fireside_models.media import MediaAsset, MediaProvenance
from fireside_models.play import Game, Seat
from fireside_models.world import CharacterMeta
from fireside_authoring.service.modules import ModuleService
from fireside_play.prompts import DIRECTOR_BASE, NARRATOR_BASE, RULE_MODES
from fireside_play.service.agent_tools import TurnTools
from fireside_play.service.replays import ReplayService
from fireside_authoring.service.entities import EntityService
from tests.support.public_output import narration

#: What only the module document knows; a clue that cites the document never shows it.
CONTRACT_TEXT = "The employer signed with the seal of the river guild."


def _flat(text: str) -> str:
    """Prompt and docstring text with its line breaks folded, as a model reads it."""
    return " ".join(text.split())


def _deps(game_id, seat_id) -> TurnDeps:
    return TurnDeps(role="gm", ctx=CallContext(game_id=game_id, seat_id=seat_id), config=AgentsConfig())


async def _tools(bench, game_id) -> TurnTools:
    seat = (await bench.seats(game_id))["GM"]
    async with bench.env.read() as repos:
        game = await bench.games.game(game_id)
        content = (await bench.games.version(game)).content
        vis = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game_id)
    turns = bench.turns
    return TurnTools(game, seat, content, bench.table, turns.rule_tool_service, turns.transaction, last, vis, last)


def _scripted(replies, prompts: list[str]):
    """A GM that records each request it reads and answers with the next scripted step."""
    steps = iter(replies)

    def respond(messages, seed):
        prompts.append(messages[-1].content)
        step = next(steps)
        return narration(step) if isinstance(step, str) else json.dumps(step)

    return respond


# ---------------------------------------------------------------- the prompt and tool contract


def test_the_gm_improvises_flavor_freely_and_takes_every_canonical_fact_from_its_module_document():
    for rule in (
        "Improvise freely what makes the world present: local sensory detail, atmosphere, mundane scenery and "
        "ordinary passers-by.",
        "Named factions and employers, character secrets, key items and revelations that advance a module thread "
        "come only from the module: reveal one only when the fiction meets the discovery condition its document "
        "gives, and read that document with read_doc first.",
        "A check reveals only what is there.",
        "however high the roll, report an honest local finding or what it rules out",
        "never invent a clue for it, or move one here from another document, place or discovery whose condition "
        "has not been met.",
        # A finding goes to exactly its audience; how give_clue links its source is the tool's own schema, below.
        "Give discoveries with give_clue, and a finding only one character could make to that character alone.",
        "Keep private traits and other private facts out of narration, dialogue and public tool fields "
        "until their holder discloses them on scene.",
    ):
        assert rule in NARRATOR_BASE


def test_the_gm_checks_each_qualifier_against_the_scene_and_prefers_the_checks_the_module_sets():
    for rule in (
        "When the fiction matches a check the module sets for this situation, use that check and target as written; "
        "otherwise rule as the rule mode below says.",
        "Apply a situational modifier only when its condition holds in the current scene: check where the character "
        "actually is, when it happens and whom or what it concerns, so that a rule for those out in a storm never "
        "reaches someone sitting indoors.",
        "Always fill in basis with public mechanics and observable scene conditions.",
        "Explain each public situational modifier with the fact that triggers it",
        "If a private trait affects the odds, apply its effect silently.",
        "Treat the brief as your plan and as an index to the material, not as text to read aloud and not as the "
        "rules themselves.",
        "It lists situational modifiers and module checks as [trigger] → effect (ref): apply one only after "
        "checking its trigger against the current scene, and when a line lacks its trigger or exact wording, read "
        "its ref with read_doc before you rule, or find the rule with search_docs when it cites none.",
    ):
        assert rule in NARRATOR_BASE
    # A recorded total is used once and an untrained skill gains nothing, in words no one rule system owns. Both
    # derive a modifier from bound rules, so they belong to the rule modes of a game that binds a rulebook.
    for mode in ("core", "browse"):
        assert "A recorded total already includes its bonuses, so use it as it stands;" in RULE_MODES[mode]
        assert "adding a bonus only where the character qualifies for it, such as a trained skill." in RULE_MODES[mode]
    assert "recorded total" not in NARRATOR_BASE + RULE_MODES["freeform"]
    for retired in ("proficiency", "Investigation", "INT 10", "DEX", "Dexterity"):
        assert retired not in NARRATOR_BASE


def test_the_director_brief_indexes_each_conditional_rule_with_its_exact_trigger_and_source():
    for rule in (
        "The brief is an index to the material, not a replacement for it: the front-stage GM rules from the "
        "documents it cites.",
        "Whenever it names a situational modifier, or a check and target the material sets, write that as one "
        "[trigger] → effect (ref) line.",
        # The citation form itself is a shared contract: the front-stage GM checks the same lines it applies.
        "The trigger or discovery condition keeps the exact qualifier of its source, such as where, when, against "
        "whom or on what; the effect gives the check, target or modifier as written; and ref names the document "
        "that states it in full, by a path or ref that read_doc reads.",
        "Take each qualifier from the document that states the rule in full, never from a summary that drops it.",
        "Never shorten a conditional rule into a general one, and never place a clue anywhere its document does not.",
        # Secrets are indexed by where they are found, and the cues list each rule in the same form.
        "who could learn each secret, with where it is found as [discovery condition] → what it reveals (ref).",
        "the situational modifiers and module checks the coming play may need, each as a [trigger] → effect (ref) "
        "line;",
    ):
        assert rule in DIRECTOR_BASE
    # Every worked example keeps a qualifier, an effect and a readable source together.
    assert re.findall(r"\[[^\]]+\] → [^(\n]+\(ref: [^)]+\)", DIRECTOR_BASE) == [
        "[outdoors in the blizzard] → checks to see or hear at a penalty (ref: House Rules)",
        "[threatening the gatekeeper] → intimidation check, target 12 (ref: People/Gatekeeper)",
    ]


async def test_the_clue_and_roll_schemas_ask_for_a_verified_source_without_requiring_one(bench):
    game = await bench.open()
    tools = {tool.name: tool for tool in (await _tools(bench, game.id)).catalogue()}
    clue = tools["give_clue"]
    # Nothing is required, so a flavor handout or a ruled-out finding is never blocked for lacking a document.
    assert clue.parameters.get("required", []) == []
    assert (
        "read that document with read_doc, check that the fiction meets its discovery condition, then pass it as "
        "doc." in _flat(clue.description)
    )
    assert "needs no doc" in clue.description
    described = {name: prop["description"] for name, prop in clue.parameters["properties"].items()}
    assert "It attributes the clue and supplies its image." in described["doc"]
    assert "only what this discovery reveals" in described["text"]
    assert "Players never see the document's own text" in described["text"]
    assert "add no named figure, secret or key item that no document you have read places here" in described["text"]
    assert "each decide whether to share it" in described["seats"]
    assert "omit it to show the whole scene" in described["seats"]
    # Each part of the contract is stated once: the steps in the description, each argument's meaning in its own.
    manual = _flat(" ".join([clue.description, *described.values()]))
    for fact in (
        "read that document with read_doc",
        "discovery condition",
        "only what this discovery reveals",
        "needs no doc",
        "own text",
        "attributes the clue",
        "whole scene",
        "decide whether to share",
    ):
        assert manual.count(fact) == 1, fact
    handoff = tools["handoff"]
    assert (
        "When the fiction matches a check the module sets, use its check and target as written; set them from the "
        "rules only when the module is silent." in _flat(handoff.description)
    )
    spec = handoff.parameters["$defs"]["RollSpec"]
    # The target stays optional: a check no fixed number decides is still a valid request.
    assert spec["required"] == ["seat", "formula", "basis"]
    check = {name: prop["description"] for name, prop in spec["properties"].items()}
    assert "the module's own target when one of its checks matches this situation" in check["target"]
    assert "Name the visible trigger of each public situational modifier" in check["basis"]
    direct = tools["roll_dice"].parameters
    assert "the attempt or question in public terms" in check["reason"]
    assert "Never preview what happens on success or failure" in check["reason"]
    assert "undisclosed names" in check["basis"] and "neutral labels" in check["basis"]
    assert "your own adjudication only" in check["private_outcome"]
    assert "hidden facts" in check["basis"] and "hidden facts" in direct["properties"]["basis"]["description"]


# ---------------------------------------------------------------- clues and their audiences


@dataclass(frozen=True)
class Inn:
    game: Game
    seats: dict[str, Seat]
    tools: TurnTools
    deps: TurnDeps
    ids: dict[str, EntityId]
    images: dict[str, MediaAssetId]


async def _image(bench, world_id, asset_id: str, digest: str) -> MediaAssetId:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    asset = MediaAsset(
        id=MediaAssetId(asset_id),
        world_id=world_id,
        kind="image",
        role="scene",
        blob_ref=digest * 64,
        mime="image/png",
        size_bytes=512,
        width=800,
        height=600,
        title=asset_id,
        provenance=MediaProvenance(kind="uploaded"),
        created_at=now,
        updated_at=now,
    )
    await bench.env.repos.media_assets.add(asset)
    return asset.id


async def _inn(bench) -> Inn:
    """Two players on scene and a seated NPC away, a document with a body image and one with an avatar."""
    modules = await bench.env.load(ModuleService)
    entities = await bench.env.load(EntityService)
    async with bench.env.write():
        workspace = await modules.create(title="The Snowbound Inn")
        world = workspace.world.id
        images = {
            "Seal closeup": await _image(bench, world, "med_sealclose01", "8"),
            "avatar": await _image(bench, world, "med_innhearth01", "9"),
        }
        ids: dict[str, EntityId] = {}
        for name, seat in (("Mara", "player"), ("Quinn", "player"), ("Oren", "npc")):
            character = await entities.create_entity(
                world, name=name, doc_type="character", body_markdown=f"{name}'s card.", meta=CharacterMeta(seat=seat)
            )
            ids[name] = character.id
        contract = await entities.create_entity(
            world,
            name="Cart Contract",
            doc_type="text",
            body_markdown=f"{CONTRACT_TEXT}\n\n![Seal closeup](asset:{images['Seal closeup']})\n",
        )
        inn = await entities.create_entity(
            world, name="Inn", doc_type="text", avatar_ref=images["avatar"], body_markdown="A warm common room."
        )
        ids |= {contract.name: contract.id, inn.name: inn.id}
        version = await modules.save_version(workspace.module.id)
        game = await bench.games.open(version.id)
    seats = await bench.seats(game.id)
    return Inn(game, seats, await _tools(bench, game.id), _deps(game.id, seats["GM"].id), ids, images)


#: Who a clue goes to: the whole scene, or the one character who found it.
AUDIENCES = {"public": None, "private": ["Mara"]}
#: Where it comes from: improvised flavor, a module document, or a document and one of its images.
SOURCES = {
    "flavor": {},
    "document": {"doc": "Cart Contract"},
    "document image": {"doc": "Cart Contract", "image": "Seal closeup"},
    "document avatar": {"doc": "Inn", "image": "avatar"},
}


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("audience", AUDIENCES)
async def test_a_clue_reaches_exactly_its_audience_with_or_without_a_document_or_image(bench, audience, source):
    inn = await _inn(bench)
    game, seats = inn.game, inn.seats
    gm, mara, quinn = seats["GM"], seats["Mara"], seats["Quinn"]
    arguments = SOURCES[source]
    public = audience == "public"
    receipt = json.loads(
        await inn.tools.give_clue(
            inn.deps, title="Finding", text="The ink is still wet.", seats=AUDIENCES[audience], **arguments
        )
    )
    scene = [name for name in seats if name in ("GM", "Mara", "Quinn")]
    if public:
        assert receipt == {"delivered_via": "public clue", "audience": scene}
    else:
        assert (receipt["delivered_via"], receipt["recipients"]) == ("private clue", ["Mara"])
        assert receipt["next_narration"] == {"channel": "scene", "audience": scene}
    (clue,) = [e for e in await bench.visible(game.id, None) if e.kind == "reveal"]
    readers = {mara.id, quinn.id} if public else {mara.id}
    assert clue.visibility.kind == ("scene" if public else "seats")
    assert set(clue.visibility.seat_ids) == {gm.id, *readers}
    assert clue.detail.shared == (() if public else (mara.id,))
    # The document only attributes the clue and supplies its image: the readers get the GM's words, not its text.
    assert clue.detail.doc == inn.ids.get(arguments.get("doc", ""))
    image = inn.images.get(arguments.get("image", ""))
    assert clue.detail.image == image
    assert (clue.text, clue.detail.knowledge_title) == ("The ink is still wet.", "Finding")
    assert CONTRACT_TEXT not in json.dumps(clue.model_dump(mode="json"))
    # Each seat holds the clue only when it is in the audience; the seated NPC away from the scene never does.
    holders = {seat.id for seat in seats.values() if seat.role != "gm" and await bench.clues(game.id, seat.id)}
    assert holders == readers
    async with bench.env.read():
        shown = {seat.id for seat in seats.values() if image in (await bench.games.view(game.id, seat)).images}
    assert shown == ({gm.id, *readers} if image else set())
    # The replays keep the same boundary: the public record and a non-recipient's record hold only a public clue.
    replays = await bench.env.load(ReplayService)
    async with bench.env.read():
        records = {
            "public": await replays.export(game.id, view="public"),
            "Mara": await replays.export(game.id, view="seat", seat_id=mara.id),
            "Quinn": await replays.export(game.id, view="seat", seat_id=quinn.id),
        }
    holding = {name for name, record in records.items() if any(e["kind"] == "reveal" for e in record["events"])}
    assert holding == ({"public", "Mara", "Quinn"} if public else {"Mara"})


async def test_only_an_empty_clue_is_refused(bench):
    inn = await _inn(bench)
    with pytest.raises(ValidationError, match="Supply clue text, a document or an image"):
        await inn.tools.give_clue(inn.deps, title="Nothing")
    # An image belongs to a document, so it names one; this is the image's address, not a demand for a source.
    with pytest.raises(ValidationError, match="Specify a frozen document when selecting an image"):
        await inn.tools.give_clue(inn.deps, text="A smudge.", image="Seal closeup")
    assert not [e for e in await bench.visible(inn.game.id, None) if e.kind == "reveal"]
    # A ruled-out finding with no document behind it goes through like any other clue.
    await inn.tools.give_clue(inn.deps, text="The silver is ordinary, with no mark on it.")
    assert [e.text for e in await bench.visible(inn.game.id, None) if e.kind == "reveal"] == [
        "The silver is ordinary, with no mark on it."
    ]


# ---------------------------------------------------------------- checks on the record


async def test_secret_roll_calculation_is_auditable_only_by_the_host(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    tools = await _tools(bench, game.id)
    reason = "Notice the decoy"
    basis = "Sentry's hidden training +3, fog -1"
    await tools.roll_dice(_deps(game.id, seats["GM"].id), "1d20+2", "Sentry", reason=reason, basis=basis, secret=True)
    replays = await bench.env.load(ReplayService)
    async with bench.env.read():
        host = await replays.export(game.id, view="seat", seat_id=seats["GM"].id)
        player = await replays.export(game.id, view="seat", seat_id=seats["Mara"].id)
        public = await replays.export(game.id, view="public")
    (roll,) = [e["detail"]["roll"] for e in host["events"] if e["kind"] == "roll"]
    assert (roll["reason"], roll["basis"]) == (reason, basis)
    for replay in (player, public):
        assert any(e["detail"]["mechanics"].get("screen_roll") for e in replay["events"])
        assert reason not in json.dumps(replay) and basis not in json.dumps(replay)


async def test_a_roll_handoff_keeps_each_checks_target_and_basis_on_the_record_through_the_ruling(bench):
    game = await bench.open(bench.me("Mara"))
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    # The listener's penalty names the scene fact that triggers it; the threat uses the target the module sets.
    listen = {
        "seat": "Quinn",
        "formula": "2d20kl1+1",
        "reason": "Hear the cart in the yard",
        "private_outcome": "On success he hears where it stops.",
        "basis": "Wits +1; out in the blizzard: roll twice, keep the lower",
        "target": 15,
        "comparator": ">",
    }
    threaten = {
        "seat": "Mara",
        "formula": "1d20+2",
        "reason": "Make the guard back down",
        "basis": "Presence +2 (net modifier)",
        "private_outcome": "Mara's concealed rank contributes to the total. On success the guard leaves.",
        "target": 12,
        "comparator": ">=",
    }
    bench.dice.faces = [16, 9, 10]
    prompts: list[str] = []
    TestProviderControl.register_responder(
        Purpose.gm_turn,
        _scripted(
            [
                {"tool_name": "handoff", "arguments": {"kind": "roll", "rolls": [listen, threaten]}},
                "The guard squares up while the wind howls in the yard.",
                {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Mara"]}},
                "The guard steps back.",
            ],
            prompts,
        ),
    )
    assert await bench.step(game.id) == "gm"
    expected = [
        {
            "seat_id": quinn.id,
            "formula": "2d20kl1+1",
            "reason": listen["reason"],
            "comparator": ">",
            "target": 15,
            "basis": listen["basis"],
        },
        {
            "seat_id": mara.id,
            "formula": "1d20+2",
            "reason": threaten["reason"],
            "comparator": ">=",
            "target": 12,
            "basis": threaten["basis"],
        },
    ]
    # Each request is on the scene record exactly as the GM set it, in the order the seats roll.
    requested = [
        e.detail.mechanics["requested_roll"]
        for e in await bench.visible(game.id, None)
        if "requested_roll" in e.detail.mechanics
    ]
    assert requested == expected
    # The AI seat rolls first; the human roller then sees the same target and basis on the dock.
    assert await bench.step(game.id) == "roll"
    async with bench.env.read():
        pending = (await bench.games.view(game.id, mara)).pending_roll
    assert (pending.target, pending.comparator, pending.basis) == (12, ">=", threaten["basis"])
    async with bench.env.write():
        await bench.table.roll(game.id, mara.id)
    results = [e.detail.roll for e in await bench.visible(game.id, None) if e.kind == "roll"]
    assert [(r.actor, r.value, r.target, r.comparator, r.success, r.basis) for r in results] == [
        ("Quinn", 10, 15, ">", False, listen["basis"]),
        ("Mara", 12, 12, ">=", True, threaten["basis"]),
    ]
    # The GM rules on results that still say what was checked, against what and why the modifier is what it is.
    assert await bench.step(game.id) == "gm"
    seen = [e["roll"] for e in json.loads(prompts[2])["events"] if e["kind"] == "roll"]
    assert [(r["actor"], r["reason"], r["target"], r["comparator"], r["success"], r["basis"]) for r in seen] == [
        ("Quinn", listen["reason"], 15, ">", False, listen["basis"]),
        ("Mara", threaten["reason"], 12, ">=", True, threaten["basis"]),
    ]
    # Other seats see the same mechanics, while the reasons for private modifiers stay in the GM conversation.
    replays = await bench.env.load(ReplayService)
    async with bench.env.read():
        public = await replays.export(game.id, view="public")
        other = await replays.export(game.id, view="seat", seat_id=quinn.id)
    for replay in (public, other):
        assert "concealed rank" not in json.dumps(replay)
        assert [e["detail"]["roll"]["basis"] for e in replay["events"] if e["kind"] == "roll"] == [
            listen["basis"],
            threaten["basis"],
        ]
    recorded = [e["detail"] for e in public["events"]]
    assert [d["mechanics"]["requested_roll"] for d in recorded if "requested_roll" in d["mechanics"]] == expected
    assert [(d["roll"]["target"], d["roll"]["basis"]) for d in recorded if d.get("roll")] == [
        (15, listen["basis"]),
        (12, threaten["basis"]),
    ]


async def test_a_conditional_brief_line_reaches_the_gm_word_for_word_beside_the_scene_it_is_checked_against(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    brief = (
        "## Cues\n"
        "[outdoors in the blizzard] → perception checks at a penalty (ref: Tavern)\n"
        "[threatening Oren] → intimidation check, target 12 (ref: Oren)"
    )
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: brief)
    async with bench.env.write():
        await bench.table.set_scene(game.id, title="The common room", place="Tavern")
    prompts: list[str] = []
    opening = [{"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Mara"]}}, "Snow ticks."]
    TestProviderControl.register_responder(Purpose.gm_turn, _scripted(opening, prompts))
    assert await bench.step(game.id) == "gm"
    first = json.loads(prompts[0])
    # The brief arrives untouched, with the scene facts the GM checks each trigger against.
    assert first["director_brief_update"] == brief
    assert (first["scene"]["title"], first["scene"]["place"]) == ("The common room", "Tavern")
    assert {s["name"] for s in first["scene"]["on_scene"]} == {"Mara", "Quinn"}
    # Each cited ref reads the document that states the rule in full.
    tools = await _tools(bench, game.id)
    deps = _deps(game.id, seats["GM"].id)
    for ref in re.findall(r"\(ref: ([^)]+)\)", brief):
        assert json.loads(await tools.read_doc(deps, ref))["name"] == ref
