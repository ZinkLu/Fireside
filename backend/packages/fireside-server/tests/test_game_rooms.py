"""The rooms of the tables in play: their state, their lanes, their subscriptions and their lifetime, without the
application."""

from __future__ import annotations

import asyncio
import gc
import weakref
from typing import Any, cast

from fireside_models.events import GameEventAppended, GameUpdated, SeatChanged
from fireside_models.ids import GameEventId, GameId, SeatId
from fireside_server.broadcaster import Broadcaster, Frame, Subscription, Viewer
from fireside_server.game_room import GameRoomRegistry
from fireside_server.tasks import TaskRunner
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


def _registry(
    runner: TaskRunner,
    bus: InProcessEventBus,
    broadcaster: Broadcaster | None = None,
    *,
    idle_grace_s: float = 60,
) -> GameRoomRegistry:
    # Queuing, pausing and closing rooms never reach the application.
    return GameRoomRegistry(
        cast(Any, None),
        runner=runner,
        broadcaster=broadcaster or Broadcaster(),
        bus=bus,
        draft_interval_s=0.1,
        idle_grace_s=idle_grace_s,
    )


class Tab:
    """A browser tab's connection, which only needs to exist for the rooms to count its subscription."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()

    def push(self, sub: Subscription, frame: Frame) -> None:
        pass


def _watch(broadcaster: Broadcaster, key: str, game_id: GameId = GAME) -> Subscription:
    """Subscribe a tab to the table, as the realtime socket does."""
    sub = Subscription(key=key, topic=("game", game_id), view=Viewer(), sink=Tab())
    broadcaster.attach(sub, None)
    return sub


async def _closed(rooms: GameRoomRegistry, game_id: GameId = GAME) -> None:
    """Wait until the registry has let go of the game's room."""
    async with asyncio.timeout(5):
        while rooms.get(game_id) is not None:
            await asyncio.sleep(0.005)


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


class FakeSeatAgent:
    """Records what the room asks of a seat's long-lived agent."""

    def __init__(self) -> None:
        self.busy = True
        self.calls: list[str] = []

    def cancel(self) -> None:
        self.calls.append("cancel")

    def close(self) -> None:
        self.calls.append("close")

    async def aclose(self) -> None:
        self.calls.append("aclose")
        self.busy = False


async def test_a_room_closes_a_seats_agent_when_the_seat_changes_and_every_agent_when_it_closes():
    bus = InProcessEventBus()
    rooms = _registry(TaskRunner(), bus)
    room = rooms.room(GAME)
    room.pause()
    await room.director.wait_idle()
    changed, kept = FakeSeatAgent(), FakeSeatAgent()
    room._agents = cast(Any, {SeatId("seat_a"): changed, SeatId("seat_b"): kept})
    # A seat's background compaction keeps the room from being idle.
    assert not room.idle
    bus.publish([SeatChanged(game_id=GAME, seat_id=SeatId("seat_a"))])
    assert changed.calls == ["close"] and list(room._agents) == [SeatId("seat_b")]
    # Pausing stops the compaction of the seats that stay; their agents stay too.
    room.pause()
    assert kept.calls == ["cancel"] and list(room._agents) == [SeatId("seat_b")]
    bus.publish([GameUpdated(game_id=GAME, ended=True)])
    assert kept.calls == ["cancel", "close"]
    await rooms.discard(GAME)
    assert kept.calls == ["cancel", "close", "aclose"] and not room._agents and room.idle


async def test_a_tables_viewers_keep_its_room_and_it_closes_a_grace_after_the_last_one_leaves():
    runner, bus, broadcaster = TaskRunner(), CountingBus(), Broadcaster()
    rooms = _registry(runner, bus, broadcaster, idle_grace_s=0.02)
    first = _watch(broadcaster, "first")
    room = rooms.get(GAME)
    # The first viewer opens the room, which looks for due guidance; pausing drops it before it reaches the application.
    assert room is not None and bus.subscribed == 3 and room.director.active
    room.pause()
    second = _watch(broadcaster, "second")
    broadcaster.detach(first)
    await asyncio.sleep(0.1)
    assert rooms.get(GAME) is room, "another tab still watches the table"
    # A reload within the grace finds the same room.
    broadcaster.detach(second)
    first = _watch(broadcaster, "first")
    await asyncio.sleep(0.1)
    assert rooms.get(GAME) is room
    broadcaster.detach(first)
    await _closed(rooms)
    await runner.wait_idle()
    assert bus.subscribed == 0 and room.idle
    # Its game's events no longer reach it, and the next viewer opens a new room.
    bus.publish([GameUpdated(game_id=GAME)])
    assert not room.director.active
    _watch(broadcaster, "later")
    reopened = rooms.get(GAME)
    assert reopened is not None and reopened is not room
    reopened.pause()
    await rooms.aclose(grace_s=1.0)


async def test_a_room_nobody_watches_closes_once_its_work_has_ended():
    runner = TaskRunner(max_concurrency=1)
    slot = asyncio.Event()
    runner.submit("other", slot.wait)
    bus = CountingBus()
    rooms = _registry(runner, bus, idle_grace_s=0.02)
    # A kick opens the room though nobody watches the table; its run waits for a runner slot past the grace.
    rooms.kick(GAME)
    room = rooms.get(GAME)
    await asyncio.sleep(0.1)
    assert rooms.get(GAME) is room and room is not None and not room.idle
    room.pause()
    await _closed(rooms)
    assert bus.subscribed == 0
    slot.set()
    await runner.wait_idle()
    assert room.idle


async def test_a_closed_room_leaves_no_task_or_reference_behind():
    runner, broadcaster = TaskRunner(), Broadcaster()
    rooms = _registry(runner, CountingBus(), broadcaster, idle_grace_s=0)
    tab = _watch(broadcaster, "tab")
    room = rooms.get(GAME)
    assert room is not None
    room.pause()
    gone = weakref.ref(room)
    del room
    broadcaster.detach(tab)
    await _closed(rooms)
    await runner.wait_idle()
    await asyncio.sleep(0)
    gc.collect()
    assert gone() is None
    assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("fireside-") and not t.done()]


async def test_after_shutdown_no_release_is_pending_and_viewers_open_no_room():
    runner, bus, broadcaster = TaskRunner(), CountingBus(), Broadcaster()
    rooms = _registry(runner, bus, broadcaster, idle_grace_s=0.02)
    room = rooms.room(GAME)
    room.pause()
    await rooms.aclose(grace_s=1.0)
    assert room._release is None
    _watch(broadcaster, "late")
    await asyncio.sleep(0.05)
    assert rooms.get(GAME) is None and bus.subscribed == 0
