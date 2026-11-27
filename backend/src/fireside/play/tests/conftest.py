from __future__ import annotations

from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass, field

import pytest
from fireside.agents.host import AgentHost
from fireside_kernel.ids import EntityId, GameId, SeatId
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.config import LlmConfig
from fireside.llm.gateway import build_gateway
from fireside.llm.testing import TestProviderControl
from fireside.play import offline
from fireside.play.service.games import GameService
from fireside.play.service.turns import TurnService
from fireside.play.service.table import TableService
from fireside_models.play import Game, GameEvent, Occupant, Seat, SeatPlan
from fireside.play.dice import Dice
from fireside.store.orm.transaction import transaction_scope
from fireside.store.testing import Env, Seeded, make_env, seed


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

    async def book(self, game_id: GameId, seat_id: SeatId) -> dict[str, str]:
        async with self.env.read():
            found = await self.games.book(game_id, seat_id)
        return {entry.title: entry.text for entry in found.entries}

    async def visible(self, game_id: GameId, seat_id: SeatId | None) -> list[GameEvent]:
        async with self.env.read() as repos:
            return list(await repos.game_events.visible(game_id, seat_id))

    async def step(self, game_id: GameId, *, force: bool = False) -> str:
        """Run one worker step and return its outcome."""
        async with self.env.read():
            step = await self.games.next_step(game_id, force=force)
        if step.kind in ("gm", "seat") and step.seat_id:
            await self.turns.run(game_id, step.seat_id)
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
        LlmConfig(model="test"),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )
    dice = LoadedDice()
    env.container.bind_instance(AgentHost, AgentHost(gateway))
    env.container.bind_instance(Dice, dice)
    yield Bench(
        env=env,
        seeded=seeded,
        games=await env.load(GameService),
        table=await env.load(TableService),
        turns=await env.load(TurnService),
        dice=dice,
    )
    await env.db.dispose()
