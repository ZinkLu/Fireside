"""Run a host's background jobs after the test releases them."""

import asyncio
from collections.abc import Awaitable, Callable

from fireside.store.orm.session import close_current_session


class BackgroundJobs:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.tasks: list[asyncio.Task[None]] = []

    def spawn(self, job: Callable[[], Awaitable[None]]) -> asyncio.Task[None]:
        async def run() -> None:
            try:
                await self.release.wait()
                await job()
            finally:
                await close_current_session()

        task = asyncio.create_task(run())
        self.tasks.append(task)
        return task

    async def finish(self) -> None:
        self.release.set()
        await asyncio.gather(*self.tasks)
