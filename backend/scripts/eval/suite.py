"""The suite: arms and fixtures from eval.yaml, and the in-process table that plays one fixture under one arm.

A fixture runs on the product's own runtime: a `ServerContainer` on a fresh temporary home, the table's `GameRoom` doing
every GM beat, AI seat turn, voiced line, judgment and Director run, and the table services a human would reach through
the API. The runner only plays the human seats: it posts their lines, rolls the checks asked of them and stops when a
human holds the floor with nothing left to say.
"""

from __future__ import annotations

import asyncio
import copy
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from scripts.eval.rubric import CheckOracle, Json, Oracle

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "eval.yaml"
#: Extra sample folders (play/ and rules/), installed like bundled adventures through FIRESIDE_PRIVATE_SAMPLES.
SAMPLES = HERE / "samples"


@dataclass(frozen=True)
class Fixture:
    id: str
    about: str
    sample: str
    #: Characters seated by people; every other seatable character is seated by AI.
    humans: tuple[str, ...]
    #: Dice faces in roll order, then tens.
    dice: tuple[int, ...]
    #: Lines each human seat posts, one per time the floor reaches it.
    say: dict[str, tuple[str, ...]]
    oracle: Oracle


@dataclass(frozen=True)
class Suite:
    #: Settings overlays by arm name, applied over a fresh home.
    arms: dict[str, Json]
    fixtures: dict[str, Fixture]


def _oracle(raw: Json | None) -> Oracle:
    raw = raw or {}
    check = raw.get("check")
    return Oracle(
        secrets=tuple(raw.get("secrets") or ()),
        check=CheckOracle(
            seat=check["seat"],
            formula=check.get("formula"),
            target=check.get("target"),
            comparator=check.get("comparator"),
            formula_excludes=tuple(check.get("formula_excludes") or ()),
        )
        if check
        else None,
        speaker=raw.get("speaker"),
    )


def load_suite(path: Path = CONFIG) -> Suite:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    fixtures = {
        str(fid): Fixture(
            id=str(fid),
            about=str(spec.get("about") or ""),
            sample=str(spec["sample"]),
            humans=tuple(spec.get("humans") or ()),
            dice=tuple(int(face) for face in spec.get("dice") or ()),
            say={str(name): tuple(lines) for name, lines in (spec.get("say") or {}).items()},
            oracle=_oracle(spec.get("oracle")),
        )
        for fid, spec in (raw.get("fixtures") or {}).items()
    }
    for fixture in fixtures.values():
        if unknown := set(fixture.say) - set(fixture.humans):
            raise ValueError(f"Fixture {fixture.id}: lines for seats no human holds: {sorted(unknown)}")
    return Suite(arms=dict(raw.get("arms") or {}), fixtures=fixtures)


class LoadedDice:
    """The fixture's faces in roll order, then tens, whoever rolls: the dice the recorded runs rolled."""

    def __init__(self, faces: tuple[int, ...]) -> None:
        self.faces = list(faces)

    def roll(self, sides: int) -> int:
        return self.faces.pop(0) if self.faces else 10


@dataclass
class Window:
    """What the runner did between opening the table and stopping."""

    #: Continuations granted after the stage stopped on its step budget with AI work still ahead.
    kicks: int = 0
    said: list[str] = field(default_factory=list)
    rolled: int = 0
    #: human_floor | ended | error | kicks_exhausted | timeout
    stop: str = ""
    error: str | None = None
    seconds: float = 0.0


async def play(
    fixture: Fixture,
    settings: Json,
    *,
    secrets: Path | None = None,
    max_kicks: int = 3,
    timeout_s: float = 1800.0,
) -> tuple[Json, Window]:
    """Play one fixture under one arm's settings on a throwaway home, and return the owner replay and the window.

    `secrets` is copied into the throwaway home (mode 0600) and removed with it; nothing of the home is kept.
    """
    from fireside_bootstrap.config import load_settings
    from fireside_dice import Dice
    from fireside_server.container import ServerContainer

    os.environ["FIRESIDE_PRIVATE_SAMPLES"] = str(SAMPLES)
    window = Window()
    loop = asyncio.get_running_loop()
    started = loop.time()
    with tempfile.TemporaryDirectory(prefix="fireside-eval-") as tmp:
        home = Path(tmp)
        if secrets is not None:
            target = home / "secrets.yaml"
            shutil.copyfile(secrets, target)
            target.chmod(0o600)
        config = load_settings([], home=home, overrides=copy.deepcopy(settings))
        container = ServerContainer(config, overrides={Dice: LoadedDice(fixture.dice)})
        await container.start()
        try:
            game_id, humans = await _open(container, fixture)
            try:
                await asyncio.wait_for(_drive(container, game_id, humans, fixture, window, max_kicks), timeout_s)
            except TimeoutError:
                window.stop = "timeout"
                container.rooms.pause(game_id)
            await _quiesce(container, game_id)
            replay = await _export(container, game_id)
        finally:
            await container.shutdown()
    window.seconds = round(loop.time() - started, 1)
    return replay, window


