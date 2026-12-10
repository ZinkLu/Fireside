"""The AI runtime of each table in play: one room per game, its main stage and its backstage Director in their lanes.

The main stage advances deterministically, one bounded round per explicit trigger. A kick follows the head of the
floor queue until a human holds it or a step guard stops the round. Every table has the hard cap on AI turns, the
lines the GM voices for unseated figures included; a table where nobody human plays a character also stops after one
GM beat, and a voiced line is not a beat.

The backstage Director runs in a lane of its own, which committed game events wake: it looks for guidance that is
due and refreshes the brief, and looks again for whatever arrived while it worked. It is the only place a Director
runs. An AI GM's opening beat waits for the Director's opening run in that lane, while a human GM's table prepares its
opening brief in the background. A changed controller or model reaches the room as a seat change: a turn in flight
for that seat stops and its step plays again on the new state. Pausing the table cancels every lane at once.

Each AI seat that plays gets a long-lived seat agent, reused by every later turn of the seat and, for the GM, by the
lines it voices. The agent compacts its own conversation in the background, on the server's task runner; the room
only closes it, when the seat changes and when the room closes.

A room lives while anyone watches its table. A viewer subscribing to the table over the realtime socket opens it, as
does any action on the table; once nobody watches, the room closes after an idle grace with nothing in flight, so a
reload, a second tab or a brief reconnect finds it again and the server holds rooms only for the tables in use.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from typing import TYPE_CHECKING, Protocol

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import EventBus, Unsubscribe

from fireside.models.events import GameEventAppended, GameUpdated, SeatChanged
from fireside.models.ids import GameId, SeatId
from fireside.models.play import Seat, StepKind
from fireside.play.service.channel import ChannelService
from fireside.play.service.director import DirectorService
from fireside.play.service.games import GameService, gm_seat
from fireside.play.service.seat_agent import SeatAgent
from fireside.play.service.table import TableService
from fireside.play.service.turns import TurnService
from fireside.server.broadcaster import Broadcaster, Topic
from fireside.server.lane import Lane
from fireside.server.table_status import PUBLIC_TURN_ERROR, TableStatus, WorkingPhase
from fireside.store.orm.session import close_current_session
from fireside.store.orm.transaction import transaction_scope

if TYPE_CHECKING:
    from fireside.bootstrap.container import Container
    from fireside.server.tasks import TaskRunner

logger = logging.getLogger(__name__)


class StepGuard(Protocol):
    """One limit on the AI steps of a kick. A step runs only while every attached guard allows it."""

    def allows(self, kind: StepKind) -> bool: ...

    def record(self, kind: StepKind) -> None: ...

    def reset(self) -> None: ...


#: The steps in which a model authors the story: GM beats, AI seat turns and the lines the GM voices for unseated
#: figures. Rolls the room resolves for AI seats and channel judgments only move the floor queue forward and cannot
#: repeat without such a turn, so no guard holds them back.
_TURNS: frozenset[StepKind] = frozenset({"gm", "seat", "voice"})


class MaxAiSteps:
    """The hard runaway cap: at most `limit` AI turns in one kick, GM beats, seat turns and voiced lines alike."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.steps = 0

    def allows(self, kind: StepKind) -> bool:
        return kind not in _TURNS or self.steps < self.limit

    def record(self, kind: StepKind) -> None:
        self.steps += kind in _TURNS

    def reset(self) -> None:
        self.steps = 0


class MaxGmBeats:
    """At most `limit` GM beats in one kick, so a table nobody plays at advances one beat per trigger.

    A roll the room resolves for an AI seat earns the beat that adjudicates it: an AI seat's check never stalls
    until someone asks the table to continue. A line the GM voices for an unseated figure is part of the beat that
    named it, not a beat of its own.
    """

    def __init__(self, limit: int = 1) -> None:
        self.limit = limit
        self.beats = 0

    def allows(self, kind: StepKind) -> bool:
        return kind != "gm" or self.beats < self.limit

    def record(self, kind: StepKind) -> None:
        if kind == "roll":
            self.beats = 0
        elif kind == "gm":
            self.beats += 1

    def reset(self) -> None:
        self.beats = 0


class StepGuards:
    """The guards attached to one kick, evaluated together."""

    def __init__(self, guards: Sequence[StepGuard]) -> None:
        self.guards = tuple(guards)

    def allows(self, kind: StepKind) -> bool:
        return all(guard.allows(kind) for guard in self.guards)

    def record(self, kind: StepKind) -> None:
        for guard in self.guards:
            guard.record(kind)

    def reset(self) -> None:
        for guard in self.guards:
            guard.reset()


