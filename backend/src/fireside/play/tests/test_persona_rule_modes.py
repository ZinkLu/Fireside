"""The GM persona the front stage and the Director share, the rule mode that closes the front stage's kernel, and the
brief's persistent guardrails and clocks.

A game's rule mode follows from its frozen rule snapshot alone: a rulebook whose core chapters the frozen reference
holds, a rulebook that marks none (the reference then lists the attribute keys of its document types) or no rulebook
at all. No model is asked and nothing is stored, so a game assembles the same instructions every time, and the beat
and its voice fork send them byte for byte.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

import pytest
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo

from fireside.llm._pai import _TestModelFunction, get_current_metering
from fireside.llm.testing import TestProviderControl
from fireside.models.llm import Purpose
from fireside.models.play import Game, Occupant, SeatPlan
from fireside.module.service.modules import ModuleService
from fireside.play.prompts import DEFAULT_GM_PERSONA, DIRECTOR_BASE, GM_BASE, RULE_MODES, RuleMode
from fireside.play.service.agent_tools import TurnTools
from fireside.play.service.director import DirectorService
from fireside.rule.service.rules import RuleService, parse_rule_folder
from tests.support.prompts import blocks, frozen_reference
from tests.support.public_output import narration
from tests.support.rulebooks import ATTRIBUTE_KEYS, CORE_RULES, SYSTEM, rulebook

#: What each rule mode adds to the front stage's frozen reference, beside what every game's reference holds.
RULE_PARTS: dict[RuleMode, dict[str, object]] = {
    "core": {"core_rules": CORE_RULES},
    "browse": {"rule_attribute_keys": ATTRIBUTE_KEYS},
    "freeform": {},
}
#: A persistent section as a Director carries it: a guardrail and a clock, each with its ref.
GUARDRAILS = (
    "## Persistent Module Guardrails & Core Clocks\n"
    "- No spell works inside the Tavern (ref: Tavern)\n"
    "- [each night the harbor sleeps] → the tide rises one mark; at three the cellar floods (ref: Tavern)"
)
#: Rules that hold across every tool, which the kernel states once for all of them in words a tool may share.
CROSS_TOOL_RULES = (
    "never use random in calculate to roll dice or decide actions and checks on a player's behalf",
    "when the fiction matches a check the module sets",
)


@dataclass(frozen=True)
class Request:
    """One model request as pydantic-ai handed it to the offline model."""

    purpose: Purpose
    messages: list[ModelMessage]
    info: AgentInfo

    @property
    def tools(self) -> str:
        return json.dumps([asdict(tool) for tool in self.info.function_tools], ensure_ascii=False)

    @property
    def prompt(self) -> str:
        return str(self.messages[-1].parts[-1].content)


@pytest.fixture
def wire(monkeypatch) -> list[Request]:
    """Record every request the offline model answers, with its instructions and tools."""
    seen: list[Request] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        seen.append(Request(get_current_metering().purpose, list(messages), info))
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    return seen


async def _game(bench, mode: RuleMode, *plans: SeatPlan, gm_persona: str = "") -> Game:
    """A table whose adventure binds the test rulebook with or without its core chapter, or binds no rules."""
    version_id = bench.seeded.version_id
    async with bench.env.write():
        if mode != "freeform":
            modules = await bench.env.load(ModuleService)
            await (await bench.env.load(RuleService)).install(parse_rule_folder(rulebook(core=mode == "core")))
            workspace = await modules.get(bench.seeded.module_id)
            await modules.update(bench.seeded.module_id, expected_revision=workspace.module.revision, rules=SYSTEM)
            version_id = (await modules.save_version(bench.seeded.module_id)).id
        game = await bench.games.open(version_id, plans=plans, gm_persona=gm_persona)
    bench.opened.append(game.id)
    return game


async def _instructions(bench, game: Game) -> tuple[str, str]:
    """The front stage's and the Director's frozen instructions for a game."""
    seats = list((await bench.seats(game.id)).values())
    async with bench.env.read():
        content = (await bench.games.version(game)).content
        gm = await bench.turns.gm_instructions(game, content, seats)
        director = await bench.turns.director_instructions(game, content, seats)
    return gm, director


def _script_gm(*steps: str | dict) -> list[str]:
    """Script the front-stage GM's requests in turn, narrating once the script runs out; return the prompts seen."""
    queue, seen = list(steps), []

    def respond(messages, seed):
        seen.append(messages[-1].content)
        step = queue.pop(0) if queue else "The tide turns."
        return narration(step) if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)
    return seen


def _speak(*speakers: str) -> dict:
    return {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(speakers)}}


def _words(text: str) -> str:
    """The text's words in lower case, one space apart, so punctuation and line breaks never hide a match."""
    return " " + " ".join(re.findall(r"[\w']+", text.casefold())) + " "


def _runs(text: str, length: int = 7) -> set[str]:
    words = _words(text).split()
    return {" ".join(words[i : i + length]) for i in range(len(words) - length + 1)}


