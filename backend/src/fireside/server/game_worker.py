"""Advance the main stage deterministically, one bounded round per explicit trigger.

A kick follows the head of the floor queue until a human holds it or a step guard stops the round. Every table has
the hard cap on AI turns, the lines the GM voices for unseated figures included; a table where nobody human plays a
character also stops after one GM beat, and a voiced line is not a beat. The backstage Director and session
compaction run in their own background lanes, and pausing the table cancels all of them at once. A lane holds a task
only until it ends, and a Director run looks again for guidance that arrived while it worked.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING, Literal, Protocol

from fireside_kernel.errors import DomainError, ErrorCode

from fireside.models.ids import GameId, SeatId
from fireside.models.play import EventVisibility, Seat, StepKind, VoiceAction
from fireside.play.drafts import DraftField
from fireside.play.service.channel import ChannelService
from fireside.play.service.director import DirectorService, DirectorTrigger
from fireside.play.service.games import GameService, gm_seat
from fireside.play.service.table import TableService
from fireside.play.service.turns import TurnService
from fireside.server.broadcaster import Broadcaster, Topic, Visibility
from fireside.server.frame_mapping import envelope, game_topic
from fireside.store.orm.session import close_current_session
from fireside.store.orm.transaction import transaction_scope

if TYPE_CHECKING:
    from fireside.bootstrap.container import Container
    from fireside.server.tasks import TaskHandle, TaskRunner

logger = logging.getLogger(__name__)

#: Sanitized failure copy for seated players. Detailed diagnostics stay with the GM and owner.
PUBLIC_TURN_ERROR = "The AI turn failed. Continue to retry."

WorkingPhase = Literal["preparing", "thinking", "narrating"]


class GameDrafts:
    """Broadcast the live draft of the AI turn in flight, at most once per interval and only when it changed.

    The turn reports its current draft with every streamed chunk, also when it did not change, so a draft the
    interval held back still goes out with a later chunk: the settled first beat reaches the table even though the
    draft stops changing once the next beat begins.
    """

    def __init__(self, broadcaster: Broadcaster, *, interval_s: float) -> None:
        self.broadcaster = broadcaster
        self.interval_s = interval_s
        self._last: dict[GameId, float] = {}
        self._sent: dict[GameId, tuple[SeatId, DraftField, str, VoiceAction | None]] = {}

    def update(
        self,
        game_id: GameId,
        seat_id: SeatId,
        field: DraftField,
        text: str,
        vis: EventVisibility,
        voice: VoiceAction | None = None,
    ) -> None:
        """Send a draft; one the GM writes for an unseated figure also names it, with its character document."""
        draft = (seat_id, field, text, voice)
        if self._sent.get(game_id) == draft:
            return
        now = time.monotonic()
        if now - self._last.get(game_id, 0) < self.interval_s:
            return
        self._last[game_id], self._sent[game_id] = now, draft
        topic = game_topic(game_id)
        payload: dict[str, object] = {"seat_id": seat_id, "field": field, "text": text}
        if voice is not None:
            payload |= {"voice": voice.name, "doc": voice.doc}
        self.broadcaster.emit(
            topic,
            "game.draft",
            envelope(topic, payload),
            Visibility("event", event=vis),
            durable=False,
        )

    def end(self, game_id: GameId) -> None:
        self._last.pop(game_id, None)
        self._sent.pop(game_id, None)


def _running(handle: TaskHandle | None) -> bool:
    return handle is not None and handle.task is not None and not handle.task.done()


class StepGuard(Protocol):
    """One limit on the AI steps of a kick. A step runs only while every attached guard allows it."""

    def allows(self, kind: StepKind) -> bool: ...

    def record(self, kind: StepKind) -> None: ...

    def reset(self) -> None: ...


#: The steps in which a model authors the story: GM beats, AI seat turns and the lines the GM voices for unseated
#: figures. Rolls the worker resolves for AI seats and channel judgments only move the floor queue forward and cannot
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

    A roll the worker resolves for an AI seat earns the beat that adjudicates it: an AI seat's check never stalls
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


class GameWorker:
    def __init__(
        self, container: Container, *, runner: TaskRunner, broadcaster: Broadcaster, drafts: GameDrafts
    ) -> None:
        self._c, self._runner, self._broadcaster, self._drafts = container, runner, broadcaster, drafts
        self._active: set[GameId] = set()
        self._requested: set[GameId] = set()
        self._current: dict[GameId, SeatId] = {}
        self._phase: dict[GameId, WorkingPhase] = {}
        #: Who saw the current turn start; a phase change within the turn reaches the same seats.
        self._audience: dict[GameId, frozenset[SeatId]] = {}
        self._errors: dict[GameId, str] = {}
        self._failed: dict[GameId, SeatId] = {}
        self._handles: dict[GameId, TaskHandle] = {}
        self._directors: dict[GameId, TaskHandle] = {}
        self._compactions: dict[tuple[GameId, SeatId], TaskHandle] = {}
        #: Tables whose running Director a maintenance check found busy: it looks for due guidance again before it ends.
        self._recheck: set[GameId] = set()

    def busy(self, game_id: GameId) -> bool:
        return game_id in self._active

    def working_seat(self, game_id: GameId) -> SeatId | None:
        return self._current.get(game_id)

    def working_phase(self, game_id: GameId) -> WorkingPhase | None:
        """What the table is doing: the main stage's phase, or backstage preparation while it is idle."""
        if game_id in self._active:
            return self._phase.get(game_id, "thinking")
        return "preparing" if self.preparing(game_id) else None

    def preparing(self, game_id: GameId) -> bool:
        return _running(self._directors.get(game_id))

    def error(self, game_id: GameId) -> str | None:
        return self._errors.get(game_id)

    def failed_seat(self, game_id: GameId) -> SeatId | None:
        """The actor whose turn failed, used to decide whether players may see a sanitized error."""
        return self._failed.get(game_id)

    def kick(self, game_id: GameId) -> None:
        self._errors.pop(game_id, None)
        self._failed.pop(game_id, None)
        if game_id in self._active:
            self._requested.add(game_id)
            return
        self._active.add(game_id)
        handle = self._track(
            self._handles,
            game_id,
            self._runner.submit("game", partial(self._run, game_id), ref_type="game", ref_id=game_id),
        )
        if handle.task is not None:
            handle.task.add_done_callback(partial(self._unstarted, game_id, handle))

    @staticmethod
    def _track[K](lane: dict[K, TaskHandle], key: K, handle: TaskHandle) -> TaskHandle:
        """Hold a background task in its lane until it ends, however it ends; a newer task in the lane stays."""
        lane[key] = handle

        def release(_: asyncio.Task[None]) -> None:
            if lane.get(key) is handle:
                del lane[key]

        if handle.task is not None:
            handle.task.add_done_callback(release)
        return handle

    def _unstarted(self, game_id: GameId, handle: TaskHandle, _: asyncio.Task[None]) -> None:
        """A kick cancelled while it waited for a runner slot never ran its own cleanup: the table is idle again."""
        if handle.started_at is not None:
            return
        rerun = game_id in self._requested
        self._active.discard(game_id)
        self._requested.discard(game_id)
        if rerun:
            # A trigger that arrived after the cancellation still starts its round, unless the server is closing.
            with contextlib.suppress(DomainError):
                self.kick(game_id)

    def prepare(self, game_id: GameId) -> None:
        """Let the backstage Director pick up new guidance without advancing the main stage.

        A Director that is already running looks for it before it ends.
        """
        if self.preparing(game_id):
            self._recheck.add(game_id)
            return
        self._runner.submit("director", partial(self._maintain, game_id), ref_type="game", ref_id=game_id)

    def cancel(self, game_id: GameId) -> None:
        """Pausing or deleting stops in-flight AI work immediately: the main stage, the Director and compaction."""
        self._requested.discard(game_id)
        self._recheck.discard(game_id)
        self._errors.pop(game_id, None)
        self._failed.pop(game_id, None)
        compactions = [handle for (game, _), handle in self._compactions.items() if game == game_id]
        for handle in (self._handles.get(game_id), self._directors.get(game_id), *compactions):
            if handle is not None and handle.task is not None and not handle.task.done():
                handle.task.cancel()

    def on_seat_changed(self, game_id: GameId, seat_id: SeatId) -> None:
        """React cleanly to a user-initiated occupant or model switch without surfacing an error banner.

        If this seat's turn is currently in flight, stop that stale turn and queue a fresh pass on the new state.
        If another seat is running, let it finish and re-evaluate afterwards.
        """
        self._errors.pop(game_id, None)
        self._failed.pop(game_id, None)
        if game_id not in self._active:
            return
        self._requested.add(game_id)
        if self._current.get(game_id) == seat_id:
            handle = self._handles.get(game_id)
            if handle is not None and handle.task is not None and not handle.task.done():
                handle.task.cancel()

    @staticmethod
    def _public_audience(seats: Sequence[Seat], actor: Seat | None) -> set[SeatId]:
        """Seats that may learn this actor is working, mirroring the game view's known-seat rule.

        The GM is known to every seat; an on-scene character is known to the seats present in the
        scene; an away or off-scene character stays hidden from everyone but the GM and itself.
        """
        if actor is None:
            return set()
        if actor.role == "gm":
            return {s.id for s in seats}
        if actor.on_scene:
            return {s.id for s in seats if s.role == "gm" or s.on_scene}
        return set()

    def _frame(self, topic: Topic, payload: dict[str, object], audience: set[SeatId] | frozenset[SeatId]) -> None:
        self._broadcaster.emit(
            topic, "game.working", envelope(topic, payload), Visibility("seats", frozenset(audience)), durable=False
        )

    async def _announce(self, game_id: GameId, gm_id: SeatId, worker: SeatId | None) -> None:
        topic = game_topic(game_id)
        # Read presence from a fresh session: the worker may be announcing right after a failed
        # write transaction left the ambient session invalid.
        await close_current_session()
        seats = await self._c.repos.seats.for_game(game_id)
        if not seats:
            return
        by_id = {s.id: s for s in seats}
        privileged = frozenset(i for i in (gm_id, worker) if i)
        if self.busy(game_id):
            # While a turn runs there is no error to sanitize, so one frame serves every audience
            # that may see the actor; hidden actors keep the GM-and-self audience.
            audience = self._public_audience(seats, by_id.get(worker) if worker else None) | set(privileged)
            self._audience[game_id] = frozenset(audience)
            phase = self._phase.get(game_id, "thinking")
            self._frame(topic, {"busy": True, "seat_id": worker, "error": None, "phase": phase}, audience)
            return
        # The turn ended. Clear any busy flag for every seat first (a seat moved off scene mid-turn
        # must still see the work finish), then deliver the error split by audience.
        self._frame(topic, {"busy": False, "seat_id": None, "error": None, "phase": None}, {s.id for s in seats})
        error = self.error(game_id)
        failed = self._failed.get(game_id)
        public = self._public_audience(seats, by_id.get(failed) if failed else None)
        if error and public:
            self._frame(topic, {"busy": False, "seat_id": None, "error": PUBLIC_TURN_ERROR, "phase": None}, public)
        # Privileged viewers receive the detailed diagnostics and backstage preparation last.
        phase = "preparing" if self.preparing(game_id) else None
        self._frame(topic, {"busy": False, "seat_id": worker, "error": error, "phase": phase}, {gm_id, *privileged})

    def _draft(
        self,
        game_id: GameId,
        gm_id: SeatId,
        seat_id: SeatId,
        field: DraftField,
        text: str,
        vis: EventVisibility,
        voice: VoiceAction | None = None,
        /,
    ) -> None:
        if self._phase.get(game_id) != "narrating":
            self._phase[game_id] = "narrating"
            # Every seat that saw this turn start learns that its text is now arriving.
            audience = self._audience.get(game_id, frozenset({gm_id, seat_id}))
            self._frame(
                game_topic(game_id), {"busy": True, "seat_id": seat_id, "error": None, "phase": "narrating"}, audience
            )
        self._drafts.update(game_id, seat_id, field, text, vis, voice)

    async def _handle_domain_error(self, game_id: GameId, worker: SeatId | None, exc: DomainError) -> None:
        if exc.code in (ErrorCode.E_INTERRUPTED, ErrorCode.E_CANCELLED):
            logger.info("Table beat superseded for %s: %s", game_id, exc.message)
            if exc.code == ErrorCode.E_INTERRUPTED:
                await close_current_session()
                game = await self._c.repos.games.get(game_id)
                if game is not None and game.status == "active" and game.pace == "active":
                    # Re-run cleanly on the updated seat/model state instead of showing an error banner.
                    self._requested.add(game_id)
            return
        if exc.code == ErrorCode.E_NOT_FOUND:
            await close_current_session()
            if await self._c.repos.games.get(game_id) is None:
                logger.info("Table beat stopped because game %s was deleted", game_id)
                return
        self._errors[game_id] = exc.message
        if worker:
            self._failed[game_id] = worker
        logger.warning("Table beat failed for %s: %s", game_id, exc)

    async def _finish_run(self, game_id: GameId, gm_id: SeatId | None, worker: SeatId | None) -> None:
        rerun = game_id in self._requested
        self._active.discard(game_id)
        self._requested.discard(game_id)
        self._current.pop(game_id, None)
        self._phase.pop(game_id, None)
        self._audience.pop(game_id, None)
        self._drafts.end(game_id)
        if gm_id:
            await self._announce(game_id, gm_id, worker)
            await self._maintain(game_id)
        await close_current_session()
        if rerun and game_id not in self._active:
            self.kick(game_id)

    async def _run(self, game_id: GameId) -> int:
        steps = 0
        gm_id: SeatId | None = None
        worker: SeatId | None = None
        try:
            games = await self._c.load(GameService)
            seats = await self._c.repos.seats.for_game(game_id)
            if not seats:
                return 0
            gm_id = gm_seat(seats).id
            guards = step_guards(self._c.config.play.max_ai_steps, seats)
            while True:
                await close_current_session()
                if game_id in self._requested:
                    # A new trigger or seat change arrived during the last step; refresh cast and start a fresh round.
                    self._requested.discard(game_id)
                    seats = await self._c.repos.seats.for_game(game_id)
                    if not seats:
                        break
                    guards = step_guards(self._c.config.play.max_ai_steps, seats)
                step = await games.next_step(game_id)
                if not step.seat_id or not guards.allows(step.kind):
                    break
                worker = self._current[game_id] = step.seat_id
                await self._step(game_id, gm_id, step.kind, worker)
                guards.record(step.kind)
                steps += 1
            return steps
        except DomainError as exc:
            await self._handle_domain_error(game_id, worker, exc)
            return steps
        except Exception:
            self._errors[game_id] = PUBLIC_TURN_ERROR
            if worker:
                self._failed[game_id] = worker
            logger.exception("Table beat crashed for %s", game_id)
            return steps
        finally:
            await self._finish_run(game_id, gm_id, worker)

    async def _step(self, game_id: GameId, gm_id: SeatId, kind: StepKind, worker: SeatId) -> None:
        if kind == "gm":
            director = await self._c.load(DirectorService)
            if (trigger := await director.due(game_id)) is not None and trigger.reason == "open":
                # The AI GM opens from the Director's brief, so the table waits for it.
                self._phase[game_id] = "preparing"
                await self._announce(game_id, gm_id, worker)
                try:
                    await director.run(game_id, trigger)
                except DomainError as exc:
                    if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED):
                        raise
                    logger.warning("Opening Director failed for %s: %s", game_id, exc)
                except Exception:
                    logger.warning("Opening Director crashed for %s", game_id, exc_info=True)
                await close_current_session()
        self._phase[game_id] = "thinking"
        await self._announce(game_id, gm_id, worker)
        if kind == "roll":
            tables = await self._c.load(TableService)
            async with transaction_scope():
                await tables.roll(game_id, worker)
        elif kind == "judge":
            await (await self._c.load(ChannelService)).judge(game_id)
        elif kind == "voice":
            # The GM's session is untouched, so only the Director may have become due.
            await (await self._c.load(TurnService)).voice(game_id, on_draft=partial(self._draft, game_id, gm_id))
            await self._maintain(game_id)
        else:
            turns = await self._c.load(TurnService)
            await turns.run(game_id, worker, on_draft=partial(self._draft, game_id, gm_id))
            await self._maintain(game_id, worker)

    async def _maintain(self, game_id: GameId, seat_id: SeatId | None = None) -> None:
        """Start background compaction and Director work that became due; failures never stop the table."""
        try:
            await close_current_session()
            game = await self._c.repos.games.get(game_id)
            if game is None or game.status != "active" or game.pace == "paused":
                # A paused table stays quiet until it resumes.
                return
            turns = await self._c.load(TurnService)
            director = await self._c.load(DirectorService)
            if seat_id is not None and not _running(self._compactions.get((game_id, seat_id))):
                if await turns.compaction_due(game_id, seat_id):
                    self._track(
                        self._compactions,
                        (game_id, seat_id),
                        self._runner.submit(
                            "compaction", partial(self._compact, game_id, seat_id), ref_type="game", ref_id=game_id
                        ),
                    )
            if self.preparing(game_id):
                # The running Director looks again before it ends, so guidance that arrived meanwhile is not stranded.
                self._recheck.add(game_id)
            elif (trigger := await director.due(game_id)) is not None:
                gm = gm_seat(await self._c.repos.seats.for_game(game_id))
                # The opening of an AI GM is prepared on the main stage before its first beat;
                # if that run failed and play has already begun, retry it in the background.
                opened = (
                    trigger.reason != "open"
                    or not gm.is_ai
                    or bool(await self._c.repos.game_events.visible(game_id, None, kinds=("narration",), limit=1))
                )
                if opened:
                    self._start_director(game_id, gm.id, trigger)
        except Exception:
            logger.warning("Could not schedule background play work for %s", game_id, exc_info=True)
        finally:
            await close_current_session()

    def _start_director(self, game_id: GameId, gm_id: SeatId, trigger: DirectorTrigger) -> None:
        if self.preparing(game_id):
            # Another check started the Director while this one read; that run looks again before it ends.
            self._recheck.add(game_id)
            return
        self._track(
            self._directors,
            game_id,
            self._runner.submit(
                "director", partial(self._direct, game_id, gm_id, trigger), ref_type="game", ref_id=game_id
            ),
        )

    async def _compact(self, game_id: GameId, seat_id: SeatId) -> None:
        try:
            turns = await self._c.load(TurnService)
            if await turns.compact(game_id, seat_id):
                logger.info("Compacted the agent session of seat %s in game %s", seat_id, game_id)
        except Exception:
            logger.warning("Background compaction failed for seat %s in game %s", seat_id, game_id, exc_info=True)
        finally:
            await close_current_session()

    async def _direct(self, game_id: GameId, gm_id: SeatId, trigger: DirectorTrigger) -> None:
        """Refresh the brief, then again while guidance that arrived during a run is due.

        Follow-up runs stay in this task, so the table keeps showing its preparation and pausing still cancels them.
        A failed run ends the chain; the next maintenance check retries it.
        """
        try:
            if not self.busy(game_id):
                await self._announce(game_id, gm_id, None)
            director = await self._c.load(DirectorService)
            due: DirectorTrigger | None = trigger
            while due is not None:
                await director.run(game_id, due)
                due = await self._follow_up(game_id, director)
        except Exception:
            logger.warning("The Director could not refresh the brief for %s", game_id, exc_info=True)
        finally:
            self._directors.pop(game_id, None)
            self._recheck.discard(game_id)
            if not self.busy(game_id):
                await self._announce(game_id, gm_id, None)
            await close_current_session()

    async def _follow_up(self, game_id: GameId, director: DirectorService) -> DirectorTrigger | None:
        """What became due while the Director ran, such as a request from the GM desk, unless the table stopped.

        A maintenance check that finds the Director busy marks the table, so guidance that lands while this reads is
        looked for once more instead of waiting for the next main-stage turn.
        """
        while True:
            self._recheck.discard(game_id)
            await close_current_session()
            game = await self._c.repos.games.get(game_id)
            if game is None or game.status != "active" or game.pace == "paused":
                return None
            trigger = await director.due(game_id)
            # The opening is prepared once.
            if trigger is not None and trigger.reason != "open":
                return trigger
            if game_id not in self._recheck:
                return None
