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
import io
import os
import random
import shutil
import tempfile
import zipfile
from collections import deque
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml
from fireside_dice import DieSize, parse_formula
from fireside_kernel.redaction import Redactor

from scripts.eval.dynamic import DynamicPlayer
from scripts.eval.live import LUNA, SOL, STUB
from scripts.eval.rubric import CheckOracle, Json, Oracle, ReplyOracle, infer_language, requested_language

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
    dice: dict[str, dict[DieSize, list[int]]]
    steps: tuple[Json, ...]
    oracle: Oracle
    gm_persona: str = ""
    gm_secret_seed: int = 289
    public_seed: int = 289
    split: str = "dev"
    fork: str = ""
    prefix: int = 0
    situation: str = ""
    recall: str = ""
    fast: bool = False
    #: A local module archive or Markdown source directory, relative to the suite file.
    package: Path | None = None
    package_sha256: str | None = None
    #: A constant face for each die size, independent of call order.
    fixed_faces: dict[DieSize, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Suite:
    #: Settings overlays by arm name, applied over a fresh home.
    arms: dict[str, Json]
    fixtures: dict[str, Fixture]
    modules: dict[str, Oracle]
    archived: dict[str, Oracle]
    groups: dict[str, set[str]]


def _strings(value: Any, option: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(name, str) or not name.strip() for name in value):
        raise ValueError(f"{option} must be a list of non-blank strings")
    return tuple(value)


def _mentions(mentions: Any) -> tuple[tuple[str, ...], ...]:
    if not isinstance(mentions, list) or not mentions:
        raise ValueError("first_reply.mentions requires at least one group of terms")
    groups = tuple(_strings(group, "first_reply.mentions") for group in mentions)
    if not all(groups):
        raise ValueError("Each first_reply.mentions group needs at least one term")
    return groups


def _reply_oracle(value: Any) -> ReplyOracle:
    if not isinstance(value, dict):
        raise ValueError("first_reply must specify asker, voices and mentions")
    asker, mentions = value.get("asker"), value.get("mentions")
    voices = _strings(value.get("voices"), "first_reply.voices")
    if not isinstance(asker, str) or not asker.strip() or not voices:
        raise ValueError("first_reply requires an asker and at least one voice name")
    followups = value.get("followups", [])
    if not isinstance(followups, list):
        raise ValueError("first_reply.followups must be a list of mention groups")
    return ReplyOracle(
        asker.strip(), voices, _mentions(mentions), value.get("after_success", False), tuple(map(_mentions, followups))
    )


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
    if check and check.get("selection") not in (None, "none", "l", "h"):
        raise ValueError("check.selection must be none, l or h")
    if check and type(check.get("targetless", False)) is not bool:
        raise ValueError("check.targetless must be a boolean")
    if check and check.get("targetless") and check.get("target") is not None:
        raise ValueError("A targetless check cannot have a target")
    if check and "decision" in check and (type(check["decision"]) is not int or check["decision"] < 1):
        raise ValueError("check.decision must be a positive integer")
    if (
        check
        and "card_modifier" in check
        and (
            not check.get("formula")
            or not isinstance(check["card_modifier"], str)
            or not check["card_modifier"].strip()
        )
    ):
        raise ValueError("check.card_modifier requires an attribute path and a formula")
    if type(raw.get("allow_documented_reset", False)) is not bool:
        raise ValueError("allow_documented_reset must be a boolean")
    if clue := raw.get("clue"):
        span = clue.get("decisions", 1)
        if type(span) is not int or span < 1:
            raise ValueError("clue.decisions must be a positive integer")
    fork = raw.get("fork", {})
    if fork and fork.get("field") not in {"fixed_by_source", "dice_determined", "gm_discretionary"}:
        raise ValueError("A fork requires an outcome field tag")
    return Oracle(
        secrets=_strings(raw.get("secrets", []), "secrets"),
        voice_knowers={name: _strings(terms, "voice_knowers") for name, terms in raw.get("voice_knowers", {}).items()},
        language=raw.get("language"),
        conserved=tuple(raw.get("conserved", [])),
        clock=raw.get("clock"),
        allow_documented_reset=raw.get("allow_documented_reset", False),
        wait_pattern=raw.get("wait_pattern"),
        climax=raw.get("climax"),
        clue=raw.get("clue"),
        fork=fork,
        payoff=tuple(raw.get("payoff", [])),
        mechanical=raw.get("mechanical", {}),
        fixed_outcomes=tuple(raw.get("fixed_outcomes", [])),
        final_audience=_strings(audience, "final_audience") if audience is not None else None,
        final_status=status,
        changed_players={key: _strings(names, f"changed_players.{key}") for key, names in changes.items()},
        check=CheckOracle(
            seat=check["seat"],
            formula=check.get("formula"),
            target=check.get("target"),
            targetless=check.get("targetless", False),
            decision=check.get("decision"),
            card_modifier=check.get("card_modifier"),
            comparator=check.get("comparator"),
            selection=check.get("selection"),
            exclude_sides=tuple(check.get("exclude_sides", ())),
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


def _steps(spec: Json) -> tuple[Json, ...]:
    steps = list(spec.get("steps", []))
    for seat, lines in spec.get("say", {}).items():
        steps.extend({"seat": seat, "speech": line} for line in _strings(lines, "say"))
    for step in steps:
        if step.get("seat") not in spec.get("humans", []):
            raise ValueError("A step must name a human seat")
        if bool(step.get("pass_turn")) == bool(step.get("speech") or step.get("action")):
            raise ValueError("Choose speech/action or pass_turn")
        if step.get("when") not in (None, "success", "failure", "rolled", "no_roll"):
            raise ValueError("Unknown step condition")
    return tuple(steps)


def load_suite(path: Path = CONFIG) -> Suite:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    specs = raw.get("fixtures") or {}
    groups = {}
    for file in raw.get("includes", []):
        extra = yaml.safe_load((path.parent / file).read_bytes())
        if specs.keys() & extra.keys():
            raise ValueError("Duplicate fixture ID")
        specs.update(extra)
        groups.setdefault(Path(file).stem, set()).update(extra)
    fixtures = {}
    forks = {}
    for fid, spec in specs.items():
        fixture = Fixture(
            id=str(fid),
            about=str(spec.get("about") or ""),
            sample=spec.get("sample"),
            situation=spec.get("situation", ""),
            recall=spec.get("recall", ""),
            package=path.parent / spec["package"] if spec.get("package") else None,
            package_sha256=spec.get("package_sha256"),
            humans=tuple(spec.get("humans") or ()),
            dice=spec.get("dice", {}),
            fixed_faces=_fixed_faces(spec.get("fixed_faces", {})),
            steps=_steps(spec),
            oracle=_oracle(spec.get("oracle")),
            gm_persona=spec.get("gm_persona", ""),
            gm_secret_seed=spec.get("gm_secret_seed", 289),
            public_seed=spec.get("public_seed", 289),
            split=spec.get("split", "dev"),
            fork=spec.get("fork", ""),
            prefix=spec.get("prefix", 0),
            fast=spec.get("fast", False),
        )
        if sum(map(bool, [fixture.sample, fixture.package, fixture.situation])) != 1:
            raise ValueError(f"Fixture {fid}: specify one adventure source")
        if fixture.package_sha256 is not None and not fixture.package:
            raise ValueError(f"Fixture {fid}: package_sha256 requires a package")
        if fixture.recall and not fixture.situation:
            raise ValueError(f"Fixture {fid}: recall requires a situation")
        if fixture.fixed_faces and fixture.dice:
            raise ValueError(f"Fixture {fid}: choose either dice or fixed_faces")
        if type(fixture.public_seed) is not int:
            raise ValueError(f"Fixture {fid}: public_seed must be an integer")
        ScopedDice(fixture.dice, fixture.fixed_faces, fixture.gm_secret_seed)
        if fixture.fork:
            state = (
                fixture.sample,
                fixture.package,
                fixture.situation,
                fixture.recall,
                fixture.humans,
                fixture.gm_persona,
                fixture.prefix,
                fixture.steps[: fixture.prefix],
                fixture.gm_secret_seed,
                fixture.public_seed,
            )
            if forks.setdefault(fixture.fork, state) != state or not 0 <= fixture.prefix < len(fixture.steps):
                raise ValueError(f"Fixture {fid}: inconsistent fork prefix")
        fixtures[str(fid)] = fixture
    groups["fast"] = {fid for fid, fixture in fixtures.items() if fixture.fast}
    groups["all"] = set(fixtures)
    return Suite(
        dict(raw.get("arms") or {}),
        fixtures,
        {title: _oracle(spec) for title, spec in raw.get("modules", {}).items()},
        {name: _oracle(spec) for name, spec in raw.get("archived", {}).items()},
        groups,
    )


class ScopedDice:
    """Table rolls carry an actor and a secrecy flag. Route them before the size-only Dice protocol."""

    def __init__(self, dice, fixed_faces=None, gm_secret_seed=289, *, public_seed=None):
        self.fixed = _fixed_faces(fixed_faces or {})
        self.secret = random.Random(gm_secret_seed)
        self.public_seed = public_seed
        self.streams = {}
        self.buckets = {}
        self.draws = []
        if not isinstance(dice, dict):
            raise ValueError("dice must map seat names to die sizes and face lists")
        for seat, sizes in dice.items():
            if not isinstance(seat, str) or not isinstance(sizes, dict):
                raise ValueError("Invalid dice bucket")
            for size, faces in sizes.items():
                if not isinstance(faces, list) or not faces:
                    raise ValueError("Expected a nonempty list of faces")
                for face in faces:
                    _fixed_faces({size: face})
                self.buckets[seat, "F" if size == "f" else size] = list(faces)

    def roll(self, sides: DieSize, seat: str = "", *, secret: bool = False) -> int:
        bucket = self.buckets.get((seat, sides))
        if secret:
            face = self.secret.randint(-1, 1) if sides == "F" else self.secret.randint(1, sides)
            source = "gm_secret_seed"
        elif bucket:
            source, face = "bucket", bucket.pop(0)
        elif sides in self.fixed:
            source, face = "fixed", self.fixed[sides]
        elif self.public_seed is not None:
            if (seat, sides) not in self.streams:
                self.streams[seat, sides] = random.Random(f"{self.public_seed}:{sides}:{seat}")
            rng = self.streams[seat, sides]
            source, face = "public_seed", rng.randint(-1, 1) if sides == "F" else rng.randint(1, sides)
        else:
            source, face = "midpoint", 0 if sides == "F" else sides // 2
        self.draws.append(dict(seat=seat, sides=sides, source=source, face=face))
        return face

    def check(self, dice, *args, actor="", secret=False, **kwargs):
        from fireside_play.dice import roll_check

        class BoundDice:
            def roll(_, sides):
                return dice.roll(sides, actor, secret=secret)

        return roll_check(BoundDice(), *args, actor=actor, secret=secret, **kwargs)


@dataclass
class Checkpoint:
    home: Path
    game_id: Any = None
    humans: dict = field(default_factory=dict)
    prefix: Window | None = None
    draws: list[Json] = field(default_factory=list)
    seconds: float = 0


@dataclass
class Window:
    """What the runner did between opening the table and stopping."""

    #: Continuations granted after the stage stopped on its step budget with AI work still ahead.
    kicks: int = 0
    said: list[str] = field(default_factory=list)
    rolled: int = 0
    verdict: bool | None = None
    #: human_floor | ended | error | kicks_exhausted | timeout | unexposed | player_error | player_timeout
    stop: str = ""
    error: str | None = None
    seconds: float = 0.0
    package_sha256: str | None = None
    module_language: str | None = None
    wrapper_language: str | None = None
    opening_request: str | None = None
    skipped_steps: list[Json] = field(default_factory=list)
    stage_2_exposed: bool | None = None

    dice: Json = field(default_factory=dict)
    fork: str = "fresh"
    decisions: list[Json] = field(default_factory=list)
    seat_views: list[Json] = field(default_factory=list, repr=False)
    dynamic: Json | None = None


async def play(
    fixture: Fixture,
    settings: Json,
    *,
    checkpoint: Checkpoint | None = None,
    trial: int = 1,
    max_kicks: int = 3,
    timeout_s: float = 1800.0,
    player: DynamicPlayer | None = None,
) -> tuple[Json, Window]:
    """Checkpoints are created and destroyed within this invocation. Codex always replays the short prefix."""
    from fireside_bootstrap.config import load_settings
    from fireside_dice import Dice
    from fireside_models.llm import Purpose
    from fireside_server.container import ServerContainer

    if player and (checkpoint or fixture.steps or len(fixture.humans) != 1):
        raise ValueError("Dynamic play requires one human and no script or checkpoint")
    loop = asyncio.get_running_loop()
    window = Window(opening_request=requested_language(fixture.gm_persona))
    dice = ScopedDice(
        fixture.dice, fixture.fixed_faces, fixture.gm_secret_seed, public_seed=fixture.public_seed + trial - 1
    )
    os.environ["FIRESIDE_PRIVATE_SAMPLES"] = str(SAMPLES)
    if settings.get("agents", {}).get("loop") == "codex":
        checkpoint = None
        if fixture.fork:
            window.fork = "prefix_replay"

    async def start(home):
        config = load_settings([], home=home, overrides=copy.deepcopy(settings))
        if config.storage.db_path:
            raise ValueError("Eval requires an isolated game home")
        container = ServerContainer(config, overrides={Dice: dice})
        if settings.get("model") == SOL:
            spec = container.gateway.require_tool_model(SOL)
            judge = container.gateway.decision_route(Purpose.channel_judge)
            if (
                judge is None
                or judge.model != (LUNA if container.secrets.has("openai") else STUB)
                or config.llm.model != SOL
                or any(config.agents.loop_for(role) != "codex" for role in ("gm", "player", "npc"))
                or any(
                    container.gateway.reasoning_effort(p, spec) != "medium"
                    for p in ("gm_turn", "gm_voice", "gm_prep", "seat_turn")
                )
            ):
                raise ValueError("Unsafe Codex route")
        await container.start()
        return container

    def time_limit():
        # An already expired asyncio timeout cancels the first service resolution mid-initialization.
        if loop.time() >= deadline:
            raise TimeoutError("Fixture deadline expired before table work could start")
        return asyncio.timeout_at(deadline)

    async def open_table(c):
        async with time_limit():
            return await _open(c, fixture, window, player)

    async def drive(c, game_id, humans, f, offset=0):
        try:
            async with time_limit():
                await _drive(c, game_id, humans, f, window, max_kicks, offset, player)
                if window.stop not in ("player_error", "player_timeout"):
                    await _quiesce(c, game_id)
                    return
        except TimeoutError:
            window.stop = "timeout"
        c.rooms.pause(game_id)
        try:
            async with asyncio.timeout(c.config.server.tasks.shutdown_grace_s):
                await _quiesce(c, game_id)
        except TimeoutError:
            window.error = window.error or "Table did not finish cancelling before export"

    with (
        tempfile.TemporaryDirectory(prefix="fireside-eval-") as tmp,
        patch("fireside_play.service.table.roll_check", dice.check),
        player.observe_compactions() if player else nullcontext(),
    ):
        home = Path(tmp)
        started = loop.time()
        deadline = started + timeout_s
        if checkpoint:
            window.fork = "home_copy"
            if checkpoint.game_id is None:
                checkpoint.home.mkdir()
                c = await start(checkpoint.home)
                try:
                    checkpoint.game_id, checkpoint.humans = await open_table(c)
                    await drive(
                        c,
                        checkpoint.game_id,
                        checkpoint.humans,
                        replace(fixture, steps=fixture.steps[: fixture.prefix]),
                    )
                    if window.stop != "human_floor":
                        raise ValueError(f"Checkpoint {fixture.fork} stopped at {window.stop}")
                    window.decisions.pop()
                finally:
                    await c.shutdown()
                checkpoint.prefix = copy.deepcopy(window)
                checkpoint.draws = dice.draws.copy()
                checkpoint.seconds = loop.time() - started
            else:
                for draw in checkpoint.draws:
                    if (
                        dice.roll(draw["sides"], draw["seat"], secret=draw["source"] == "gm_secret_seed")
                        != draw["face"]
                    ):
                        raise ValueError("Fork changes a die before its checkpoint")
            window = copy.deepcopy(checkpoint.prefix)
            window.stop = ""
            fixture = replace(fixture, steps=fixture.steps[fixture.prefix :])
            shutil.copytree(checkpoint.home, home, dirs_exist_ok=True)
            started = loop.time()
        c = await start(home)
        try:
            game_id, humans = (checkpoint.game_id, checkpoint.humans) if checkpoint else await open_table(c)
            await drive(c, game_id, humans, fixture, fixture.prefix if checkpoint else 0)
            replay = await _export(c, game_id)
            window.seat_views = [await _export(c, game_id, seat) for seat in humans]
        finally:
            await c.shutdown()
    window.seconds = round(loop.time() - started + (checkpoint.seconds if checkpoint else 0), 2)
    if player:
        window.dynamic = player.summary(window.decisions)
    window.dice = {
        "public_seed": dice.public_seed,
        "gm_secret_seed": fixture.gm_secret_seed,
        "buckets": fixture.dice,
        "fixed_faces": fixture.fixed_faces,
        "draws": dice.draws,
    }
    return replay, window


def _scenario(fixture: Fixture) -> bytes:
    """A neutral probe's private world facts and human seats, with no scoring key or player script."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("module.md", "---\ntitle: Harbor District\n---\n")
        archive.writestr("Opening.md", "---\ntype: text\n---\n" + fixture.situation)
        if fixture.recall:
            archive.writestr("Recall.md", "---\ntype: text\n---\n" + fixture.recall)
        for name in fixture.humans:
            archive.writestr(f"{name}.md", "---\ntype: character\nmeta: {seat: player}\n---\nA local traveler.")
    return data.getvalue()


def _markdown_archive(folder: Path, limit: int) -> bytes:
    """Build a reproducible, timestamp-independent ZIP directly from the authoring starter."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for source in sorted(folder.rglob("*.md")):
            if source.is_symlink() or not source.is_file():
                raise PackageError(f"Expected a regular Markdown file: {source}")
            if buffer.tell() + source.stat().st_size > limit:
                raise PackageError(f"Module archive exceeds the size limit: {folder}")
            archive.writestr(zipfile.ZipInfo(source.relative_to(folder).as_posix()), source.read_bytes())
    return buffer.getvalue()


def _read_package(path: Path, expected: str | None) -> tuple[bytes, str]:
    from fireside_authoring.service.packages import MAX_PACKAGE_BYTES

    try:
        if path.is_dir():
            data = _markdown_archive(path, MAX_PACKAGE_BYTES)
        else:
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


def _validate_card(check: CheckOracle, cards: dict[str, Json]) -> None:
    """Reject a stale fixture before creating the game or starting any model work."""
    if not check.card_modifier:
        return
    value = cards.get(check.seat)
    for part in check.card_modifier.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    if type(value) is not int:
        raise ValueError(f"No numeric {check.card_modifier} for {check.seat}")
    modifier = sum(t.sign * t.count for t in parse_formula(check.formula or "") if not t.sides)
    if modifier != value:
        raise ValueError(f"{check.seat} {check.card_modifier} is {value:+}, fixture uses {modifier:+}")


async def _open(c: Any, fixture: Fixture, window: Window, player=None) -> tuple[Any, dict[Any, str]]:
    """Install the fixture's adventure, open its table with the human seats, and start the opening."""
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.packages import ModulePackageService
    from fireside_models.play import Occupant, SeatPlan
    from fireside_play.service.games import GameService
    from fireside_samples.service.installs import SampleService
    from fireside_store.orm.session import close_current_session
    from fireside_store.orm.transaction import transaction_scope

    try:
        if fixture.package is not None or fixture.situation:
            if fixture.package is not None:
                data, window.package_sha256 = _read_package(fixture.package, fixture.package_sha256)
            else:
                data = _scenario(fixture)
            packages = await c.load(ModulePackageService)
            parsed = await packages.prepare_import(data)
            async with transaction_scope():
                version = await packages.install(parsed)
        else:
            installed = await (await c.load(SampleService)).install(fixture.sample)
            version = await (await c.load(ModuleService)).version(installed.module_version_id)
        if player:
            player.capture(version.content)
        entities = {entity.name: entity.id for entity in version.content.entities}
        if fixture.oracle.check:
            _validate_card(fixture.oracle.check, {e.name: e.attributes for e in version.content.characters})
        window.wrapper_language = infer_language(version.content.introduction or version.content.seed)
        window.module_language = infer_language(
            "\n".join([version.content.seed, *(e.body_markdown for e in version.content.play_entities)])
        )
    finally:
        await close_current_session()
    if missing := [name for name in fixture.humans if name not in entities]:
        raise ValueError(f"Fixture {fixture.id}: {fixture.sample or fixture.package} has no character {missing}")
    plans = tuple(
        SeatPlan(entity_id=entities[name], occupant=Occupant(kind="human", display_name=name))
        for name in fixture.humans
    )
    async with transaction_scope():
        game = await (await c.load(GameService)).open(version.id, plans=plans, gm_persona=fixture.gm_persona)
    try:
        seats = await c.repos.seats.for_game(game.id)
        humans = {seat.id: seat.name for seat in seats if seat.occupant.kind == "human"}
    finally:
        await close_current_session()
    c.rooms.kick(game.id)
    return game.id, humans


async def _drive(
    c: Any,
    game_id: Any,
    humans: dict[Any, str],
    fixture: Fixture,
    window: Window,
    max_kicks: int,
    offset: int = 0,
    player: DynamicPlayer | None = None,
):
    """Play the human seats until one holds the floor with nothing left to say, the game ends or the stage fails."""
    from fireside_play.service.games import GameService
    from fireside_play.service.table import TableService
    from fireside_store.orm.session import close_current_session
    from fireside_store.orm.transaction import transaction_scope

    games = await c.load(GameService)
    table = await c.load(TableService)
    steps = deque(enumerate(fixture.steps, offset + 1))
    if len(window.said) + sum(not step.get("pass_turn") for step in fixture.steps) >= 2:
        window.stage_2_exposed = len(window.said) >= 2
    passes = kicks = 0
    room = c.rooms.room(game_id)
    if player:
        # A real viewer keeps the room alive while thinking. The eval has no realtime subscriber.
        # Keep the same room through the export. Container shutdown closes it.
        room.keep()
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
                result = await table.roll(game_id, seat_id)
            window.rolled += 1
            window.verdict = result.detail.roll.success
            kicks = 0
        elif head is not None and head.kind == "speak" and seat_id in humans:
            kicks = 0
            if player and len(window.said) < player.turns:
                try:
                    move = await player.step(c, games, game_id, seat_id)
                except Exception as error:
                    # A fixture deadline cancels this task. Only a player's own timeout arrives here.
                    window.stop = "player_timeout" if isinstance(error, TimeoutError) else "player_error"
                    window.error = f"{type(error).__name__}: {Redactor.redact(str(error))}"
                    return
                steps.append((len(window.said) + 1, move))
            while steps and steps[0][1].get("when") not in (
                None,
                "rolled" if window.rolled else "no_roll",
                "success" if window.verdict is True else "failure" if window.verdict is False else None,
            ):
                number, skipped = steps.popleft()
                window.skipped_steps.append({"step": number, "seat": skipped["seat"], "when": skipped["when"]})
            if not steps:
                window.stop = "human_floor"
                window.decisions.append({"seat": humans[seat_id], "at": c.clock.now().isoformat(), "pending": True})
                return
            if steps[0][1]["seat"] != humans[seat_id]:
                passes += 1
                if passes > len(humans) * 2:
                    window.stop = "unexposed"
                    return
                step = {"pass_turn": True}
            else:
                passes = 0
                _, step = steps.popleft()
            async with transaction_scope():
                if step.get("pass_turn"):
                    await table.pass_turn(game_id, seat_id)
                else:
                    posted = await table.post(
                        game_id, seat_id, speech=step.get("speech", ""), action=step.get("action", "")
                    )
                    window.decisions.append(
                        {"seat": humans[seat_id], "seq": posted[0].seq, "at": posted[0].created_at.isoformat()}
                    )
                    window.said.append(f"{humans[seat_id]}: {posted[0].text}")
                    if len(window.said) == 2:
                        window.stage_2_exposed = True
        elif kicks < max_kicks:
            # The stage stopped on its step budget with AI work ahead; continue as /continue would.
            kicks += 1
            window.kicks += 1
        else:
            window.stop = "kicks_exhausted"
            return
        room.kick()


async def _quiesce(c: Any, game_id: Any) -> None:
    """Wait until the room's lanes and background jobs (Director, compaction) have finished, so the export is whole."""
    room = c.rooms.get(game_id)
    if room is None:
        return
    while not room.idle:
        await asyncio.gather(room.main.wait_idle(), room.director.wait_idle())
        await asyncio.sleep(0.05)


async def _export(c: Any, game_id: Any, seat=None) -> Json:
    from fireside_play.service.replays import ReplayService
    from fireside_store.orm.session import close_current_session

    try:
        return await (await c.load(ReplayService)).export(game_id, view="seat" if seat else "owner", seat_id=seat)
    finally:
        await close_current_session()


def window_json(window: Window) -> Json:
    return {k: v for k, v in vars(window).items() if k != "seat_views" and (k != "dynamic" or v is not None)}


__all__ = [
    "CONFIG",
    "SAMPLES",
    "Fixture",
    "ScopedDice",
    "Checkpoint",
    "PackageError",
    "Suite",
    "Window",
    "load_suite",
    "play",
    "window_json",
]
