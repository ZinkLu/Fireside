"""单进程后台任务执行器（15-server.md §4.8，D-001）。

应用层是同步代码，所以任务在线程池里执行；进度不是 runner 的职责（用例在事务内 collect 事件）。
每个任务可带 ``lock_key``（如 ``branch:<id>``）作为进程内第二道闸；第一道在用例（查库）。
"""

from __future__ import annotations

import contextvars
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed
from fireside_kernel.ids import new_task_id

logger = logging.getLogger(__name__)


@dataclass
class TaskHandle:
    task_id: str
    kind: str
    status: str = "queued"  # queued | running | succeeded | failed | cancelled
    ref_type: str | None = None
    ref_id: str | None = None
    lock_key: str | None = None
    error: dict[str, Any] | None = None
    progress: dict[str, Any] = field(default_factory=dict)
    result_ref: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    cancel: Callable[[], None] | None = None
    future: Future[Any] | None = None

    def to_resource(self) -> dict[str, Any]:
        return {
            "id": self.task_id,
            "task_id": self.task_id,
            "kind": self.kind,
            "status": self.status,
            "ref": {"type": self.ref_type, "id": self.ref_id} if self.ref_id else None,
            "progress": self.progress,
            "result_ref": self.result_ref,
            "error": self.error,
        }


class TaskRunner:
    def __init__(self, *, max_workers: int = 8) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="fireside-task")
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskHandle] = {}
        self._held: set[str] = set()
        self._closed = False

    def submit(
        self,
        kind: str,
        fn: Callable[[], Any],
        *,
        lock_key: str | None = None,
        ref_type: str | None = None,
        ref_id: str | None = None,
        cancel: Callable[[], None] | None = None,
        task_id: str | None = None,
    ) -> TaskHandle:
        if self._closed:
            raise DomainError(ErrorCode.E_INTERNAL, "服务正在关闭")
        with self._lock:
            if lock_key and lock_key in self._held:
                raise PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"lock_key": lock_key})
            if lock_key:
                self._held.add(lock_key)
            h = TaskHandle(
                task_id=task_id or new_task_id(),
                kind=kind,
                ref_type=ref_type,
                ref_id=ref_id,
                lock_key=lock_key,
                cancel=cancel,
            )
            self._tasks[h.task_id] = h
        ctx = contextvars.copy_context()
        h.future = self._pool.submit(ctx.run, self._wrap, h, fn)
        logger.info("task submitted id=%s kind=%s ref=%s lock=%s", h.task_id, kind, ref_id, lock_key)
        return h

    def _wrap(self, h: TaskHandle, fn: Callable[[], Any]) -> Any:
        h.status, h.started_at = "running", datetime.now(UTC)
        try:
            result = fn()
            status = getattr(result, "status", None)
            h.status = status if status in ("succeeded", "failed", "cancelled") else "succeeded"
            err = getattr(result, "error", None)
            if err is not None and h.status != "succeeded":
                h.error = {"code": getattr(err, "code", "E_INTERNAL"), "message": getattr(err, "message", "")}
            return result
        except DomainError as exc:
            h.status, h.error = "failed", {"code": exc.code.value, "message": exc.message}
            logger.warning("task %s failed: %s %s", h.task_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001
            h.status, h.error = "failed", {"code": "E_INTERNAL", "message": str(exc)}
            logger.exception("task %s crashed", h.task_id)
        finally:
            h.ended_at = datetime.now(UTC)
            with self._lock:
                if h.lock_key:
                    self._held.discard(h.lock_key)
            logger.info("task finished id=%s kind=%s status=%s", h.task_id, h.kind, h.status)
        return None

    def get(self, task_id: str) -> TaskHandle | None:
        with self._lock:
            return self._tasks.get(task_id)

    def find_by_ref(self, ref_id: str) -> TaskHandle | None:
        with self._lock:
            for h in reversed(list(self._tasks.values())):
                if h.ref_id == ref_id:
                    return h
        return None

    def cancel(self, task_id: str) -> TaskHandle | None:
        h = self.get(task_id)
        if h is None:
            return None
        if h.status in ("queued", "running") and h.cancel is not None:
            h.cancel()
        logger.info("task cancel requested id=%s status=%s", task_id, h.status)
        return h

    def held(self, lock_key: str) -> bool:
        with self._lock:
            return lock_key in self._held

    def wait_idle(self, timeout: float = 30.0) -> None:
        """测试与关停用：等待全部任务结束。"""
        with self._lock:
            futures = [h.future for h in self._tasks.values() if h.future]
        for f in futures:
            try:
                f.result(timeout=timeout)
            except Exception:  # noqa: BLE001
                pass

    def shutdown(self, grace_s: float = 5.0) -> None:
        self._closed = True
        with self._lock:
            handles = list(self._tasks.values())
        for h in handles:
            if h.status in ("queued", "running") and h.cancel:
                h.cancel()
        self.wait_idle(grace_s)
        self._pool.shutdown(wait=False, cancel_futures=True)
        logger.info("task runner shut down")
