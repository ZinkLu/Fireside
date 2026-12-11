from __future__ import annotations

from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass, field

import pytest
from fireside.agents.host import AgentHost
from fireside.agents.service.conversations import FiresideConversationStore
from fireside.models.ids import EntityId, GameId, SeatId
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.config import LlmConfig
from fireside.llm.gateway import build_gateway
from fireside.llm.testing import TestProviderControl
from fireside.play import offline
from fireside.play.service.channel import ChannelService
from fireside.play.service.director import DirectorService
from fireside.play.service.games import GameService
from fireside.play.service.turns import TurnService
from fireside.play.service.table import TableService
from fireside.models.play import Game, GameEvent, Occupant, Seat, SeatPlan
from fireside_dice import Dice
from fireside.store.orm.transaction import transaction_scope
from tests.support.env import Env, Seeded, make_env, seed
from tests.support.jev import DECISION_LANE


class LoadedDice:
    """Yield the supplied values, then roll ten on every call."""

    def __init__(self, *faces: int) -> None:
        self.faces = list(faces)

    def roll(self, sides: int) -> int:
        return self.faces.pop(0) if self.faces else 10


@dataclass
class Bench:
    """A saved module and playable table with the offline model provider."""

    env: Env
    seeded: Seeded
    games: GameService
    table: TableService
    windows: FiresideConversationStore
    turns: TurnService
    dice: LoadedDice
    opened: list[GameId] = field(default_factory=list)

    async def open(self, *plans: SeatPlan, title: str = "") -> Game:
        async with self.env.write():
            game = await self.games.open(self.seeded.version_id, title=title, plans=plans)
        self.opened.append(game.id)
        return game

    def me(self, name: str = "Mara") -> SeatPlan:
        return SeatPlan(entity_id=self.entity(name), occupant=Occupant(kind="human", display_name="Me"))

    def human_gm(self) -> SeatPlan:
        return SeatPlan(entity_id=None, occupant=Occupant(kind="human", display_name="GM"))

    def entity(self, name: str) -> EntityId:
        return self.seeded.entity_ids[name]

    async def seats(self, game_id: GameId) -> dict[str, Seat]:
        async with self.env.read() as repos:
            return {seat.name: seat for seat in await repos.seats.for_game(game_id)}

    async def clues(self, game_id: GameId, seat_id: SeatId) -> dict[str, str]:
        """The reveals this seat can see, by title."""
        async with self.env.read() as repos:
            found = await repos.game_events.visible(game_id, seat_id, kinds=("reveal",))
        return {(e.detail.knowledge_title or e.text): e.text for e in found}

    async def visible(self, game_id: GameId, seat_id: SeatId | None) -> list[GameEvent]:
        async with self.env.read() as repos:
            return list(await repos.game_events.visible(game_id, seat_id))

    async def take_turn(self, seat, jobs) -> None:
        """Publish a turn on its seat's agent with a controllable host spawner."""
        from fireside.play.service.seat_agent import SeatAgent

        if seat.role != "gm":
            async with self.env.write():
                await self.table.call_on(seat.game_id, [seat.id])
        async with self.env.read():
            await SeatAgent(self.turns, seat.game_id, seat.id, spawn=jobs.spawn).take_turn()

    async def step(self, game_id: GameId) -> str:
        """Run one step the way a game room does and return its kind."""
        async with self.env.read():
            step = await self.games.next_step(game_id)
            if step.kind == "gm" and step.seat_id:
                director = await self.env.load(DirectorService)
                if (trigger := await director.due(game_id)) is not None and trigger.reason == "open":
                    await director.run(game_id, trigger)
            if step.kind in ("gm", "seat") and step.seat_id:
                await self.turns.run(game_id, step.seat_id)
            elif step.kind == "voice":
                await self.turns.voice(game_id)
            elif step.kind == "judge":
                await (await self.env.load(ChannelService)).judge(game_id)
            elif step.kind == "roll" and step.seat_id is not None:
                async with self.env.write():
                    await self.table.roll(game_id, step.seat_id)
        return step.kind


@pytest.fixture(autouse=True)
def _offline_model() -> Iterator[None]:
    TestProviderControl.reset()
    offline.install()
    yield
    TestProviderControl.reset()
    offline.install()


@pytest.fixture
async def bench(tmp_path) -> AsyncGenerator[Bench]:
    env = await make_env(tmp_path)
    seeded = await seed(env)
    gateway = build_gateway(
        LlmConfig.model_validate({"model": "test", **DECISION_LANE}),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    dice = LoadedDice()
    env.container.bind_instance(AgentHost, AgentHost(gateway, windows=await env.load(FiresideConversationStore)))
    env.container.bind_instance(Dice, dice)
    yield Bench(
        env=env,
        seeded=seeded,
        games=await env.load(GameService),
        table=await env.load(TableService),
        turns=await env.load(TurnService),
        windows=await env.load(FiresideConversationStore),
        dice=dice,
    )
    await env.db.dispose()