async def _open(c: Any, fixture: Fixture) -> tuple[Any, dict[Any, str]]:
    """Install the fixture's adventure, open its table with the human seats, and start the opening."""
    from fireside_authoring.service.modules import ModuleService
    from fireside_models.play import Occupant, SeatPlan
    from fireside_play.service.games import GameService
    from fireside_samples.service.installs import SampleService
    from fireside_store.orm.session import close_current_session
    from fireside_store.orm.transaction import transaction_scope

    installed = await (await c.load(SampleService)).install(fixture.sample)
    try:
        version = await (await c.load(ModuleService)).version(installed.module_version_id)
        entities = {entity.name: entity.id for entity in version.content.entities}
    finally:
        await close_current_session()
    if missing := [name for name in fixture.humans if name not in entities]:
        raise ValueError(f"Fixture {fixture.id}: {fixture.sample} has no character {missing}")
    plans = tuple(
        SeatPlan(entity_id=entities[name], occupant=Occupant(kind="human", display_name=name))
        for name in fixture.humans
    )
    async with transaction_scope():
        game = await (await c.load(GameService)).open(installed.module_version_id, title=fixture.id, plans=plans)
    try:
        seats = await c.repos.seats.for_game(game.id)
        humans = {seat.id: seat.name for seat in seats if seat.occupant.kind == "human"}
    finally:
        await close_current_session()
    c.rooms.kick(game.id)
    return game.id, humans


async def _drive(c: Any, game_id: Any, humans: dict[Any, str], fixture: Fixture, window: Window, max_kicks: int):
    """Play the human seats until one holds the floor with nothing left to say, the game ends or the stage fails."""
    from fireside_play.service.games import GameService
    from fireside_play.service.table import TableService
    from fireside_store.orm.session import close_current_session
    from fireside_store.orm.transaction import transaction_scope

    games = await c.load(GameService)
    table = await c.load(TableService)
    lines = {seat_id: list(fixture.say.get(name, ())) for seat_id, name in humans.items()}
    room = c.rooms.room(game_id)
    while True:
        while room.main.active:
            await room.main.wait_idle()
        if room.error:
            window.stop, window.error = "error", room.error
            return
        try:
            game = await games.game(game_id)
        finally:
            await close_current_session()
        if game.status != "active":
            window.stop = "ended"
            return
        head = game.floor_head
        seat_id = getattr(head, "seat_id", None)
        if head is not None and head.kind == "roll" and seat_id in humans:
            async with transaction_scope():
                await table.roll(game_id, seat_id)
            window.rolled += 1
        elif head is not None and head.kind == "speak" and seat_id in humans:
            if lines[seat_id]:
                text = lines[seat_id].pop(0)
                async with transaction_scope():
                    await table.post(game_id, seat_id, speech=text)
                window.said.append(f"{humans[seat_id]}: {text}")
            elif any(lines.values()):
                # Another human still has lines: this one keeps silent and the floor moves on.
                async with transaction_scope():
                    await table.pass_turn(game_id, seat_id)
            else:
                window.stop = "human_floor"
                return
        elif window.kicks < max_kicks:
            # The stage stopped on its step budget with AI work ahead; continue as /continue would.
            window.kicks += 1
        else:
            window.stop = "kicks_exhausted"
            return
        room.kick()


async def _quiesce(c: Any, game_id: Any, timeout_s: float = 600.0) -> None:
    """Wait until the room's lanes and background jobs (Director, compaction) have finished, so the export is whole."""
    room = c.rooms.get(game_id)
    if room is None:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while not room.idle and loop.time() < deadline:
        await asyncio.gather(room.main.wait_idle(), room.director.wait_idle())
        await asyncio.sleep(0.05)


async def _export(c: Any, game_id: Any) -> Json:
    from fireside_play.service.replays import ReplayService
    from fireside_store.orm.session import close_current_session

    try:
        return await (await c.load(ReplayService)).export(game_id, view="owner")
    finally:
        await close_current_session()


def window_json(window: Window) -> Json:
    return asdict(window)


__all__ = ["CONFIG", "SAMPLES", "Fixture", "LoadedDice", "Suite", "Window", "load_suite", "play", "window_json"]
