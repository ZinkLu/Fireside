"""Offline provider controls and deterministic replay."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from fireside.models.ids import GameId, SeatId
from fireside.models.llm import DecisionRequest, Message

logger = logging.getLogger(__name__)

FORBIDDEN_MESSAGE = "LLM call forbidden in this test"

#: The deterministic responder receives messages and a seed derived from their full text.
OfflineResponder = Callable[[Sequence[Message], int], str]

#: An offline decision responder receives the decision request and returns the provider's raw answer body, which is
#: validated exactly like an HTTP response. It may raise a provider failure to simulate one.
DecisionResponder = Callable[[DecisionRequest], Any]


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


class TestProviderControl:
    __test__ = False  # Exclude this utility from pytest collection.

    _lock = threading.RLock()
    _state = _State()
    _responders: ClassVar[dict[str, OfflineResponder]] = {}
    _decision_responders: ClassVar[dict[str, DecisionResponder]] = {}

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

    @classmethod
    def load_replay(cls, path: str | Path) -> int:
        """Register a deterministic response sequence."""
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
    def replay_lookup(cls, purpose: str, seat_id: SeatId | None, game_id: GameId | None) -> tuple[bool, Any]:
        with cls._lock:
            if not cls._state.replay:
                return False, None
            ckey = (game_id or "", purpose, seat_id or "")
            idx = cls._state.replay_counters.get(ckey, 0)
            cls._state.replay_counters[ckey] = idx + 1
            key = (purpose, seat_id or "", idx)
            if key in cls._state.replay:
                return True, cls._state.replay[key]
        logger.debug("replay miss for %s; falling back to scripted output", key)
        return False, None

    @classmethod
    def register_responder(cls, purpose: str, responder: OfflineResponder) -> None:
        """Install a responder for a specific call purpose."""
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

    @classmethod
    def register_decision_responder(cls, purpose: str, responder: DecisionResponder) -> None:
        """Answer this purpose's offline decision requests; without one, each question gets its first option."""
        with cls._lock:
            cls._decision_responders[purpose] = responder

    @classmethod
    def decision_responder(cls, purpose: str) -> DecisionResponder | None:
        with cls._lock:
            return cls._decision_responders.get(purpose)

    @classmethod
    def reset(cls, *, clear_responders: bool = False) -> None:
        with cls._lock:
            cls._state = _State()
            # Nothing reinstalls decision responders, so a reset always drops them rather than leak one across tests.
            cls._decision_responders.clear()
            if clear_responders:
                cls._responders.clear()
        logger.debug("test provider control reset")

    @classmethod
    def call_count(cls) -> int:
        return cls._state.calls

    @classmethod
    def history(cls) -> list[dict[str, Any]]:
        with cls._lock:
            return list(cls._state.history)

    @classmethod
    def current_latency_ms(cls) -> int:
        with cls._lock:
            return cls._state.latency_ms

    @classmethod
    def _next_call(cls, info: dict[str, Any]) -> tuple[int, str | None, bool, bool, int]:
        """Advance the injected call counter."""
        with cls._lock:
            st = cls._state
            st.calls += 1
            n = st.calls
            st.history.append({"n": n, **info})
            code = st.fail_always or st.fail_on.get(n)
            return n, code, n in st.invalid_on, n in st.cancel_on, st.latency_ms