def _descriptions(schema: dict, root: dict | None = None) -> list[str]:
    """Every parameter description of a tool schema, nested ones included."""
    root = schema if root is None else root
    if "$ref" in schema:
        schema = root["$defs"][schema["$ref"].removeprefix("#/$defs/")]
    found = []
    for prop in schema.get("properties", {}).values():
        if prop.get("description"):
            found.append(prop["description"])
        for nested in (prop, *prop.get("anyOf", ())):
            if isinstance(nested.get("items"), dict):
                found += _descriptions(nested["items"], root)
    return found


# ---------------------------------------------------------------- the rule mode


@pytest.mark.parametrize("mode", RULE_PARTS)
async def test_the_rule_mode_closes_the_front_stage_kernel_and_adds_only_what_it_rules_from(bench, wire, mode):
    game = await _game(bench, mode)
    gm, director = await _instructions(bench, game)
    # Nothing compiles a profile: no model is asked, and the game profile stays an empty slot on both sides.
    assert wire == []
    front, back = blocks(gm), blocks(director)
    assert list(front) == list(back) == ["engine_kernel", "frozen_reference", "gm_persona"]
    assert front["engine_kernel"] == f"{GM_BASE}\n\n{RULE_MODES[mode]}"
    # Only the front stage adjudicates: the Director's kernel has no rule mode and its reference none of the rules.
    assert back["engine_kernel"] == DIRECTOR_BASE and "## Rule Mode" not in director
    reference = frozen_reference(gm)
    added = {key: reference[key] for key in ("core_rules", "rule_attribute_keys") if key in reference}
    assert added == RULE_PARTS[mode]
    assert frozen_reference(director) == {key: value for key, value in reference.items() if key not in added}
    # The rulebook's scope is counted exactly when one is bound.
    assert ("rule" in reference["library_counts"]) == (mode != "freeform")
    # The same game assembles the same text every time.
    assert await _instructions(bench, game) == (gm, director)


@pytest.mark.parametrize("persona", ["", "Dry, brisk and fair."])
@pytest.mark.parametrize("mode", RULE_PARTS)
async def test_the_beat_its_voice_fork_and_the_director_share_one_persona(bench, wire, mode, persona):
    game = await _game(bench, mode, bench.me(), gm_persona=persona)
    _script_gm(_speak("the ferryman", "Mara"), "The ferry bumps against the pier.")
    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "voice"]
    (prep,) = [r for r in wire if r.purpose == Purpose.gm_prep]
    beats = [r for r in wire if r.purpose == Purpose.gm_turn]
    (fork,) = [r for r in wire if r.purpose == Purpose.gm_voice]
    # Every request of the beat and its voice fork sends one prefix and one catalogue, the rule mode included.
    assert len(beats) == 2
    assert {r.info.instructions for r in (*beats, fork)} == {fork.info.instructions}
    assert {r.tools for r in (*beats, fork)} == {fork.tools}
    assert blocks(fork.info.instructions)["engine_kernel"].endswith(f"\n\n{RULE_MODES[mode]}")
    # The Director, the beat and the fork all speak with the persona the game opened with, else the default.
    assert {blocks(r.info.instructions)["gm_persona"] for r in (prep, *beats, fork)} == {persona or DEFAULT_GM_PERSONA}
    assert blocks(prep.info.instructions)["engine_kernel"] == DIRECTOR_BASE


async def test_only_the_opening_beat_asks_the_gm_to_open_the_adventure(bench, wire):
    game = await _game(bench, "freeform", bench.me())
    mara = (await bench.seats(game.id))["Mara"]
    seen = _script_gm(
        _speak("the ferryman", "Mara"),
        "Snow settles along the pier as the two travelers meet by the lantern.",
        _speak("Mara"),
        "The bell tolls once across the harbor.",
    )
    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "voice"]
    async with bench.env.write():
        await bench.table.post(game.id, mara.id, speech="Who sent for us?")
    assert await bench.step(game.id) == "gm"
    # The opening Director run carries trigger "open"; the first GM beat opens, and later beats continue play.
    (prep,) = [r for r in wire if r.purpose == Purpose.gm_prep]
    assert json.loads(prep.prompt)["trigger"] == "open"
    prompts = [json.loads(text) for text in seen if '"beat"' in text]
    assert [p["beat"] for p in prompts] == ["Open the adventure.", "Continue play."]
    # A table that already has a human GM's opening narration continues play when an AI GM takes over.
    handed = await _game(bench, "freeform", bench.human_gm())
    gm = (await bench.seats(handed.id))["GM"]
    async with bench.env.write():
        await bench.table.narrate(handed.id, "Rain drums on the inn roof.")
        await bench.table.assign(handed.id, gm.id, Occupant())
    resumed = _script_gm(_speak("Mara"), "The shutters rattle.")
    assert await bench.step(handed.id) == "gm"
    assert json.loads(resumed[0])["beat"] == "Continue play."


# ---------------------------------------------------------------- the Director's brief


