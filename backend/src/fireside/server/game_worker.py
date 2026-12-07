"""Advance one response round per trigger. Auto-advance lasts only for this process."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING

from fireside_kernel.errors import DomainError

from fireside.models.ids import GameId, SeatId
from fireside.models.play import EventVisibility, Seat
from fireside.play.service.games import GameService
from fireside.play.service.table import TableService
from fireside.play.service.turns import TurnService
from fireside.server.broadcaster import Broadcaster, Visibility
from fireside.server.frame_mapping import envelope, game_topic
from fireside.store.orm.session import close_current_session
from fireside.store.orm.transaction import transaction_scope

if TYPE_CHECKING:
    from fireside.bootstrap.container import Container
    from fireside.server.tasks import TaskRunner

logger = logging.getLogger(__name__)

#: Sanitized failure copy for seated players. Detailed diagnostics stay with the GM and owner.
PUBLIC_TURN_ERROR = "The AI turn failed. Continue to retry."


class GameDrafts:
    def __init__(self, broadcaster: Broadcaster, *, interval_s: float) -> None:
        self.broadcaster = broadcaster
        self.interval_s = interval_s
        self._last: dict[GameId, float] = {}

    def update(self, game_id: GameId, seat_id: SeatId, text: str, vis: EventVisibility) -> None:
        now = time.monotonic()
        if now - self._last.get(game_id, 0) < self.interval_s:
            return
        self._last[game_id] = now
        topic = game_topic(game_id)
        self.broadcaster.emit(
            topic,
            "game.draft",
            envelope(topic, {"seat_id": seat_id, "field": "narration", "text": text}),
            Visibility("event", event=vis),
            durable=False,
        )

    def end(self, game_id: GameId) -> None:
        self._last.pop(game_id, None)


class GameWorker:
    def __init__(
        self, container: Container, *, runner: TaskRunner, broadcaster: Broadcaster, drafts: GameDrafts
    ) -> None:
        self._c, self._runner, self._broadcaster, self._drafts = container, runner, broadcaster, drafts
        self._active: set[GameId] = set()
        self._requested: set[GameId] = set()
        self._auto: set[GameId] = set()
        self._current: dict[GameId, SeatId] = {}
        self._errors: dict[GameId, str] = {}
        self._failed: dict[GameId, SeatId] = {}

    def busy(self, game_id: GameId) -> bool:
        return game_id in self._active

    def working_seat(self, game_id: GameId) -> SeatId | None:
        return self._current.get(game_id)

    def error(self, game_id: GameId) -> str | None:
        return self._errors.get(game_id)

    def failed_seat(self, game_id: GameId) -> SeatId | None:
        """The actor whose turn failed, used to decide whether players may see a sanitized error."""
        return self._failed.get(game_id)

    def auto(self, game_id: GameId) -> bool:
        return game_id in self._auto

    def set_auto(self, game_id: GameId, enabled: bool) -> None:
        if enabled:
            self._auto.add(game_id)
            self.kick(game_id, force=True)
        else:
            self._auto.discard(game_id)

    def kick(self, game_id: GameId, *, force: bool = False) -> None:
        self._errors.pop(game_id, None)
        self._failed.pop(game_id, None)
        if game_id in self._active:
            self._requested.add(game_id)
            return
        self._active.add(game_id)
        self._runner.submit("game", partial(self._run, game_id, force), ref_type="game", ref_id=game_id)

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

    async def _announce(self, game_id: GameId, gm_id: SeatId, worker: SeatId | None) -> None:
        topic = game_topic(game_id)
        # Read presence from a fresh session: the worker may be announcing right after a failed
        # write transaction left the ambient session invalid.
        await close_current_session()
        seats = await self._c.repos.seats.for_game(game_id)
        by_id = {s.id: s for s in seats}
        privileged = frozenset(i for i in (gm_id, worker) if i)
        if self.busy(game_id):
            # While a turn runs there is no error to sanitize, so one frame serves every audience
            # that may see the actor; hidden actors keep the GM-and-self audience.
            audience = self._public_audience(seats, by_id.get(worker) if worker else None) | set(privileged)
            self._broadcaster.emit(
                topic,
                "game.working",
                envelope(topic, {"busy": True, "seat_id": worker, "error": None}),
                Visibility("seats", frozenset(audience)),
                durable=False,
            )
            return
        # The turn ended. Clear any busy flag for every seat first (a seat moved off scene mid-turn
        # must still see the work finish), then deliver the error split by audience.
        self._broadcaster.emit(
            topic,
            "game.working",
            envelope(topic, {"busy": False, "seat_id": None, "error": None}),
            Visibility("seats", frozenset(s.id for s in seats)),
            durable=False,
        )
        error = self.error(game_id)
        failed = self._failed.get(game_id)
        public = self._public_audience(seats, by_id.get(failed) if failed else None)
        if error and public:
            self._broadcaster.emit(
                topic,
                "game.working",
                envelope(topic, {"busy": False, "seat_id": None, "error": PUBLIC_TURN_ERROR}),
                Visibility("seats", frozenset(public)),
                durable=False,
            )
        # Privileged viewers receive the detailed diagnostics last so it is their final state.
        self._broadcaster.emit(
            topic,
            "game.working",
            envelope(topic, {"busy": False, "seat_id": worker, "error": error}),
            Visibility("seats", privileged),
            durable=False,
        )

    async def _run(self, game_id: GameId, force: bool) -> int:
        steps = 0
        gm_id: SeatId | None = None
        worker = None
        try:
            games = await self._c.load(GameService)
            tables = await self._c.load(TableService)
            turns = await self._c.load(TurnService)
            gm_id = next(s.id for s in await self._c.repos.seats.for_game(game_id) if s.role == "gm")
            while True:
                await close_current_session()
                self._requested.discard(game_id)
                step = await games.next_step(game_id, force=force or self.auto(game_id))
                if not step.seat_id:
                    break
                worker = self._current[game_id] = step.seat_id
                await self._announce(game_id, gm_id, worker)
                if step.kind == "roll":
                    async with transaction_scope():
                        await tables.roll(game_id, worker)
                else:
                    await turns.run(game_id, worker, on_draft=partial(self._drafts.update, game_id))
                steps += 1
                force = True
                if step.kind == "gm" and not self.auto(game_id) and game_id not in self._requested:
                    break
            return steps
        except DomainError as exc:
            self._errors[game_id] = exc.message
            if worker:
                self._failed[game_id] = worker
            self._auto.discard(game_id)
            logger.warning("Table beat failed for %s: %s", game_id, exc)
            return steps
        except Exception:
            self._errors[game_id] = PUBLIC_TURN_ERROR
            if worker:
                self._failed[game_id] = worker
            self._auto.discard(game_id)
            logger.exception("Table beat crashed for %s", game_id)
            return steps
        finally:
            self._active.discard(game_id)
            self._requested.discard(game_id)
            self._current.pop(game_id, None)
            self._drafts.end(game_id)
            if gm_id:
                await self._announce(game_id, gm_id, worker)
            await close_current_session()
