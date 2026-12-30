"""Skill-check modifiers on a sparse character card (#79).

Fireside derives no modifier: the bound rules are text, and the GM model turns a card into a roll formula. What the
table guarantees, and these tests pin, is that the derivation has everything it needs and leaves a trail. The rules
the GM always holds state both paths: a recorded total is used as it stands, otherwise the ability modifier plus the
proficiency bonus where the character is trained. read_doc returns a sparse card's live attributes whole, with no
total the card does not record. The chosen skill, ability and formula source stay inspectable on the roll and in the
agent trace. `tests.support.skill_checks` is the reference derivation the live check of #79 judges models against.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from fireside_agents.config import AgentsConfig
from fireside_agents.tools import TurnDeps
from fireside_llm.testing import TestProviderControl
from fireside_models.agents import AgentTrace
from fireside_models.llm import CallContext, Purpose
from fireside_models.play import Game, Occupant, Seat, SeatPlan
from fireside_models.rule import resolve_rule_schema
from fireside_models.world import CharacterMeta
from fireside_authoring.service.modules import ModuleService
from fireside_play.prompts import DIRECTOR_BASE, NARRATOR_BASE
from fireside_play.service.agent_tools import TurnTools
from fireside_authoring.service.rules import RuleService, parse_rule_folder
from fireside_samples.play import load_play_sample, load_rule_folder
from fireside_authoring.markdown.module import parse_module_files
from fireside_authoring.service.entities import EntityService
from tests.support.prompts import frozen_reference
from tests.support.public_output import narration
from tests.support.skill_checks import (
    BAI,
    CARDS,
    CASES,
    LIU,
    SKILL_ABILITY,
    WEN,
    Case,
    check_formula,
    derived_modifier,
    expected_modifier,
)

#: The bundled adventures, whose cards share the bundled D&D SRD 5.2.1 rules.
SAMPLES = ("spring-pavilion", "sunken-belfry")


def _srd_folder():
    return parse_rule_folder(load_rule_folder(load_play_sample(SAMPLES[0]).spec))


def _modifier_step() -> str:
    """The bundled rules' resolution step that says where a check's modifier comes from, word for word."""
    overview = next(entry for entry in _srd_folder().entries if entry.name == "Core Rules")
    (step,) = [line for line in overview.body.splitlines() if line.startswith("3. **Modifier.**")]
    return step


@dataclass
class Traces:
    """The trace sink the server binds, kept in memory: every finished agent run with its tool calls."""

    recorded: list[AgentTrace] = field(default_factory=list)

    async def record(self, trace: AgentTrace) -> None:
        self.recorded.append(trace)


@dataclass(frozen=True)
class Trail:
    game: Game
    seats: dict[str, Seat]
    tools: TurnTools
    deps: TurnDeps

    async def card(self, name: str) -> dict:
        return json.loads(await self.tools.read_doc(self.deps, name))


async def _trail(bench, *, human: str | None = None) -> Trail:
    """An adventure on the bundled SRD rules whose three player cards are #79's sparse and recorded cases."""
    env = bench.env
    modules = await env.load(ModuleService)
    entities = await env.load(EntityService)
    folder = _srd_folder()
    async with env.write():
        await (await env.load(RuleService)).install(folder)
        workspace = await modules.create(title="The Blood Trail", rules=folder.system)
        world = workspace.world.id
        for name, attributes in CARDS.items():
            await entities.create_entity(
                world,
                name=name,
                doc_type="character",
                summary=f"{name}, who follows the blood trail.",
                body_markdown=f"{name} came to the mill looking for the missing miller.",
                attributes=dict(attributes),
                meta=CharacterMeta(seat="player"),
            )
        await entities.create_entity(
            world, name="Mill Yard", doc_type="text", body_markdown="Fresh blood drips from the mill wheel."
        )
        version = await modules.save_version(workspace.module.id)
        plans = ()
        if human is not None:
            ids = {entity.name: entity.id for entity in version.content.characters}
            plans = (SeatPlan(entity_id=ids[human], occupant=Occupant(kind="human", display_name="Me")),)
        game = await bench.games.open(version.id, plans=plans)
    seats = await bench.seats(game.id)
    async with env.read() as repos:
        game = await bench.games.game(game.id)
        content = (await bench.games.version(game)).content
        vis = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game.id)
    turns = bench.turns
    tools = TurnTools(
        game, seats["GM"], content, bench.table, turns.rule_tool_service, turns.transaction, last, vis, last
    )
    deps = TurnDeps(role="gm", ctx=CallContext(game_id=game.id, seat_id=seats["GM"].id), config=AgentsConfig())
    return Trail(game, seats, tools, deps)


