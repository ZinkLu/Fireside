"""Where GM preparation finds its material (#78), on the bundled adventures.

A game reads the sources it binds and nothing else. Spring Pavilion declares no world, so the public reference
library its installation brings along stays out of its games: the frozen reference lists no world, and a search for a
library document finds nothing. Sunken Belfry binds that library, so the reference lists it and both the
front-stage GM and the backstage Director find and read its documents. A seated player's card is named in the
frozen reference but none of it is copied there, so the GM reads it before ruling on what the character knows.

Whether a live model spends its preparation well on these surfaces is measured separately.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field

import pytest
from fireside_dice import Dice
from fireside_files.blobs import LocalFsBlobStore
from fireside_files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_kernel.blobs import BlobStore
from fireside_kernel.errors import ValidationError

from fireside_agents.config import AgentsConfig
from fireside_agents.host import AgentHost
from fireside_agents.service.conversations import FiresideConversationStore
from fireside_agents.tools import TurnDeps
from fireside_llm.config import LlmConfig
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.testing import TestProviderControl
from fireside_media.config import MediaConfig
from fireside_media.probes import AudioProbe, ImageProbe
from fireside_media.service.avatars import MediaAvatarFiles
from fireside_models.agents import AgentTrace
from fireside_models.ids import GameId, ModuleVersionId
from fireside_models.llm import CallContext, Purpose
from fireside_models.module import ModuleContent
from fireside_models.play import Game, Occupant, Seat, SeatPlan
from fireside_authoring.avatars import AvatarFiles
from fireside_play import offline
from fireside_play.prompts import DIRECTOR_BASE, NARRATOR_BASE
from fireside_play.service.agent_tools import ToolRole, TurnTools, documents_by_path
from fireside_play.service.director import DirectorService
from fireside_play.service.games import GameService
from fireside_play.service.table import TableService
from fireside_play.service.turns import TurnService
from fireside_samples.play import load_play_sample, load_world_folder
from fireside_samples.service.installs import SampleService
from fireside_store.orm.transaction import transaction_scope
from fireside_authoring.markdown.world import parse_world_folder
from tests.support.env import Env, make_env
from tests.support.public_output import narration

#: A creature of the public reference library that neither bundled adventure copies or rewrites.
LIBRARY_ONLY = "Aboleth"
#: The ideographic full stop that ends a sentence of the Chinese adventure.
FULL_STOP = chr(0x3002)


class Faces:
    def roll(self, sides: int) -> int:
        return 10


@dataclass
class Traces:
    recorded: list[AgentTrace] = field(default_factory=list)

    async def record(self, trace: AgentTrace) -> None:
        self.recorded.append(trace)

    def tool_calls(self, purpose: Purpose) -> list[list[tuple[str, dict]]]:
        return [[(c.name, c.args) for c in t.tool_calls] for t in self.recorded if t.purpose == purpose.value]


@dataclass
class Table:
    env: Env
    traces: Traces
    games: GameService
    table: TableService
    turns: TurnService

    async def install(self, sample: str) -> ModuleVersionId:
        async with self.env.read():
            return (await (await self.env.load(SampleService)).install(sample)).module_version_id

    async def open(self, version_id: ModuleVersionId, *plans: SeatPlan) -> tuple[Game, dict[str, Seat], ModuleContent]:
        async with self.env.write() as repos:
            game = await self.games.open(version_id, plans=plans)
            seats = {seat.name: seat for seat in await repos.seats.for_game(game.id)}
            content = (await self.games.version(game)).content
        return game, seats, content

    async def reference(self, game_id: GameId) -> dict:
        async with self.env.read() as repos:
            game = await self.games.game(game_id)
            content = (await self.games.version(game)).content
            return json.loads(await self.turns.reference(game, content, await repos.seats.for_game(game_id)))

    async def tools(self, game_id: GameId, role: ToolRole) -> tuple[TurnTools, TurnDeps]:
        async with self.env.read() as repos:
            game = await self.games.game(game_id)
            seats = await repos.seats.for_game(game_id)
            gm = next(seat for seat in seats if seat.role == "gm")
            content = (await self.games.version(game)).content
            vis = await self.table.scene_visibility(game)
            last = await repos.game_events.last_seq(game_id)
        tools = TurnTools(
            game,
            gm,
            content,
            self.table,
            self.turns.rule_tool_service,
            self.turns.transaction,
            last,
            vis,
            last,
            role=role,
        )
        return tools, TurnDeps(role="gm", ctx=CallContext(game_id=game_id, seat_id=gm.id), config=AgentsConfig())

    async def step(self, game_id: GameId) -> str:
        """Run one step the way a game room does, the Director's opening run included."""
        async with self.env.read():
            step = await self.games.next_step(game_id)
            if step.kind == "gm" and step.seat_id:
                director = await self.env.load(DirectorService)
                if (trigger := await director.due(game_id)) is not None and trigger.reason == "open":
                    await director.run(game_id, trigger)
            if step.kind in ("gm", "seat") and step.seat_id:
                await self.turns.run(game_id, step.seat_id)
        return step.kind


