"""The rooms of the tables in play: their state, their lanes and their subscriptions, without the application."""

from __future__ import annotations

import asyncio
from typing import Any, cast

from fireside.models.events import GameEventAppended, GameUpdated, SeatChanged
from fireside.models.ids import GameEventId, GameId, SeatId
from fireside.server.game_room import GameRoomRegistry
from fireside.server.tasks import TaskRunner
from fireside_kernel.events import InProcessEventBus

GAME = GameId("gam_room")


class CountingBus(InProcessEventBus):
    """An event bus that counts the handlers still subscribed."""

    def __init__(self) -> None:
        super().__init__()
        self.subscribed = 0

    def subscribe(self, event_type, handler):
        unsubscribe = super().subscribe(event_type, handler)
        self.subscribed += 1

        def counted() -> None:
            self.subscribed -= 1
            unsubscribe()

        return counted


def _registry(runner: TaskRunner, bus: InProcessEventBus) -> GameRoomRegistry:
    # Queuing, pausing and closing rooms touch neither the application nor the broadcaster.
    return GameRoomRegistry(cast(Any, None), runner=runner, broadcaster=cast(Any, None), bus=bus, draft_interval_s=0.1)


async def test_a_kick_cancelled_while_it_waits_for_a_runner_slot_leaves_the_table_idle():
    runner = TaskRunner(max_concurrency=1)
    slot = asyncio.Event()
    runner.submit("other", slot.wait)
    rooms = _registry(runner, InProcessEventBus())
    rooms.kick(GAME)
    await asyncio.sleep(0)
    assert rooms.busy(GAME) and rooms.working_phase(GAME) == "thinking"
    rooms.pause(GAME)
    await runner.wait_idle(timeout=0.1)
    room = rooms.get(GAME)
    assert room is not None and room.idle
    assert not rooms.busy(GAME) and rooms.working_phase(GAME) is None and rooms.working_seat(GAME) is None
    slot.set()
    await runner.wait_idle()


async def test_reading_a_table_never_opens_its_room():
    rooms = _registry(TaskRunner(), InProcessEventBus())
    assert (rooms.busy(GAME), rooms.working_phase(GAME), rooms.error(GAME), rooms.failed_seat(GAME)) == (
        False,
        None,
        None,
        None,
    )
    assert rooms.get(GAME) is None


async def test_a_room_listens_only_to_its_own_game_and_stops_listening_once_discarded():
    runner = TaskRunner(max_concurrency=1)
    slot = asyncio.Event()
    runner.submit("other", slot.wait)
    bus = CountingBus()
    rooms = _registry(runner, bus)
    room = rooms.room(GAME)
    assert rooms.room(GAME) is room and bus.subscribed == 3
    # Opening the room looks for due guidance at once; pausing drops it before it reaches the application.
    assert room.director.active
    room.pause()
    await runner.wait_idle(timeout=0.1)
    assert room.idle
    # Another game's events and seat changes leave this room alone.
    other = GameId("gam_other")
    bus.publish([GameUpdated(game_id=other), SeatChanged(game_id=other, seat_id=SeatId("seat_x"))])
    assert room.idle
    # Its own committed events wake its Director.
    bus.publish([GameEventAppended(game_id=GAME, game_event_id=GameEventId("gev_1"), seq=1)])
    assert room.director.active
    room.pause()
    await rooms.discard(GAME)
    assert bus.subscribed == 0 and rooms.get(GAME) is None and room.idle
    bus.publish([GameUpdated(game_id=GAME)])
    assert room.idle
    slot.set()
    await runner.wait_idle()


async def test_a_seat_change_clears_the_failure_shown_for_the_table():
    bus = InProcessEventBus()
    rooms = _registry(TaskRunner(), bus)
    room = rooms.room(GAME)
    room.pause()
    await room.director.wait_idle()
    room.error, room.failed_seat = "provider failure", SeatId("seat_a")
    bus.publish([SeatChanged(game_id=GAME, seat_id=SeatId("seat_b"))])
    assert (rooms.error(GAME), rooms.failed_seat(GAME)) == (None, None)
    # With the main stage idle there is nothing to stop or restart.
    assert not room.main.active


async def test_closing_the_registry_closes_every_room():
    runner = TaskRunner(max_concurrency=1)
    slot = asyncio.Event()
    runner.submit("other", slot.wait)
    bus = CountingBus()
    rooms = _registry(runner, bus)
    first, second = rooms.room(GAME), rooms.room(GameId("gam_second"))
    await rooms.aclose(grace_s=1.0)
    assert bus.subscribed == 0 and first.idle and second.idle and rooms.get(GAME) is None
    slot.set()
    await runner.wait_idle()
