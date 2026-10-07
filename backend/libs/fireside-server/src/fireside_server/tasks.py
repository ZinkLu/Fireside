"""单进程后台任务执行器（15-server.md §4.8，D-001）：asyncio 任务。

- 每个任务是事件循环上的一个 ``asyncio.Task``，并发数由信号量限制（推演 / 导出 / 生成都在这里跑）；
- 任务有自己的上下文副本（trace_id 等随之带过去）；数据库会话按任务各自一个（``fireside_store`` 的会话上下文）；
- 可带 ``lock_key``（如 ``branch:<id>``）作为进程内第二道闸；第一道在用例（查库）；
- 取消：先调用任务自带的协作式取消回调（例如推演的 RunCoordinator），再 ``task.cancel()`` 兜底。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol

from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed
from fireside_kernel.ids import TaskId, new_task_id

logger = logging.getLogger(__name__)

TaskStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
_TERMINAL: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})


class _HasOutcome(Protocol):
    """任务结果可选地带 ``status`` / ``error``（例如推演的 Run）；有就用它决定任务终态。"""

    status: str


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
    lock_key: str | None = None
    error: TaskError | None = None
    progress: dict[str, int] = field(default_factory=dict)  # 计数型进度（done / total …）
    result_ref: str | None = None
    result: object | None = None  # 任务的产物（例如折叠的结果），由任务自己写入
    started_at: datetime | None = None
    ended_at: datetime | None = None
    cancel: Callable[[], object] | None = None  # 协作式取消回调（返回值不用）
    task: asyncio.Task[None] | None = None

    @property
    def ref_id(self) -> str | None:
        return self.ref.id if self.ref else None


class TaskRunner:
    def __init__(self, *, max_concurrency: int = 8) -> None:
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        self._tasks: dict[str, TaskHandle] = {}
        self._held: set[str] = set()
        self._closed = False

    def submit(
        self,
        kind: str,
        fn: Callable[[], Awaitable[object]],
        *,
        lock_key: str | None = None,
        ref_type: str | None = None,
        ref_id: str | None = None,
        cancel: Callable[[], object] | None = None,
        task_id: TaskId | None = None,
    ) -> TaskHandle:
        """登记并启动一个后台任务（必须在事件循环里调用）。"""
        if self._closed:
            raise DomainError(ErrorCode.E_INTERNAL, "服务正在关闭")
        if lock_key and lock_key in self._held:
            raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"lock_key": lock_key})
        if lock_key:
            self._held.add(lock_key)
        h = TaskHandle(
            task_id=task_id or new_task_id(),
            kind=kind,
            ref=TaskRef(type=ref_type or kind, id=ref_id) if ref_id else None,
            lock_key=lock_key,
            cancel=cancel,
        )
        self._tasks[h.task_id] = h
        h.task = asyncio.get_running_loop().create_task(self._wrap(h, fn), name=f"fireside-{kind}-{h.task_id}")
        logger.info("task submitted id=%s kind=%s ref=%s lock=%s", h.task_id, kind, ref_id, lock_key)
        return h

    async def _wrap(self, h: TaskHandle, fn: Callable[[], Awaitable[object]]) -> None:
        try:
            async with self._sem:
                h.status, h.started_at = "running", datetime.now(UTC)
                result = await fn()
            status = getattr(result, "status", None)
            h.status = status if status in _TERMINAL else "succeeded"  # type: ignore[assignment]
            err = getattr(result, "error", None)
            if err is not None and h.status != "succeeded":
                h.error = TaskError(
                    code=str(getattr(err, "code", "E_INTERNAL")), message=str(getattr(err, "message", ""))
                )
        except asyncio.CancelledError:
            h.status = "cancelled"
            logger.info("task %s cancelled", h.task_id)
        except DomainError as exc:
            h.status, h.error = "failed", TaskError(code=exc.code.value, message=exc.message)
            logger.warning("task %s failed: %s %s", h.task_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - 任务异常不能拖垮服务
            h.status, h.error = "failed", TaskError(code="E_INTERNAL", message=str(exc))
            logger.exception("task %s crashed", h.task_id)
        finally:
            h.ended_at = datetime.now(UTC)
            if h.lock_key:
                self._held.discard(h.lock_key)
            logger.info("task finished id=%s kind=%s status=%s", h.task_id, h.kind, h.status)

    def get(self, task_id: TaskId) -> TaskHandle | None:
        return self._tasks.get(task_id)

    def find_by_ref(self, ref_id: str) -> TaskHandle | None:
        for h in reversed(list(self._tasks.values())):
            if h.ref_id == ref_id:
                return h
        return None

    def cancel(self, task_id: TaskId) -> TaskHandle | None:
        h = self.get(task_id)
        if h is None:
            return None
        if h.status in ("queued", "running"):
            if h.cancel is not None:
                h.cancel()  # 协作式取消（用例自己回滚）
            elif h.task is not None:
                h.task.cancel()
        logger.info("task cancel requested id=%s status=%s", task_id, h.status)
        return h

    def held(self, lock_key: str) -> bool:
        return lock_key in self._held

    async def wait_idle(self, timeout: float = 30.0) -> None:
        """测试与关停用：等待全部任务结束。"""
        pending = [h.task for h in self._tasks.values() if h.task is not None and not h.task.done()]
        if pending:
            await asyncio.wait(pending, timeout=timeout)

    async def shutdown(self, grace_s: float = 5.0) -> None:
        self._closed = True
        for h in list(self._tasks.values()):
            if h.status in ("queued", "running") and h.cancel:
                h.cancel()
        await self.wait_idle(grace_s)
        for h in self._tasks.values():
            if h.task is not None and not h.task.done():
                h.task.cancel()
        logger.info("task runner shut down")


__all__ = ["TaskError", "TaskHandle", "TaskRef", "TaskRunner", "TaskStatus"]
