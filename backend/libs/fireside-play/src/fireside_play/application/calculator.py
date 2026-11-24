"""A deterministic, resource-bounded calculator for frozen documents and game state."""

from __future__ import annotations

import ast
import atexit
import json
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue, TypeAdapter

if TYPE_CHECKING:
    from pydantic_monty import Monty

MAX_CALC_CODE_CHARS = 16384
_POOL: Monty | None = None
_LOCK = threading.Lock()


@dataclass(frozen=True, kw_only=True)
class CalcResult:
    code: str
    reason: str = ""
    result: JsonValue = None
    error: str = ""


def _pool() -> Monty:
    from pydantic_monty import Monty

    global _POOL
    with _LOCK:
        if _POOL is None:
            _POOL = Monty(min_processes=1, max_processes=2, request_timeout=15)
            _POOL.__enter__()
            atexit.register(_POOL.__exit__, None, None, None)
        return _POOL


_READ_ONLY = (
    "docs, state and rolls are read-only inputs. To persist a change, return "
    "{'result': value, 'apply': [{'seat': name, 'key': key, 'value': value}]}. "
    "Omit 'seat' for shared game state."
)
_INPUT_NAMES = {"docs", "state", "rolls"}


def _validate_code(tree: ast.Module) -> None:
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Import, ast.ImportFrom))
            or isinstance(node, ast.Name)
            and node.id.startswith("__")
            or isinstance(node, ast.Attribute)
            and node.attr.startswith("__")
        ):
            raise ValueError("The calculator accepts deterministic expressions and local variables.")
        if isinstance(node, ast.Name) and node.id in _INPUT_NAMES and isinstance(node.ctx, ast.Store | ast.Del):
            raise ValueError(_READ_ONLY)


def _snapshot_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def run_calculation(
    code: str,
    *,
    docs: Mapping[str, Mapping[str, Any]] | None = None,
    state: Mapping[str, Any] | None = None,
    rolls: Sequence[int] = (),
    reason: str = "",
) -> CalcResult:
    from pydantic_monty import ResourceLimits

    try:
        if not code.strip() or len(code) > MAX_CALC_CODE_CHARS:
            raise ValueError("Supply a calculation of at most 16384 characters.")
        _validate_code(ast.parse(code))
        inputs = {"docs": dict(docs or {}), "state": dict(state or {}), "rolls": list(rolls)}
        original = _snapshot_json(inputs)
        limits = ResourceLimits(
            max_feed_duration_secs=3.0,
            max_turn_duration_secs=3.0,
            max_memory=32 * 1024 * 1024,
            max_suspensions=0,
            max_recursion_depth=100,
        )
        with _pool().checkout(limits=limits) as session:
            # Keep the original object references so aliases and functions cannot silently edit inputs.
            session.feed_run("__snapshots = {'docs': docs, 'state': state, 'rolls': rolls}", inputs=inputs)
            result = session.feed_run(code)
            try:
                changed = _snapshot_json(session.feed_run("__snapshots")) != original
            except (TypeError, ValueError):
                changed = True
            if changed:
                raise ValueError(_READ_ONLY)
            if result is None:
                result = session.feed_run("result")
        value = TypeAdapter(JsonValue).validate_python(result)
        return CalcResult(code=code, reason=reason, result=value)
    except Exception as exc:
        return CalcResult(code=code, reason=reason, error=str(exc)[:500])
