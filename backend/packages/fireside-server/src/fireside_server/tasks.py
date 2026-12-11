"""Track background jobs for the lifetime of the server."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Literal

from fireside_kernel.errors import DomainError, ErrorCode

from fireside_models.ids import TaskId, new_task_id

logger = logging.getLogger(__name__)

TaskStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]


@dataclass(frozen=True, kw_only=True)
class TaskError:
    code: str
    message: str = ""


@dataclass(frozen=True, kw_only=True)
class TaskRef:
    type: str
    id: str


@dataclass
class TaskHandle:
    task_id: TaskId
    kind: str
    status: TaskStatus = "queued"
    ref: TaskRef | None = None
    error: TaskError | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    # submit creates the task with this handle and binds it before registering or returning the handle.
    task: asyncio.Task[None] = field(init=False)

    @property
    def ref_id(self) -> str | None:
        return self.ref.id if self.ref else None


class TaskRunner:
    """Run background jobs, at most `max_concurrency` at once, and track them until they end.

    The runner holds a job only while it is queued or running: a finished job's handle stays with whoever submitted it.
    """

    def __init__(self, *, max_concurrency: int = 8) -> None:
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        self._tasks: dict[str, TaskHandle] = {}
        self._closed = False

    def submit(
        self,
        kind: str,
        fn: Callable[[], Awaitable[object]],
        *,
        ref_type: str | None = None,
        ref_id: str | None = None,
    ) -> TaskHandle:
        """Schedule a bounded background task."""
        if self._closed:
            raise DomainError(ErrorCode.E_INTERNAL, "Server shutting down")
        h = TaskHandle(
            task_id=new_task_id(),
            kind=kind,
            ref=TaskRef(type=ref_type or kind, id=ref_id) if ref_id else None,
        )
        h.task = asyncio.get_running_loop().create_task(self._wrap(h, fn), name=f"fireside-{kind}-{h.task_id}")
        self._tasks[h.task_id] = h
        h.task.add_done_callback(partial(self._ended, h))
        logger.info("task submitted id=%s kind=%s ref=%s", h.task_id, kind, ref_id)
        return h

    def _ended(self, h: TaskHandle, _: asyncio.Task[None]) -> None:
        """Let go of a finished job.

        A job cancelled before its first step never entered `_wrap`, so it is recorded as cancelled here; its task
        still holds the cancellation with the job's frame, which must not stay reachable from the runner.
        """
        if h.status in ("queued", "running"):
            h.status, h.ended_at = "cancelled", datetime.now(UTC)
            logger.info("task finished id=%s kind=%s status=cancelled before it started", h.task_id, h.kind)
        self._tasks.pop(h.task_id, None)

    async def _wrap(self, h: TaskHandle, fn: Callable[[], Awaitable[object]]) -> None:
        try:
            async with self._sem:
                h.status, h.started_at = "running", datetime.now(UTC)
                await fn()
            h.status = "succeeded"
        except asyncio.CancelledError:
            h.status = "cancelled"
            logger.info("task %s cancelled", h.task_id)
        except DomainError as exc:
            h.status, h.error = "failed", TaskError(code=exc.code.value, message=exc.message)
            logger.warning("task %s failed: %s %s", h.task_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - Isolate background task failures from the server.
            h.status, h.error = "failed", TaskError(code="E_INTERNAL", message=str(exc))
            logger.exception("task %s crashed", h.task_id)
        finally:
            h.ended_at = datetime.now(UTC)
            logger.info("task finished id=%s kind=%s status=%s", h.task_id, h.kind, h.status)

    async def wait_idle(self, timeout: float = 30.0) -> None:
        """Wait until active tasks finish."""
        pending = [h.task for h in self._tasks.values() if not h.task.done()]
        if pending:
            await asyncio.wait(pending, timeout=timeout)

    async def shutdown(self, grace_s: float = 5.0) -> None:
        self._closed = True
        for h in list(self._tasks.values()):
            if not h.task.done():
                h.task.cancel()
        await self.wait_idle(grace_s)
        logger.info("task runner shut down")


__all__ = ["TaskError", "TaskHandle", "TaskRef", "TaskRunner", "TaskStatus"]
