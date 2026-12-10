"""The single-flight lane that the main stage and the Director of a table run in."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from fireside.server.lane import Lane
from fireside.server.tasks import TaskRunner


async def _until(predicate: Callable[[], bool], timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        assert loop.time() < deadline, "the lane did not get there in time"
        await asyncio.sleep(0.005)


class Work:
    """Background work that records its passes and can be held at the start of one."""

    def __init__(self) -> None:
        self.passes = 0
        self.ended = 0
        self.hold: asyncio.Event | None = None

    async def __call__(self) -> None:
        self.passes += 1
        try:
            if self.hold is not None:
                await self.hold.wait()
        finally:
            self.ended += 1


async def test_triggers_that_arrive_during_a_run_coalesce_into_one_more_pass():
    work = Work()
    work.hold = asyncio.Event()
    lane = Lane(TaskRunner(), "test", work, ref_id="gam_lane")
    lane.trigger()
    await _until(lambda: work.passes == 1)
    for _ in range(5):
        lane.trigger()
    assert lane.active and lane.dirty
    work.hold.set()
    await lane.wait_idle()
    assert (work.passes, lane.active, lane.dirty) == (2, False, False)


async def test_work_that_takes_up_the_triggers_itself_runs_no_extra_pass():
    lane: Lane
    passes: list[bool] = []

    async def work() -> None:
        lane.trigger()
        # The main stage clears the triggers before it reads the floor queue: what it reads includes them.
        lane.clear_dirty()
        passes.append(lane.dirty)

    lane = Lane(TaskRunner(), "test", work, ref_id="gam_lane")
    lane.trigger()
    await lane.wait_idle()
    assert passes == [False]


async def test_a_run_cancelled_while_it_waits_for_a_runner_slot_leaves_the_lane_idle():
    runner = TaskRunner(max_concurrency=1)
    slot = asyncio.Event()
    runner.submit("other", slot.wait)
    work = Work()
    lane = Lane(runner, "test", work, ref_id="gam_lane")
    lane.trigger()
    await asyncio.sleep(0)
    assert lane.active
    lane.cancel()
    await lane.wait_idle()
    assert (lane.active, lane.dirty, work.passes) == (False, False, 0)
    slot.set()
    # The lane works again on the next trigger.
    lane.trigger()
    await lane.wait_idle()
    assert work.passes == 1


async def test_cancelling_stops_the_run_and_drops_the_triggers_it_had_not_taken_up():
    work = Work()
    work.hold = asyncio.Event()
    lane = Lane(TaskRunner(), "test", work, ref_id="gam_lane")
    lane.trigger()
    await _until(lambda: work.passes == 1)
    lane.trigger()
    lane.cancel()
    await lane.wait_idle()
    assert (work.passes, work.ended, lane.active, lane.dirty) == (1, 1, False, False)


async def test_cancelling_to_rerun_starts_the_work_over_once_the_run_stopped():
    work = Work()
    work.hold = asyncio.Event()
    lane = Lane(TaskRunner(), "test", work, ref_id="gam_lane")
    lane.trigger()
    await _until(lambda: work.passes == 1)
    lane.cancel(rerun=True)
    await _until(lambda: work.passes == 2)
    assert work.ended == 1
    work.hold.set()
    await lane.wait_idle()
    assert (work.passes, work.ended, lane.active) == (2, 2, False)


async def test_waiting_for_the_lane_never_cancels_its_run():
    work = Work()
    work.hold = asyncio.Event()
    lane = Lane(TaskRunner(), "test", work, ref_id="gam_lane")
    lane.trigger()
    await _until(lambda: work.passes == 1)
    waiter = asyncio.create_task(lane.wait_idle())
    await asyncio.sleep(0.01)
    waiter.cancel()
    await asyncio.gather(waiter, return_exceptions=True)
    assert lane.active and work.ended == 0
    work.hold.set()
    await lane.wait_idle()
    assert work.ended == 1


async def test_a_closed_lane_waits_for_its_run_to_end_and_starts_nothing_again():
    work = Work()
    work.hold = asyncio.Event()
    lane = Lane(TaskRunner(), "test", work, ref_id="gam_lane")
    lane.trigger()
    await _until(lambda: work.passes == 1)
    lane.trigger()
    await lane.aclose()
    assert (work.passes, work.ended, lane.active) == (1, 1, False)
    lane.trigger()
    assert not lane.active and work.passes == 1


async def test_a_trigger_after_the_runner_closed_starts_nothing_and_raises_nothing():
    runner = TaskRunner()
    await runner.shutdown(0)
    work = Work()
    lane = Lane(runner, "test", work, ref_id="gam_lane")
    lane.trigger()
    assert (lane.active, lane.dirty, work.passes) == (False, False, 0)
