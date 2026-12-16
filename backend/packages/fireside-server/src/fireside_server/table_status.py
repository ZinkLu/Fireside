"""What the people at a table learn of its AI work: the `game.working` frames and the live draft of the turn in flight.

The main stage tells every seat that may see its actor that a step started, that its text is arriving and that the
round ended, and how a failed turn failed in the words each audience may read. Backstage work, the Director preparing
the brief, concerns the GM side alone: while the main stage is idle it reaches only the GM (and an observing owner),
so a seated player's view of the table never changes for it.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Literal

from fireside_models.ids import GameId, SeatId
from fireside_models.play import EventVisibility, Seat, VoiceAction
from fireside_play.drafts import DraftField
from fireside_server.broadcaster import Broadcaster, Visibility
from fireside_server.frame_mapping import envelope, game_topic

#: Sanitized failure copy for seated players. Detailed diagnostics stay with the GM and owner.
PUBLIC_TURN_ERROR = "The AI turn failed. Continue to retry."

WorkingPhase = Literal["preparing", "thinking", "narrating"]


def public_audience(seats: Sequence[Seat], actor: Seat | None) -> set[SeatId]:
    """Seats that may learn this actor is working, mirroring the game view's known-seat rule.

    The GM is known to every seat; an on-scene character is known to the seats present in the scene; an away or
    off-scene character stays hidden from everyone but the GM and itself.
    """
    if actor is None:
        return set()
    if actor.role == "gm":
        return {s.id for s in seats}
    if actor.on_scene:
        return {s.id for s in seats if s.role == "gm" or s.on_scene}
    return set()


class TableStatus:
    """The working frames and drafts of one table.

    Each frame is built from the seats and the table state its caller has just read, so a frame never reports state
    that changed while the seats were being read. A draft goes out at most once per `draft_interval_s` and only when
    it changed; the turn reports its draft with every streamed chunk, so a draft the interval held back still goes out
    with a later one.
    """

    def __init__(self, game_id: GameId, *, broadcaster: Broadcaster, draft_interval_s: float) -> None:
        self.game_id = game_id
        self.topic = game_topic(game_id)
        self._broadcaster = broadcaster
        self._draft_interval_s = draft_interval_s
        #: The phase of the main stage's current step, None while it is idle.
        self.phase: WorkingPhase | None = None
        #: Who saw the current step start; a phase change within the step reaches the same seats.
        self._audience: frozenset[SeatId] = frozenset()
        self._draft_at = 0.0
        self._draft_sent: tuple[SeatId, DraftField, str, VoiceAction | None] | None = None

    def working(self, seats: Sequence[Seat], gm_id: SeatId, seat_id: SeatId, phase: WorkingPhase) -> None:
        """A main-stage step started or entered a new phase: every seat that may see its actor learns it.

        While a step runs there is no error to sanitize, so one frame serves every audience that may see the actor;
        a hidden actor keeps the GM-and-self audience.
        """
        self.phase = phase
        if not seats:
            return
        actor = next((s for s in seats if s.id == seat_id), None)
        self._audience = frozenset(public_audience(seats, actor) | {gm_id, seat_id})
        self._frame({"busy": True, "seat_id": seat_id, "error": None, "phase": phase}, self._audience)

    def draft(
        self,
        gm_id: SeatId,
        seat_id: SeatId,
        field: DraftField,
        text: str,
        vis: EventVisibility,
        voice: VoiceAction | None = None,
        /,
    ) -> None:
        """Send the live draft of the step in flight; one the GM writes for an unseated figure also names it."""
        if self.phase != "narrating":
            self.phase = "narrating"
            # Every seat that saw this step start learns that its text is now arriving.
            audience = self._audience or frozenset({gm_id, seat_id})
            self._frame({"busy": True, "seat_id": seat_id, "error": None, "phase": "narrating"}, audience)
        draft = (seat_id, field, text, voice)
        if self._draft_sent == draft:
            return
        now = time.monotonic()
        if now - self._draft_at < self._draft_interval_s:
            return
        self._draft_at, self._draft_sent = now, draft
        payload: dict[str, object] = {"seat_id": seat_id, "field": field, "text": text}
        if voice is not None:
            payload |= {"voice": voice.name, "doc": voice.doc}
        self._broadcaster.emit(
            self.topic, "game.draft", envelope(self.topic, payload), Visibility("event", event=vis), durable=False
        )

    def idle(
        self,
        seats: Sequence[Seat],
        gm_id: SeatId,
        last: SeatId | None,
        error: str | None,
        failed: SeatId | None,
        *,
        preparing: bool,
    ) -> None:
        """The main stage stopped: every seat learns it first, then each audience the failure it may read.

        A seat moved off scene during the step still sees the work end. Players learn only that a turn they could see
        failed, in sanitized words; the GM side receives the detailed error and whether the Director is preparing.
        """
        self.phase, self._audience = None, frozenset()
        self._draft_at, self._draft_sent = 0.0, None
        if not seats:
            return
        by_id = {s.id: s for s in seats}
        self._frame({"busy": False, "seat_id": None, "error": None, "phase": None}, {s.id for s in seats})
        public = public_audience(seats, by_id.get(failed) if failed else None)
        if error and public:
            self._frame({"busy": False, "seat_id": None, "error": PUBLIC_TURN_ERROR, "phase": None}, public)
        privileged = {gm_id, last} if last else {gm_id}
        phase = "preparing" if preparing else None
        self._frame({"busy": False, "seat_id": last, "error": error, "phase": phase}, privileged)

    def backstage(self, gm_id: SeatId, *, preparing: bool, error: str | None) -> None:
        """The Director started or stopped preparing while the main stage is idle: only the GM side learns it.

        The frame repeats the Narrator's current error, so the host view of the last turn stays as it was.
        """
        phase = "preparing" if preparing else None
        self._frame({"busy": False, "seat_id": None, "error": error, "phase": phase}, {gm_id})

    def _frame(self, payload: dict[str, object], audience: set[SeatId] | frozenset[SeatId]) -> None:
        self._broadcaster.emit(
            self.topic,
            "game.working",
            envelope(self.topic, payload),
            Visibility("seats", frozenset(audience)),
            durable=False,
        )


__all__ = ["PUBLIC_TURN_ERROR", "TableStatus", "WorkingPhase", "public_audience"]
