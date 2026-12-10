"""The server's task runner: bounded background jobs, held only while they are queued or running."""

from __future__ import annotations

import asyncio

from fireside.server.tasks import TaskRunner


async def test_the_runner_holds_a_job_only_until_it_ends():
    runner = TaskRunner(max_concurrency=1)
    gate = asyncio.Event()
    first, second = runner.submit("first", gate.wait), runner.submit("second", gate.wait)
    assert set(runner._tasks) == {first.task_id, second.task_id}
    gate.set()
    await runner.wait_idle()
    await asyncio.sleep(0)
    assert not runner._tasks and (first.status, second.status) == ("succeeded", "succeeded")


async def test_a_job_cancelled_before_its_first_step_is_recorded_as_cancelled_and_let_go():
    runner = TaskRunner()
    ran = asyncio.Event()

    async def job() -> None:
        ran.set()

    handle = runner.submit("job", job)
    assert handle.task is not None
    handle.task.cancel()
    await asyncio.wait({handle.task})
    await asyncio.sleep(0)
    assert not ran.is_set() and handle.status == "cancelled" and handle.ended_at is not None
    assert not runner._tasks
