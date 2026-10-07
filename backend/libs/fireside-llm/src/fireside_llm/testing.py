"""测试提供方的全局控制句柄（02-llm.md §4.8；仅测试 / demo 进程使用）。

``TestProviderControl`` 的方法都是类方法，作用于进程级状态：

- ``forbid_all_calls()``：网关任何模型调用立即抛 ``AssertionError``（零调用断言）；``allow_all()`` 解除；
- ``fail_on_call(*n, code=...)`` / ``fail_always(code=...)``：第 n 次（从 1 起，按适配器调用计，含修复调用）失败；
  ``code`` ∈ ``unavailable``（缺省）| ``rejected`` | ``transient``（可重试）| ``content_policy``；
- ``invalid_output_on_call(*n)``：第 n 次返回不合 schema 的文本（AC-LLM-04）；
- ``cancel_on_call(*n)``：第 n 次抛 ``DomainError(E_CANCELLED)``（模拟取消）；
- ``latency(ms)`` / ``latency_ms(ms)``：每次调用前真实 sleep；
- ``load_replay(path)`` / ``clear_replay()``：回放模式；
- ``register_responder(purpose, fn)``：某个用途的离线应答器（拥有该用途请求格式的包在组合根里登记，
  llm 不认识各用途的提示词协议）；``reset()`` 不清除应答器；
- ``reset()``：全部复位（含调用计数与历史）。
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from fireside_kernel.ids import RunId, SeatId

from fireside_llm.types import Message

logger = logging.getLogger(__name__)

FORBIDDEN_MESSAGE = "LLM call forbidden in this test"

#: 离线应答器：(消息, 种子) → 模型输出文本。种子是消息全文的哈希，同样的输入总得到同样的输出。
OfflineResponder = Callable[[Sequence[Message], int], str]


@dataclass
class _State:
    forbid: bool = False
    calls: int = 0
    fail_on: dict[int, str] = field(default_factory=dict)
    fail_always: str | None = None
    invalid_on: set[int] = field(default_factory=set)
    cancel_on: set[int] = field(default_factory=set)
    latency_ms: int = 0
    replay: dict[tuple[str, str, int], Any] = field(default_factory=dict)
    replay_counters: dict[tuple[str, str, str], int] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    embed_calls: int = 0


class TestProviderControl:
    __test__ = False  # pytest 不要收集

    _lock = threading.RLock()
    _state = _State()
    _responders: ClassVar[dict[str, OfflineResponder]] = {}

    # ------------------------------------------------------------ 零调用
    @classmethod
    def forbid_all_calls(cls) -> None:
        with cls._lock:
            cls._state.forbid = True
        logger.info("test provider: all model calls forbidden")

    @classmethod
    def allow_all(cls) -> None:
        with cls._lock:
            cls._state.forbid = False
        logger.info("test provider: model calls allowed")

    @classmethod
    def is_forbidden(cls) -> bool:
        return cls._state.forbid

    @classmethod
    def check_allowed(cls) -> None:
        if cls._state.forbid:
            logger.error("model call attempted while forbidden")
            raise AssertionError(FORBIDDEN_MESSAGE)

    @classmethod
    @contextmanager
    def forbidden(cls) -> Generator[None]:
        prev = cls._state.forbid
        cls.forbid_all_calls()
        try:
            yield
        finally:
            with cls._lock:
                cls._state.forbid = prev

    # ------------------------------------------------------------ 故障注入
    @classmethod
    def fail_on_call(cls, *ns: int, code: str = "unavailable") -> None:
        with cls._lock:
            for n in ns:
                cls._state.fail_on[n] = code
        logger.info("test provider: fail on call(s) %s with %s", ns, code)

    @classmethod
    def fail_always(cls, code: str = "unavailable") -> None:
        with cls._lock:
            cls._state.fail_always = code
        logger.info("test provider: fail always with %s", code)

    @classmethod
    def invalid_output_on_call(cls, *ns: int) -> None:
        with cls._lock:
            cls._state.invalid_on.update(ns)
        logger.info("test provider: invalid output on call(s) %s", ns)

    @classmethod
    def cancel_on_call(cls, *ns: int) -> None:
        with cls._lock:
            cls._state.cancel_on.update(ns)

    @classmethod
    def latency(cls, ms: int) -> None:
        with cls._lock:
            cls._state.latency_ms = max(0, ms)

    latency_ms = latency

    # ------------------------------------------------------------ 回放
    @classmethod
    def load_replay(cls, path: str | Path) -> int:
        """加载预录 run：``{"calls": [{"purpose", "seat_id", "index", "output"}]}`` 或同结构的列表。"""
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = raw.get("calls", []) if isinstance(raw, dict) else raw
        table: dict[tuple[str, str, int], Any] = {}
        auto: dict[tuple[str, str], int] = {}
        for e in entries:
            purpose = str(e["purpose"])
            seat = str(e.get("seat_id") or "")
            idx = e.get("index")
            if idx is None:
                idx = auto.get((purpose, seat), 0)
            auto[(purpose, seat)] = int(idx) + 1
            table[(purpose, seat, int(idx))] = e.get("output")
        with cls._lock:
            cls._state.replay = table
            cls._state.replay_counters = {}
        logger.info("test provider: replay loaded from %s (%d entries)", path, len(table))
        return len(table)

    @classmethod
    def clear_replay(cls) -> None:
        with cls._lock:
            cls._state.replay = {}
            cls._state.replay_counters = {}

    @classmethod
    def replay_lookup(cls, purpose: str, seat_id: SeatId | None, run_id: RunId | None) -> tuple[bool, Any]:
        with cls._lock:
            if not cls._state.replay:
                return False, None
            ckey = (run_id or "", purpose, seat_id or "")
            idx = cls._state.replay_counters.get(ckey, 0)
            cls._state.replay_counters[ckey] = idx + 1
            key = (purpose, seat_id or "", idx)
            if key in cls._state.replay:
                return True, cls._state.replay[key]
        logger.debug("replay miss for %s; falling back to scripted output", key)
        return False, None

    # ------------------------------------------------------------ 按用途的离线应答器
    @classmethod
    def register_responder(cls, purpose: str, responder: OfflineResponder) -> None:
        """登记 *purpose* 的离线应答器（覆盖同用途的旧应答器）。它是装好的离线实现，不是一次测试的状态：
        ``reset()`` 不清除；回放命中时仍以回放为准。"""
        with cls._lock:
            cls._responders[purpose] = responder
        logger.info("test provider: responder registered for %s", purpose)

    @classmethod
    def unregister_responder(cls, purpose: str) -> None:
        with cls._lock:
            cls._responders.pop(purpose, None)

    @classmethod
    def responder(cls, purpose: str) -> OfflineResponder | None:
        with cls._lock:
            return cls._responders.get(purpose)

    # ------------------------------------------------------------ 复位与观测
    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._state = _State()
        logger.debug("test provider control reset")

    @classmethod
    def call_count(cls) -> int:
        return cls._state.calls

    @classmethod
    def history(cls) -> list[dict[str, Any]]:
        with cls._lock:
            return list(cls._state.history)

    # ------------------------------------------------------------ 适配器内部使用
    @classmethod
    def _next_call(cls, info: dict[str, Any]) -> tuple[int, str | None, bool, bool, int]:
        """登记一次补全调用；返回 (序号, 故障码, 是否给非法输出, 是否取消, 延迟毫秒)。"""
        with cls._lock:
            st = cls._state
            st.calls += 1
            n = st.calls
            st.history.append({"n": n, **info})
            code = st.fail_always or st.fail_on.get(n)
            return n, code, n in st.invalid_on, n in st.cancel_on, st.latency_ms

    @classmethod
    def _next_embed(cls) -> tuple[str | None, int]:
        with cls._lock:
            cls._state.embed_calls += 1
            return cls._state.fail_always, cls._state.latency_ms