async def test_the_brief_carries_its_guardrails_and_clocks_from_run_to_run_and_to_the_gm(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    director = await bench.env.load(DirectorService)
    inputs: list[dict] = []

    def prep(messages, seed):
        # A Director that keeps the contract: the persistent section comes over from the previous brief unchanged.
        inputs.append(json.loads(messages[-1].content))
        previous = inputs[-1]["previous_brief"]
        persistent = previous.split("\n\n## Now")[0] if previous else GUARDRAILS
        return f"{persistent}\n\n## Now\nRun {len(inputs)}: {inputs[-1]['trigger']}."

    TestProviderControl.register_responder(Purpose.gm_prep, prep)
    await director.run(game.id, await director.due(game.id))
    async with bench.env.write():
        await bench.table.request_director(game.id, "The party left the plan.")
    await director.run(game.id, await director.due(game.id))
    # Each refresh reads its previous brief whole, the persistent section included, and so does the GM's next beat.
    assert [i["previous_brief"] for i in inputs] == ["", f"{GUARDRAILS}\n\n## Now\nRun 1: open."]
    assert inputs[1]["instruction"] == "The party left the plan."
    brief = f"{GUARDRAILS}\n\n## Now\nRun 2: request."
    assert (await bench.games.game(game.id)).director_brief == brief
    seen = _script_gm(_speak("Mara"), "The bell keeps ringing.")
    assert await bench.step(game.id) == "gm"
    assert json.loads(seen[0])["director_brief_update"] == brief
    # A compacted GM conversation keeps the same brief verbatim beside its summary.
    async with bench.env.read():
        records = json.loads(await bench.turns.private_records(gm))
    assert records["director_brief"] == brief


async def test_the_director_runs_on_the_shared_persona_without_the_front_stage_rules_or_preferences(bench, wire):
    game = await _game(bench, "core", bench.me(), gm_persona="Dry, brisk and fair.")
    director = await bench.env.load(DirectorService)
    await director.run(game.id, await director.due(game.id))
    (prep,) = wire
    sent = blocks(prep.info.instructions)
    assert list(sent) == ["engine_kernel", "frozen_reference", "gm_persona"]
    assert (sent["engine_kernel"], sent["gm_persona"]) == (DIRECTOR_BASE, "Dry, brisk and fair.")
    assert "core_rules" not in frozen_reference(prep.info.instructions)
    # Its input holds what it plans from: the trigger, the previous brief, the scene and the live state.
    assert {"trigger", "previous_brief", "scene", "live_state", "recent_events"} <= set(json.loads(prep.prompt))
    # It reads the library but has none of the front stage's tools that change the table.
    names = {tool.name for tool in prep.info.function_tools}
    assert {"search_docs", "list_docs", "read_doc"} <= names
    assert not names & {
        "roll_dice",
        "calculate",
        "update_scene",
        "give_clue",
        "handoff",
        "write_note",
        "notify_director",
    }


# ---------------------------------------------------------------- M0 and M1


async def test_the_kernel_leaves_each_tools_manual_to_its_schema(bench):
    game = await bench.open()
    seat = (await bench.seats(game.id))["GM"]
    async with bench.env.read() as repos:
        content = (await bench.games.version(game)).content
        visibility = await bench.table.scene_visibility(game)
        last = await repos.game_events.last_seq(game.id)
    turns = bench.turns
    tools = TurnTools(
        game, seat, content, bench.table, turns.rule_tool_service, turns.transaction, last, visibility, last
    ).catalogue()
    assert len(tools) == 10
    manuals = {tool.name: " ".join([tool.description, *_descriptions(dict(tool.parameters))]) for tool in tools}
    cross_tool = [_words(rule) for rule in CROSS_TOOL_RULES]
    for kernel in (GM_BASE, DIRECTOR_BASE):
        words, runs = _words(kernel), _runs(kernel)
        for name, manual in manuals.items():
            # No sentence or clause of a tool's own description or parameters is repeated in the kernel.
            for clause in re.split(r"(?<=[.;:])\s+", manual):
                if len(clause.split()) >= 5:
                    assert _words(clause) not in words, (name, clause)
            # The kernel shares no run of seven words with a tool, except the rules it states for every tool.
            shared = _runs(manual) & runs
            assert all(any(f" {run} " in rule for rule in cross_tool) for run in shared), (name, shared)
    # The parameter manuals the kernel used to repeat.
    for retired in (
        "complete formula",
        "a reason saying what success or failure means",
        "kh/kl",
        "1-based index",
        "committed_edits",
        "docs[",
        "takes effect together with that narration",
        "A second handoff in the same beat is rejected",
        "a hidden roll announces only",
        "Use an established time",
        "page by page",
        "a reference takes no prefix",
        "read_doc returns live attributes",
        "it never blocks the beat",
        "write the final scene as your narration",
        "In initiative",
    ):
        assert retired.casefold() not in f"{GM_BASE}\n{DIRECTOR_BASE}".casefold(), retired