@pytest.fixture
async def table(tmp_path) -> AsyncGenerator[Table]:
    env = await make_env(tmp_path)
    env.container.bind_instance(BlobStore, LocalFsBlobStore(tmp_path / "blobs"))
    env.container.bind_instance(ImageProbe, PillowImageProbe())
    env.container.bind_instance(AudioProbe, SimpleAudioProbe())
    env.container.bind_instance(MediaConfig, MediaConfig())
    env.container.bind_async(AvatarFiles, lambda: env.container.load(MediaAvatarFiles))
    gateway = build_gateway(
        LlmConfig(model="test"),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    traces = Traces()
    env.container.bind_instance(
        AgentHost, AgentHost(gateway, windows=await env.load(FiresideConversationStore), traces=traces)
    )
    env.container.bind_instance(Dice, Faces())
    TestProviderControl.reset()
    offline.install()
    yield Table(
        env=env,
        traces=traces,
        games=await env.load(GameService),
        table=await env.load(TableService),
        turns=await env.load(TurnService),
    )
    TestProviderControl.reset()
    offline.install()
    await env.db.dispose()


def _library(sample: str):
    """The public reference library a bundled adventure installs from its world folder, as its binding names it."""
    spec = load_play_sample(sample).spec
    return parse_world_folder(spec.world_folder, load_world_folder(spec)).binding


def _payload(result: str) -> dict:
    """The JSON a tool returned, as the offline model reads it after the tool's name in brackets."""
    return json.loads(result.split("] ", 1)[1] if result.startswith("[") else result)


def _scripted(purpose: Purpose, steps: list) -> list[str]:
    """Answer one agent's calls with the given steps; a callable step builds its call from the previous result."""
    seen: list[str] = []
    queue = iter(steps)

    def respond(messages, seed) -> str:
        seen.append(messages[-1].content)
        step = next(queue)
        step = step(messages[-1].content) if callable(step) else step
        return step if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(purpose, respond)
    return seen


async def test_an_adventure_that_binds_no_world_keeps_the_library_it_installed_out_of_play(table):
    version = await table.install("spring-pavilion")
    library = _library("spring-pavilion")
    async with table.env.read() as repos:
        # The installation brings the public reference library along as an editable world of its own...
        assert (await repos.worlds.get(library.world_id)) is not None
    game, _, content = await table.open(version)
    # ...but the adventure binds no world, so its games list none and never reach it.
    assert content.sources == ()
    reference = await table.reference(game.id)
    assert reference["adventure"] == content.title
    assert set(reference["library_counts"]) == {"module", "rule"}
    roles: tuple[ToolRole, ...] = ("gm", "director")
    for role in roles:
        tools, deps = await table.tools(game.id, role)
        found = json.loads(await tools.search_docs(deps, LIBRARY_ONLY))
        assert found["results"] == []
        # Browsing finds no world either: the scope is not bound, so it lists nothing.
        assert json.loads(await tools.list_docs(deps, scope="world")) == {"items": [], "total": 0, "has_more": False}
        with pytest.raises(ValidationError, match=f"No document of this game matches '{LIBRARY_ONLY}'"):
            await tools.read_doc(deps, LIBRARY_ONLY)
    # Both prompts say to trust those counts rather than look for an absent source.
    for prompt in (NARRATOR_BASE, DIRECTOR_BASE):
        assert (
            "library_counts lists exactly which sources are bound, the module, its worlds and its rules, with how many "
            "documents of each doc_type they hold, so never look for a source that is absent." in prompt
        )


async def test_an_adventure_that_binds_the_library_lets_the_gm_and_the_director_consult_it(table):
    version = await table.install("sunken-belfry")
    library = _library("sunken-belfry")
    game, _, content = await table.open(version)
    assert content.sources == (library,)
    reference = await table.reference(game.id)
    assert reference["library_counts"]["world"]["names"] == [library.name]
    # The front-stage GM finds a library document the adventure does not copy and reads it by the ref it was given.
    tools, deps = await table.tools(game.id, "gm")
    found = json.loads(await tools.search_docs(deps, LIBRARY_ONLY))
    ref = found["results"][0]["ref"]
    assert found["results"][0]["name"] == LIBRARY_ONLY and found["results"][0]["doc_type"] == "creature"
    assert ref not in documents_by_path(content)
    read = json.loads(await tools.read_doc(deps, ref))
    assert (read["name"], read["doc_type"], read["attributes"]["hp"]) == (LIBRARY_ONLY, "creature", 150)
    # Browsing the library's creatures pages through exactly as many as the reference counts.
    creatures = reference["library_counts"]["world"]["doc_types"]["creature"]
    listed = json.loads(await tools.list_docs(deps, scope="world", doc_type="creature", limit=50))
    assert (listed["total"], listed["has_more"], len(listed["items"])) == (
        creatures,
        creatures > 50,
        min(creatures, 50),
    )
    # The Director prepares from the same bound library: a search, then a read of the ref that search returned.
    brief = "## Now\nThe bell tolls.\n\n## Cast and knowledge\n-\n\n## Threads\n-\n\n## Cues\n-"
    _scripted(
        Purpose.gm_prep,
        [
            {"tool_name": "search_docs", "arguments": {"query": LIBRARY_ONLY, "doc_type": "creature"}},
            lambda result: {"tool_name": "read_doc", "arguments": {"ref": _payload(result)["results"][0]["ref"]}},
            brief,
        ],
    )
    director = await table.env.load(DirectorService)
    async with table.env.read():
        await director.run(game.id, await director.due(game.id))
        assert (await table.games.game(game.id)).director_brief == brief
    ((search, reading),) = table.traces.tool_calls(Purpose.gm_prep)
    assert search == ("search_docs", {"query": LIBRARY_ONLY, "doc_type": "creature"})
    assert reading == ("read_doc", {"ref": ref})
    (prep,) = [t for t in table.traces.recorded if t.purpose == Purpose.gm_prep.value]
    assert [call.error for call in prep.tool_calls] == [None, None]
    assert f'"name": "{LIBRARY_ONLY}"' in prep.tool_calls[1].result_preview


async def test_the_gm_reads_a_players_card_before_ruling_on_what_the_character_knows(table):
    version = await table.install("spring-pavilion")
    async with table.env.read() as repos:
        frozen = (await repos.module_versions.get(version)).content
    card = next(entity for entity, role in frozen.seated if role == "player")
    # What the card says its character knows at the start: the closing sentence of its starting knowledge.
    *_, claim, _ = card.body_markdown.strip().split(FULL_STOP)
    claim = claim.strip() + FULL_STOP
    assert len(claim) > 10 and claim in card.body_markdown
    me = SeatPlan(entity_id=card.id, occupant=Occupant(kind="human", display_name="Me"))
    game, seats, content = await table.open(version, me)
    path = next(path for path, doc in documents_by_path(content).items() if doc.id == card.id)
    player = next(seat for seat in seats.values() if seat.entity_id == card.id)
    reference = await table.reference(game.id)
    # The reference names the card and its seat but carries none of its text, so it is unread until read_doc.
    assert {"name": player.name, "role": "player", "ref": path} in reference["seated_cast"]
    assert claim not in json.dumps(reference, ensure_ascii=False)
    _scripted(
        Purpose.gm_turn,
        [
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": [player.name]}},
            narration("The snow ticks against the shutters."),
            {"tool_name": "read_doc", "arguments": {"ref": path}},
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": [player.name]}},
            narration("The room waits on the next word."),
        ],
    )
    assert await table.step(game.id) == "gm"
    async with table.env.write():
        await table.table.post(game.id, player.id, speech=claim)
    assert await table.step(game.id) == "gm"
    # The beat that rules on the claim reads the card first, and the read returns the claimed knowledge verbatim.
    *_, ruling = table.traces.tool_calls(Purpose.gm_turn)
    assert [name for name, _ in ruling] == ["read_doc", "handoff"]
    assert ruling[0][1] == {"ref": path} and ruling[1][1]["speakers"] == [player.name]
    tools, deps = await table.tools(game.id, "gm")
    assert claim in json.loads(await tools.read_doc(deps, path))["body"]
    assert "Do not treat an unread character card as proof of what a character does not know; read it first." in (
        NARRATOR_BASE
    )
    assert "every starting player character's card, noting each one's starting knowledge with its document path" in (
        DIRECTOR_BASE
    )


async def test_the_channel_judge_reads_the_frozen_public_card_and_rule_title(table):
    from fireside_play.service.channel import ChannelService

    version = await table.install("spring-pavilion")
    game, _, content = await table.open(version)
    async with table.env.read():
        profile = await (await table.env.load(ChannelService)).public_profile(game)
    assert content.front_page_card is not None
    assert profile == {
        "title": content.title,
        "description": content.front_page_card.description,
        "rules": "D&D SRD 5.2.1",
    }
    # Only the lobby card: the GM premise of module.md never reaches the decision model.
    assert content.seed.strip() and content.seed.strip()[:40] not in json.dumps(profile, ensure_ascii=False)