def step_guards(max_ai_steps: int, seats: Sequence[Seat]) -> StepGuards:
    """The guards of one kick, chosen from who sits at the table when it starts.

    The AI step cap is always on. A table with a human-controlled character needs nothing more: the round runs
    on through GM beats and AI seats until a human holds the floor. An all-AI table has nobody to stop for, so
    it also gets one GM beat per kick and waits to be asked to continue.
    """
    guards: list[StepGuard] = [MaxAiSteps(max_ai_steps)]
    if all(seat.is_ai for seat in seats if seat.role != "gm"):
        guards.append(MaxGmBeats(1))
    return StepGuards(guards)


class GameRoom:
    """One table's AI runtime: the main stage and the backstage Director, each in its own lane, and the long-lived
    agents of its AI seats.

    The room holds all of a table's runtime state: who is working, the last failure, whether the Director is preparing
    and the seat agents. It listens to the committed events of its game from the moment it opens until it closes.
    """

    def __init__(
        self,
        c: Container,
        game_id: GameId,
        *,
        runner: TaskRunner,
        broadcaster: Broadcaster,
        bus: EventBus,
        draft_interval_s: float,
    ) -> None:
        self._c = c
        self.game_id = game_id
        self._runner = runner
        self._bus = bus
        self.status = TableStatus(game_id, broadcaster=broadcaster, draft_interval_s=draft_interval_s)
        self.main = Lane(runner, "game", self._run_main, ref_id=game_id)
        self.director = Lane(runner, "director", self._direct, ref_id=game_id)
        #: The long-lived agents of the AI seats that have played, created by their first turn.
        self._agents: dict[SeatId, SeatAgent] = {}
        #: The seat whose step the main stage is playing.
        self.working_seat: SeatId | None = None
        #: The last failure of the main stage, in full for the GM side, and the seat whose step failed.
        self.error: str | None = None
        self.failed_seat: SeatId | None = None
        #: Whether a Director run is preparing the brief.
        self.directing = False
        #: Whether the main stage has announced that it stopped; a kick or a new round clears it.
        self._settled = True
        #: Set while an AI GM's opening beat waits for the Director's opening run, which only the main stage starts.
        self._opening = False
        self._gm_id: SeatId | None = None
        self._unsubscribe: list[Unsubscribe] = []
        #: The pending check that closes the room once nobody watches its table; see `GameRoomRegistry`.
        self._release: asyncio.TimerHandle | None = None

    @property
    def busy(self) -> bool:
        """Whether the main stage is working or about to: from a kick until it announces that it stopped."""
        return self.main.active and not self._settled

    @property
    def working_phase(self) -> WorkingPhase | None:
        """What the table is doing: the main stage's phase, or backstage preparation while it is idle."""
        if self.busy:
            return self.status.phase or "thinking"
        return "preparing" if self.directing else None

    @property
    def idle(self) -> bool:
        """Whether nothing of the room is queued or in progress: no lane run and no seat's background compaction."""
        if self.main.active or self.director.active:
            return False
        return not any(agent.busy for agent in self._agents.values())

    def open(self) -> None:
        """Start listening: committed events wake the Director and seat changes reach the main stage.

        Guidance that became due before the room existed, such as a human GM's opening brief, is looked for at once.
        """
        if self._unsubscribe:
            return
        self._unsubscribe = [
            self._bus.subscribe(GameEventAppended, self._on_game_event),
            self._bus.subscribe(GameUpdated, self._on_game_event),
            self._bus.subscribe(SeatChanged, self._on_seat_changed),
        ]
        self.director.trigger()

    def kick(self) -> None:
        """Advance the main stage with a fresh budget: now, or right after the step in flight."""
        self.error = self.failed_seat = None
        self._settled = False
        self.main.trigger()

    def pause(self) -> None:
        """Stop in-flight AI work now: the main stage, the Director and the seats' compaction. A new trigger starts
        them again."""
        self.error = self.failed_seat = None
        self.main.cancel()
        self.director.cancel()
        for agent in self._agents.values():
            agent.cancel()

    def release_after(self, delay_s: float, release: Callable[[GameRoom], None]) -> None:
        """Call `release` with the room `delay_s` from now, in place of the release already pending."""
        self.keep()
        self._release = asyncio.get_running_loop().call_later(delay_s, release, self)

    def keep(self) -> None:
        """Withdraw the pending release, if any."""
        if self._release is not None:
            self._release.cancel()
            self._release = None

    def stop_listening(self) -> None:
        """Stop hearing the event bus and withdraw the pending release: no committed event reaches the room again."""
        self.keep()
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []

    async def aclose(self) -> None:
        """Leave the table: stop listening, then stop every lane and seat agent and wait until each has ended."""
        self.stop_listening()
        agents = list(self._agents.values())
        self._agents.clear()
        await asyncio.gather(
            *(lane.aclose() for lane in (self.main, self.director)), *(agent.aclose() for agent in agents)
        )

    def _on_game_event(self, event: GameEventAppended | GameUpdated) -> None:
        if event.game_id == self.game_id:
            self.director.trigger()

    def _on_seat_changed(self, event: SeatChanged) -> None:
        """A user switched a seat's controller or model: no failure stays on the table for it.

        The seat's agent is closed, so its next turn starts a new one on the new controller and model. A turn of that
        seat in flight stops and its step plays again on the new state; with another seat working, the main stage
        starts a fresh round, with the new cast, once the current step ends.
        """
        if event.game_id != self.game_id:
            return
        self.error = self.failed_seat = None
        if (agent := self._agents.pop(event.seat_id, None)) is not None:
            agent.close()
        if not self.main.active:
            return
        if self.working_seat == event.seat_id:
            self.main.cancel(rerun=True)
        else:
            self.main.trigger()

    async def _read_seats(self) -> Sequence[Seat]:
        """The seats as a frame reports them, from a fresh session: the room may be announcing right after a failed
        write left the ambient session invalid."""
        await close_current_session()
        return await self._c.repos.seats.for_game(self.game_id)

    async def _working(self, gm_id: SeatId, seat_id: SeatId, phase: WorkingPhase) -> None:
        self.status.working(await self._read_seats(), gm_id, seat_id, phase)

    async def _run_main(self) -> None:
        self._settled = False
        try:
            while await self._run_round():
                pass
        except DomainError as exc:
            await self._fail(exc)
        except Exception:
            self.error, self.failed_seat = PUBLIC_TURN_ERROR, self.working_seat
            logger.exception("Table beat crashed for %s", self.game_id)
        finally:
            last, self.working_seat = self.working_seat, None
            self._settled = True
            if self._gm_id is not None:
                seats = await self._read_seats()
                # The failure and the Director's state as they are now, after the read.
                self.status.idle(seats, self._gm_id, last, self.error, self.failed_seat, preparing=self.directing)
            await close_current_session()

    async def _run_round(self) -> bool:
        """Play one round with a fresh budget; True when a trigger arrived meanwhile and the next round should begin."""
        self.main.clear_dirty()
        await close_current_session()
        games = await self._c.load(GameService)
        seats = await self._c.repos.seats.for_game(self.game_id)
        if not seats:
            return False
        gm_id = self._gm_id = gm_seat(seats).id
        guards = step_guards(self._c.config.play.max_ai_steps, seats)
        while not self.main.dirty:
            await close_current_session()
            step = await games.next_step(self.game_id)
            if not step.seat_id or not guards.allows(step.kind):
                return False
            self.working_seat = step.seat_id
            if step.kind == "gm":
                await self.await_opening(gm_id)
            await self._working(gm_id, step.seat_id, "thinking")
            await self._dispatch(gm_id, step.kind, step.seat_id)
            guards.record(step.kind)
        return True

    async def _dispatch(self, gm_id: SeatId, kind: StepKind, seat_id: SeatId) -> None:
        draft = partial(self.status.draft, gm_id)
        if kind == "roll":
            tables = await self._c.load(TableService)
            async with transaction_scope():
                await tables.roll(self.game_id, seat_id)
        elif kind == "judge":
            await (await self._c.load(ChannelService)).judge(self.game_id)
        elif kind == "voice":
            await (await self._seat_agent(gm_id)).voice(on_draft=draft)
        else:
            await (await self._seat_agent(seat_id)).take_turn(on_draft=draft)

    async def _seat_agent(self, seat_id: SeatId) -> SeatAgent:
        """The seat's long-lived agent, created by its first turn."""
        agent = self._agents.get(seat_id)
        if agent is None:
            turns = await self._c.load(TurnService)
            agent = self._agents[seat_id] = SeatAgent(turns, self.game_id, seat_id, spawn=self._spawn)
        return agent

    def _spawn(self, job: Callable[[], Awaitable[None]]) -> asyncio.Task[None]:
        """Run a seat's background job on the server's task runner, which bounds and tracks it."""

        async def run() -> None:
            try:
                await job()
            finally:
                await close_current_session()

        task = self._runner.submit("compaction", run, ref_id=self.game_id).task
        if task is None:  # pragma: no cover - the runner starts every task it accepts
            raise RuntimeError("The task runner did not start the job.")
        return task

    async def await_opening(self, gm_id: SeatId) -> None:
        """Hold the AI GM's opening beat until the Director has prepared the brief it opens from.

        The opening run is the Director lane's like every other: this starts it, or joins the run already in progress,
        and waits until the lane is idle. A failed opening run does not hold the beat back; the Director retries it in
        the background once the beat has narrated.
        """
        await close_current_session()
        trigger = await (await self._c.load(DirectorService)).due(self.game_id)
        if trigger is None or trigger.reason != "open":
            return
        await self._working(gm_id, gm_id, "preparing")
        self._opening = True
        try:
            self.director.trigger()
            await self.director.wait_idle()
        finally:
            self._opening = False
            await close_current_session()

    async def _fail(self, exc: DomainError) -> None:
        if exc.code in (ErrorCode.E_INTERRUPTED, ErrorCode.E_CANCELLED):
            logger.info("Table beat superseded for %s: %s", self.game_id, exc.message)
            if exc.code == ErrorCode.E_INTERRUPTED:
                await close_current_session()
                game = await self._c.repos.games.get(self.game_id)
                if game is not None and game.status == "active" and game.pace == "active":
                    # Play the step again on the updated seat or model instead of showing an error.
                    self.main.trigger()
            return
        if exc.code == ErrorCode.E_NOT_FOUND:
            await close_current_session()
            if await self._c.repos.games.get(self.game_id) is None:
                logger.info("Table beat stopped because game %s was deleted", self.game_id)
                return
        self.error = exc.message
        if self.working_seat:
            self.failed_seat = self.working_seat
        logger.warning("Table beat failed for %s: %s", self.game_id, exc)

    async def _direct(self) -> None:
        """Refresh the brief if guidance is due; the lane runs this again for whatever arrives meanwhile.

        A failure never stops the table and ends the chain: the next committed event looks again.
        """
        try:
            await close_current_session()
            game = await self._c.repos.games.get(self.game_id)
            if game is None or game.status != "active" or game.pace == "paused":
                # A paused table stays quiet until it resumes.
                return
            director = await self._c.load(DirectorService)
            trigger = await director.due(self.game_id)
            if trigger is None:
                return
            gm = gm_seat(await self._c.repos.seats.for_game(self.game_id))
            if trigger.reason == "open":
                if gm.is_ai and not self._opening and not await self._narrated():
                    # An AI GM opens from this run's brief, so its first beat starts the run and waits for it.
                    return
                self._opening = False
            self._gm_id = gm.id
            self.directing = True
            # On an idle table only the GM side learns that the Director prepares; the main stage tells its own.
            if not self.busy:
                self.status.backstage(gm.id, preparing=True, error=self.error)
            try:
                await director.run(self.game_id, trigger)
            finally:
                self.directing = False
                if not self.busy:
                    self.status.backstage(gm.id, preparing=False, error=self.error)
        except Exception:
            self.director.clear_dirty()
            logger.warning("The Director could not refresh the brief for %s", self.game_id, exc_info=True)
        finally:
            await close_current_session()

    async def _narrated(self) -> bool:
        return bool(await self._c.repos.game_events.visible(self.game_id, None, kinds=("narration",), limit=1))


