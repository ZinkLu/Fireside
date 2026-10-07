"""``test`` 生成提供方的故障注入句柄（18-mediagen.md §4.8）。类方法，进程级状态。

``fail_on_call(*n, code=...)``、``reject_content_on_call(*n)``、``partial_on_call(n, keep)``、``latency_ms(x)``、
``cancel_on_call(*n)``、``forbid_all_calls()`` / ``allow_all()``、``reset()``。序号按 test 适配器调用计（从 1 起）。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from fireside_kernel.ids import GenerationId

logger = logging.getLogger(__name__)

FORBIDDEN_MESSAGE = "media generation call forbidden in this test"


@dataclass(frozen=True, kw_only=True)
class MediaTestCall:
    """test 适配器收到的一次调用（``history()`` 的条目）。"""

    n: int
    purpose: str
    model: str
    count: int
    job_id: GenerationId | None


@dataclass(frozen=True, kw_only=True)
class Injection:
    """这次调用要注入的故障 / 行为。"""

    n: int
    fail: str | None
    reject: bool
    keep: int | None
    cancel: bool
    latency_ms: int


@dataclass
class _State:
    forbid: bool = False
    calls: int = 0
    fail_on: dict[int, str] = field(default_factory=dict)
    reject_on: set[int] = field(default_factory=set)
    partial_on: dict[int, int] = field(default_factory=dict)
    cancel_on: set[int] = field(default_factory=set)
    latency_ms: int = 0
    history: list[MediaTestCall] = field(default_factory=list)


class MediaTestControl:
    __test__ = False

    _lock = threading.RLock()
    _state = _State()

    @classmethod
    def forbid_all_calls(cls) -> None:
        with cls._lock:
            cls._state.forbid = True
        logger.info("media test provider: all generation calls forbidden")

    @classmethod
    def allow_all(cls) -> None:
        with cls._lock:
            cls._state.forbid = False

    @classmethod
    def check_allowed(cls) -> None:
        if cls._state.forbid:
            logger.error("media generation attempted while forbidden")
            raise AssertionError(FORBIDDEN_MESSAGE)

    @classmethod
    def fail_on_call(cls, *ns: int, code: str = "unavailable") -> None:
        with cls._lock:
            for n in ns:
                cls._state.fail_on[n] = code

    @classmethod
    def reject_content_on_call(cls, *ns: int) -> None:
        with cls._lock:
            cls._state.reject_on.update(ns)

    @classmethod
    def partial_on_call(cls, n: int, keep: int) -> None:
        with cls._lock:
            cls._state.partial_on[n] = keep

    @classmethod
    def cancel_on_call(cls, *ns: int) -> None:
        with cls._lock:
            cls._state.cancel_on.update(ns)

    @classmethod
    def latency_ms(cls, ms: int) -> None:
        with cls._lock:
            cls._state.latency_ms = max(0, ms)

    latency = latency_ms

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._state = _State()

    @classmethod
    def call_count(cls) -> int:
        return cls._state.calls

    @classmethod
    def history(cls) -> list[MediaTestCall]:
        with cls._lock:
            return list(cls._state.history)

    @classmethod
    def _next_call(cls, *, purpose: str, model: str, count: int, job_id: GenerationId | None) -> Injection:
        with cls._lock:
            st = cls._state
            st.calls += 1
            n = st.calls
            st.history.append(MediaTestCall(n=n, purpose=purpose, model=model, count=count, job_id=job_id))
            return Injection(
                n=n,
                fail=st.fail_on.get(n),
                reject=n in st.reject_on,
                keep=st.partial_on.get(n),
                cancel=n in st.cancel_on,
                latency_ms=st.latency_ms,
            )
