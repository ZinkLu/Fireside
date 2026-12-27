"""The suite: arms and fixtures from eval.yaml, and the in-process table that plays one fixture under one arm.

A fixture runs on the product's own runtime: a `ServerContainer` on a fresh temporary home, the table's `GameRoom` doing
every GM beat, AI seat turn, voiced line, judgment and Director run, and the table services a human would reach through
the API. The runner only plays the human seats: it posts their lines, rolls the checks asked of them and stops when a
human holds the floor with nothing left to say.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml
from fireside_dice import DieSize

from scripts.eval.rubric import CheckOracle, Json, Oracle, ReplyOracle

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "eval.yaml"
#: Extra sample folders (play/ and rules/), installed like bundled adventures through FIRESIDE_PRIVATE_SAMPLES.
SAMPLES = HERE / "samples"


class PackageError(ValueError):
    """The requested local module archive is missing, oversized or no longer matches its pin."""


@dataclass(frozen=True)
class Fixture:
    id: str
    about: str
    sample: str | None
    #: Characters seated by people; every other seatable character is seated by AI.
    humans: tuple[str, ...]
    #: Dice faces in roll order.
    dice: tuple[int, ...]
    #: Lines each human seat posts, one per time the floor reaches it.
    say: dict[str, tuple[str, ...]]
    oracle: Oracle
    #: A local module archive instead of a sample, relative to the suite file.
    package: Path | None = None
    package_sha256: str | None = None
    #: A constant face for each die size, independent of call order.
    fixed_faces: dict[DieSize, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Suite:
    #: Settings overlays by arm name, applied over a fresh home.
    arms: dict[str, Json]
    fixtures: dict[str, Fixture]


def _strings(value: Any, option: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(name, str) or not name.strip() for name in value):
        raise ValueError(f"{option} must be a list of non-blank strings")
    return tuple(value)


def _reply_oracle(value: Any) -> ReplyOracle:
    if not isinstance(value, dict):
        raise ValueError("first_reply must specify asker, voices and mentions")
    asker, mentions = value.get("asker"), value.get("mentions")
    voices = _strings(value.get("voices"), "first_reply.voices")
    if not isinstance(asker, str) or not asker.strip() or not voices:
        raise ValueError("first_reply requires an asker and at least one voice name")
    if not isinstance(mentions, list) or not mentions:
        raise ValueError("first_reply.mentions requires at least one group of terms")
    groups = tuple(_strings(group, "first_reply.mentions") for group in mentions)
    if not all(groups):
        raise ValueError("Each first_reply.mentions group needs at least one term")
    return ReplyOracle(asker.strip(), voices, groups)


def _oracle(raw: Json | None) -> Oracle:
    raw = raw or {}
    check = raw.get("check")
    audience = raw.get("final_audience")
    status = raw.get("final_status")
    if status not in (None, "active", "ended"):
        raise ValueError("final_status must be active or ended")
    changes = raw.get("changed_players", {})
    if not isinstance(changes, dict) or any(not isinstance(key, str) or not key.strip() for key in changes):
        raise ValueError("changed_players must map attribute keys to lists of player names")
    return Oracle(
        secrets=tuple(raw.get("secrets") or ()),
        final_audience=_strings(audience, "final_audience") if audience is not None else None,
        final_status=status,
        changed_players={key: _strings(names, f"changed_players.{key}") for key, names in changes.items()},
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
        first_reply=_reply_oracle(raw["first_reply"]) if "first_reply" in raw else None,
    )


def _fixed_faces(raw: Any) -> dict[DieSize, int]:
    error = "fixed_faces must map distinct die sizes (2-1000 or F) to valid integer faces"
    if not isinstance(raw, dict):
        raise ValueError(error)
    faces: dict[DieSize, int] = {}
    for size, face in raw.items():
        sides = "F" if size == "f" else size
        if type(face) is not int or sides in faces:
            raise ValueError(error)
        if sides == "F":
            if face not in (-1, 0, 1):
                raise ValueError(error)
        elif type(sides) is not int or not 2 <= sides <= 1000 or not 1 <= face <= sides:
            raise ValueError(error)
        faces[sides] = face
    return faces


def load_suite(path: Path = CONFIG) -> Suite:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    fixtures = {
        str(fid): Fixture(
            id=str(fid),
            about=str(spec.get("about") or ""),
            sample=str(spec["sample"]) if spec.get("sample") else None,
            package=path.parent / spec["package"] if spec.get("package") else None,
            package_sha256=spec.get("package_sha256"),
            humans=tuple(spec.get("humans") or ()),
            dice=tuple(int(face) for face in spec.get("dice") or ()),
            fixed_faces=_fixed_faces(spec.get("fixed_faces", {})),
            say={str(name): tuple(lines) for name, lines in (spec.get("say") or {}).items()},
            oracle=_oracle(spec.get("oracle")),
        )
        for fid, spec in (raw.get("fixtures") or {}).items()
    }
    for fixture in fixtures.values():
        if bool(fixture.sample) == bool(fixture.package):
            raise ValueError(f"Fixture {fixture.id}: specify exactly one of sample and package")
        if fixture.package_sha256 is not None and not fixture.package:
            raise ValueError(f"Fixture {fixture.id}: package_sha256 requires a package")
        if fixture.fixed_faces and fixture.dice:
            raise ValueError(f"Fixture {fixture.id}: choose either dice or fixed_faces")
        if unknown := set(fixture.say) - set(fixture.humans):
            raise ValueError(f"Fixture {fixture.id}: lines for seats no human holds: {sorted(unknown)}")
    return Suite(arms=dict(raw.get("arms") or {}), fixtures=fixtures)


class LoadedDice:
    """Replay a sequence or hold each die size fixed across different orders of checks."""

    def __init__(self, faces: tuple[int, ...], fixed_faces: dict[DieSize, int] | None = None) -> None:
        self.faces = list(faces)
        self.fixed_faces = _fixed_faces(fixed_faces if fixed_faces is not None else {})

    def roll(self, sides: DieSize) -> int:
        if sides == "F":
            face = self.faces.pop(0) if self.faces else self.fixed_faces.get("F", 0)
            if face not in (-1, 0, 1):
                raise ValueError("A dF face must be -1, 0 or 1")
            return face
        if self.fixed_faces:
            return self.fixed_faces.get(sides, sides // 2)
        return self.faces.pop(0) if self.faces else min(10, sides)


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
    package_sha256: str | None = None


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
        container = ServerContainer(config, overrides={Dice: LoadedDice(fixture.dice, fixture.fixed_faces)})
        await container.start()
        try:
            game_id, humans = await _open(container, fixture, window)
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


def _read_package(path: Path, expected: str | None) -> tuple[bytes, str]:
    from fireside_authoring.service.packages import MAX_PACKAGE_BYTES

    try:
        with path.open("rb") as archive:
            data = archive.read(MAX_PACKAGE_BYTES + 1)
    except OSError as error:
        raise PackageError(f"Cannot read module archive: {error}") from error
    if len(data) > MAX_PACKAGE_BYTES:
        raise PackageError(f"Module archive exceeds the size limit: {path}")
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and digest != expected:
        raise PackageError(f"Module archive digest changed: {path}")
    return data, digest


async def _open(c: Any, fixture: Fixture, window: Window) -> tuple[Any, dict[Any, str]]:
    """Install the fixture's adventure, open its table with the human seats, and start the opening."""
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.packages import ModulePackageService
    from fireside_models.play import Occupant, SeatPlan
    from fireside_play.service.games import GameService
    from fireside_samples.service.installs import SampleService
    from fireside_store.orm.session import close_current_session
    from fireside_store.orm.transaction import transaction_scope

    try:
        if fixture.package is not None:
            data, window.package_sha256 = _read_package(fixture.package, fixture.package_sha256)
            packages = await c.load(ModulePackageService)
            parsed = await packages.prepare_import(data)
            async with transaction_scope():
                version = await packages.install(parsed)
        else:
            installed = await (await c.load(SampleService)).install(fixture.sample)
            version = await (await c.load(ModuleService)).version(installed.module_version_id)
        entities = {entity.name: entity.id for entity in version.content.entities}
    finally:
        await close_current_session()
    if missing := [name for name in fixture.humans if name not in entities]:
        raise ValueError(f"Fixture {fixture.id}: {fixture.sample or fixture.package} has no character {missing}")
    plans = tuple(
        SeatPlan(entity_id=entities[name], occupant=Occupant(kind="human", display_name=name))
        for name in fixture.humans
    )
    async with transaction_scope():
        game = await (await c.load(GameService)).open(version.id, title=fixture.id, plans=plans)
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


__all__ = [
    "CONFIG",
    "SAMPLES",
    "Fixture",
    "LoadedDice",
    "PackageError",
    "Suite",
    "Window",
    "load_suite",
    "play",
    "window_json",
]