# ---------------------------------------------------------------- the reference derivation


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case.card}-{case.skill}")
def test_the_reference_derivation_gives_the_formulas_issue_79_asks_for(case: Case):
    assert check_formula(CARDS[case.card], case.skill) == case.formula, case.why


def test_the_sparse_cases_are_valid_cards_that_record_no_total():
    folder = _srd_folder()
    schema = resolve_rule_schema(folder.system, extra_doc_types=folder.doc_types)
    properties = {prop.key: prop for prop in schema.doc_type("character").properties}
    for name, attributes in CARDS.items():
        for key, value in attributes.items():
            assert properties[key].accepts(value), (name, key, value)
    # Only the recorded case has final totals; the sparse ones list their training and nothing else.
    assert "skill_modifiers" not in BAI and "skill_modifiers" not in LIU
    # A recorded total is what the card says, never the card's derivation plus proficiency once more.
    assert expected_modifier(WEN, "perception") == derived_modifier(WEN, "perception") == 5


@pytest.mark.parametrize("sample", SAMPLES)
def test_every_recorded_total_in_the_bundled_adventures_agrees_with_its_card(sample):
    """A card that lists its trained skills records totals the rules would derive, so using one once is right."""
    source = load_play_sample(sample)
    folder = parse_rule_folder(load_rule_folder(source.spec))
    schema = resolve_rule_schema(folder.system, extra_doc_types=folder.doc_types)
    content = parse_module_files(source.files, schema=schema).content
    checked = 0
    for card in content.characters:
        recorded = card.attributes.get("skill_modifiers")
        if "skill_proficiencies" not in card.attributes or not isinstance(recorded, dict):
            continue
        assert set(recorded) <= set(SKILL_ABILITY), card.name
        for skill, total in recorded.items():
            assert derived_modifier(card.attributes, skill) == total, (card.name, skill)
            checked += 1
    assert checked >= 18


# ---------------------------------------------------------------- what the table hands the GM


async def test_the_gm_holds_both_paths_of_the_bound_rules_before_it_reads_anything(bench):
    trail = await _trail(bench)
    step = _modifier_step()
    # The bundled rules say a recorded total is used once and a derived one adds proficiency only when trained.
    assert "already contains the ability modifier and any Proficiency or Expertise; don't add those again" in step
    assert (
        "Without one, use the ability modifier ((score − 10) ÷ 2, rounded down) plus the Proficiency Bonus if" in step
    )
    seats = list(trail.seats.values())
    async with bench.env.read():
        content = (await bench.games.version(trail.game)).content
        gm = await bench.turns.narrator_instructions(trail.game, content, seats)
        director = await bench.turns.director_instructions(trail.game, content, seats)
    for instructions in (gm, director):
        # The cards themselves are read on demand: the reference names them, with their seats, and holds no values.
        cast = {row["ref"]: row["role"] for row in frozen_reference(instructions)["seated_cast"]}
        assert cast == {"Bai": "player", "Liu": "player", "Wen": "player"}
        assert "skill_proficiencies" not in instructions
    # The front-stage GM rules at the table, so it holds the core rules; the Director reads a chapter when it needs one.
    assert step in frozen_reference(gm)["core_rules"]
    assert "core_rules" not in frozen_reference(director)
    assert DIRECTOR_BASE in director and NARRATOR_BASE in gm


