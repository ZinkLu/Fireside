"""A single-flight lane of background work: one run at a time, and the triggers that arrive meanwhile run it once more.

The main stage and the backstage Director of a table each run in a lane. A trigger starts the work when the lane is
idle and only marks it dirty while a run is queued or in progress, so any number of triggers coalesce into one more
pass, which starts as soon as the current one ends. The lane holds its task until that task ends, however it ends: a
run cancelled while it still waited for a runner slot never started its work, and the lane is idle again all the same.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import TYPE_CHECKING

from fireside_kernel.errors import DomainError

if TYPE_CHECKING:
    from fireside.server.tasks import TaskHandle, TaskRunner

logger = logging.getLogger(__name__)


class Lane:
    """Run `work` in the background, never twice at once, again for every batch of triggers that arrived meanwhile."""

    def __init__(self, runner: TaskRunner, kind: str, work: Callable[[], Awaitable[None]], *, ref_id: str) -> None:
        self._runner = runner
        self.kind = kind
        self._work = work
        self._ref_id = ref_id
        self._handle: TaskHandle | None = None
        self._dirty = False
        self._closed = False

    @property
    def active(self) -> bool:
        """Whether a run is queued for a runner slot or in progress."""
        return self._handle is not None

    @property
    def dirty(self) -> bool:
        """Whether a trigger arrived that no run has taken up yet."""
        return self._dirty

    def clear_dirty(self) -> None:
        """Take up every trigger so far: the work is about to read the current state."""
        self._dirty = False

    def trigger(self) -> None:
        """Run the work: now when the lane is idle, else once more as soon as the run in progress ends."""
        if self._closed:
            return
        self._dirty = True
        if self._handle is None:
            self._start()

    def cancel(self, *, rerun: bool = False) -> None:
        """Stop the run in progress; with `rerun` the work starts over once it stopped, else it waits for a trigger."""
        self._dirty = rerun and not self._closed
        if self._handle is not None and self._handle.task is not None:
            self._handle.task.cancel()

    async def wait_idle(self) -> None:
        """Wait until no run is queued or in progress, the runs that coalesced triggers started included.

        Waiting never cancels the run: cancelling the waiter leaves the lane as it is.
        """
        while (handle := self._handle) is not None and handle.task is not None:
            await asyncio.wait({handle.task})

    async def aclose(self) -> None:
        """Stop for good: cancel the run in progress, wait for it to end and start nothing again."""
        self._closed = True
        self.cancel()
        await self.wait_idle()

    def _start(self) -> None:
        try:
            handle = self._runner.submit(self.kind, self._drive, ref_type="game", ref_id=self._ref_id)
        except DomainError:
            # The server is shutting down: the work does not start again.
            self._dirty = False
            logger.info("%s lane of %s not started: the task runner is closed", self.kind, self._ref_id)
            return
        self._handle = handle
        if handle.task is not None:
            handle.task.add_done_callback(partial(self._ended, handle))

    async def _drive(self) -> None:
        while self._dirty and not self._closed:
            self._dirty = False
            await self._work()

    def _ended(self, handle: TaskHandle, _: asyncio.Task[None]) -> None:
        if self._handle is handle:
            self._handle = None
        if self._dirty and not self._closed and self._handle is None:
            # A trigger arrived after the last pass looked, or the run was cancelled to start over.
            self._start()


__all__ = ["Lane"]