class GameRoomRegistry:
    """The rooms of the tables in play, one per game, each alive while anyone watches its table.

    A viewer subscribing to a table over the realtime socket opens its room, and so does any action on the table. The
    room stays while anyone watches, from as many tabs and players as there are. Once nobody does, it closes when
    `idle_grace_s` has passed with nothing in flight: a reload, a second tab or a brief reconnect within the grace finds
    the same room, a room still working is looked at again a grace later, and an action nobody watches restarts the
    grace. Closing stops the room's bus subscriptions at once, then ends its lanes and seat agents on the task runner.
    A room that opens again looks for due guidance at once, so closing loses no Director trigger. Deleting the game
    closes its room at once, and shutdown closes every room.
    """

    def __init__(
        self,
        c: Container,
        *,
        runner: TaskRunner,
        broadcaster: Broadcaster,
        bus: EventBus,
        draft_interval_s: float,
        idle_grace_s: float,
    ) -> None:
        self._c = c
        self._runner = runner
        self._broadcaster = broadcaster
        self._bus = bus
        self._draft_interval_s = draft_interval_s
        self._idle_grace_s = idle_grace_s
        self._rooms: dict[GameId, GameRoom] = {}
        self._closed = False
        self._stop_presence = broadcaster.on_presence(self._on_presence)

    def room(self, game_id: GameId) -> GameRoom:
        """The game's room, opened on first use. While nobody watches the table, each use restarts its grace."""
        room = self._rooms.get(game_id)
        if room is None:
            room = GameRoom(
                self._c,
                game_id,
                runner=self._runner,
                broadcaster=self._broadcaster,
                bus=self._bus,
                draft_interval_s=self._draft_interval_s,
            )
            self._rooms[game_id] = room
            room.open()
        if self._watched(game_id):
            room.keep()
        elif not self._closed:
            room.release_after(self._idle_grace_s, self._release)
        return room

    def _watched(self, game_id: GameId) -> bool:
        return self._broadcaster.subscribers(("game", game_id)) > 0

    def _on_presence(self, topic: Topic, watching: int) -> None:
        """A table's first viewer opens its room and its last one leaves the room to close after the grace."""
        kind, topic_id = topic
        if kind != "game" or self._closed:
            return
        game_id = GameId(topic_id)
        if watching:
            self.room(game_id)
        elif (room := self._rooms.get(game_id)) is not None:
            room.release_after(self._idle_grace_s, self._release)

    def _release(self, room: GameRoom) -> None:
        """Close a room nobody watches once nothing of it is in flight; one still working waits another grace."""
        if self._closed or self._rooms.get(room.game_id) is not room or self._watched(room.game_id):
            return
        if not room.idle:
            room.release_after(self._idle_grace_s, self._release)
            return
        del self._rooms[room.game_id]
        room.stop_listening()
        logger.info("Closing the room of game %s: nobody watches it", room.game_id)
        try:
            self._runner.submit("room_close", room.aclose, ref_type="game", ref_id=room.game_id)
        except DomainError:
            # The task runner closed first; the room has stopped listening and has nothing in flight.
            logger.info("The room of game %s closed without its runner", room.game_id)

    def get(self, game_id: GameId) -> GameRoom | None:
        """The game's room if it is open; reading never opens one."""
        return self._rooms.get(game_id)

    def kick(self, game_id: GameId) -> None:
        """Advance the game's main stage with a fresh budget."""
        self.room(game_id).kick()

    def pause(self, game_id: GameId) -> None:
        """Pausing or deleting stops the game's in-flight AI work immediately."""
        if (room := self._rooms.get(game_id)) is not None:
            room.pause()

    async def discard(self, game_id: GameId) -> None:
        """Close the room of a game that went away."""
        if (room := self._rooms.pop(game_id, None)) is not None:
            await room.aclose()

    async def aclose(self, grace_s: float) -> None:
        """Close every room, waiting at most `grace_s` for their lanes to end; viewers open no room afterwards."""
        self._closed = True
        self._stop_presence()
        rooms = list(self._rooms.values())
        self._rooms.clear()
        for room in rooms:
            room.stop_listening()
        if rooms:
            closing = [asyncio.ensure_future(room.aclose()) for room in rooms]
            _, pending = await asyncio.wait(closing, timeout=grace_s)
            if pending:
                logger.warning("%d game rooms did not close within %.0fs", len(pending), grace_s)

    def busy(self, game_id: GameId) -> bool:
        room = self._rooms.get(game_id)
        return room is not None and room.busy

    def working_seat(self, game_id: GameId) -> SeatId | None:
        room = self._rooms.get(game_id)
        return room.working_seat if room is not None else None

    def working_phase(self, game_id: GameId) -> WorkingPhase | None:
        room = self._rooms.get(game_id)
        return room.working_phase if room is not None else None

    def error(self, game_id: GameId) -> str | None:
        room = self._rooms.get(game_id)
        return room.error if room is not None else None

    def failed_seat(self, game_id: GameId) -> SeatId | None:
        """The actor whose turn failed, used to decide whether players may see a sanitized error."""
        room = self._rooms.get(game_id)
        return room.failed_seat if room is not None else None


__all__ = [
    "GameRoom",
    "GameRoomRegistry",
    "MaxAiSteps",
    "MaxGmBeats",
    "StepGuard",
    "StepGuards",
    "step_guards",
]