async def test_read_doc_returns_a_sparse_card_whole_with_its_live_values_and_no_invented_total(bench):
    trail = await _trail(bench)
    bai = await trail.card("Bai")
    # Everything the derivation needs, exactly as the card states it, and no recorded total it does not have.
    assert bai["attributes"] == BAI
    assert "skill_modifiers" not in bai["attributes"]
    assert (await trail.card("Liu"))["attributes"] == LIU
    assert (await trail.card("Wen"))["attributes"]["skill_modifiers"] == {"perception": 5}
    # A value changed in play is what the GM reads next, so a derivation uses the live score.
    await trail.tools.calculate(trail.deps, "set_doc('Bai', 'int', 14)", "The draught sharpens Bai's mind")
    live = (await trail.card("Bai"))["attributes"]
    assert live["int"] == 14 and "skill_modifiers" not in live
    assert check_formula(live, "investigation") == "1d20+4"
    assert check_formula(live, "perception") == "1d20+1"


async def test_a_derived_check_keeps_its_skill_ability_and_source_on_the_roll_and_in_the_trace(bench, monkeypatch):
    trail = await _trail(bench, human="Bai")
    traces = Traces()
    monkeypatch.setattr(bench.turns.agent_host, "traces", traces)
    bai = trail.seats["Bai"]
    basis = "Investigation: INT 10 (+0) + proficiency 2, trained; the card records no total"
    check = {
        "seat": "Bai",
        "formula": check_formula(BAI, "investigation"),
        "reason": "Read where the blood trail leads; success finds the miller's tracks",
        "basis": basis,
        "target": 13,
        "comparator": ">=",
    }
    prompts: list[str] = []
    steps = iter(
        [
            {"tool_name": "read_doc", "arguments": {"ref": "Bai"}},
            {"tool_name": "handoff", "arguments": {"kind": "roll", "rolls": [check]}},
            "Bai kneels where the drops darken the snow.",
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": ["Bai"]}},
            "The tracks lead to the sluice gate.",
        ]
    )

    def respond(messages, seed):
        prompts.append(messages[-1].content)
        step = next(steps)
        return narration(step) if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    bench.dice.faces = [15]
    assert await bench.step(trail.game.id) == "gm"
    # The card read comes before the request, and the request names the skill, the ability and where its number came
    # from: the same trail the trace viewer shows.
    (beat,) = [trace for trace in traces.recorded if trace.purpose == Purpose.gm_turn.value]
    assert [call.name for call in beat.tool_calls] == ["read_doc", "handoff"]
    read, handoff = beat.tool_calls
    assert read.args == {"ref": "Bai"}
    ((requested,), kind) = handoff.args["rolls"], handoff.args["kind"]
    assert kind == "roll" and requested == check
    assert handoff.error is None
    # The trace keeps a preview of what the GM read: the card's ability score and bonus, from the full read.
    full = await trail.tools.read_doc(trail.deps, "Bai")
    assert read.error is None and read.result_chars == len(full)
    assert full.startswith(read.result_preview.removesuffix("\N{HORIZONTAL ELLIPSIS}"))
    assert '"proficiency": 2, "int": 10, "wis": 12' in read.result_preview
    async with bench.env.read():
        pending = (await bench.games.view(trail.game.id, bai)).pending_roll
    assert (pending.formula, pending.basis, pending.target) == ("1d20+2", basis, 13)
    async with bench.env.write():
        rolled = await bench.table.roll(trail.game.id, bai.id)
    assert (rolled.detail.roll.formula, rolled.detail.roll.value, rolled.detail.roll.basis) == ("1d20+2", 17, basis)
    # The GM rules on a result that still carries its basis.
    assert await bench.step(trail.game.id) == "gm"
    beats = [json.loads(prompt) for prompt in prompts if prompt.startswith('{"beat"')]
    (seen,) = [e["roll"] for e in beats[-1]["events"] if e["kind"] == "roll"]
    assert (seen["formula"], seen["value"], seen["basis"]) == ("1d20+2", 17, basis)
