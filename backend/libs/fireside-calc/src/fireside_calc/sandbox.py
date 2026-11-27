"""Deterministic, resource-bounded Python calculations over read-only JSON inputs.

Code runs in Monty, a sandboxed Python interpreter, on a pool of worker processes that the whole process
shares; the pool starts on first use and stops at exit. A calculation may define local variables and
functions. It may not import modules, use dunder names or attributes, reach the host (unknown names, files and
printing all need it) or change its inputs, and it is limited in time, memory and recursion depth. Its value
is the final expression, or the variable ``result`` when that expression is None, and must be JSON.
"""

from __future__ import annotations

import ast
import atexit
import json
import keyword
import threading
from collections.abc import Mapping
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue, TypeAdapter

if TYPE_CHECKING:
    from pydantic_monty import Monty

#: The longest code a calculation accepts, in characters.
MAX_CODE_CHARS: Final = 16384

_POOL: Monty | None = None
_LOCK = threading.Lock()


class CalculationError(ValueError):
    """The code was rejected or failed, or its value is not JSON. The message says why."""


class ReadOnlyInputError(CalculationError):
    """The code assigned to, deleted or changed one of its inputs."""


def _pool() -> Monty:
    from pydantic_monty import Monty

    global _POOL
    with _LOCK:
        if _POOL is None:
            _POOL = Monty(min_processes=1, max_processes=2, request_timeout=15)
            _POOL.__enter__()
            atexit.register(_POOL.__exit__, None, None, None)
        return _POOL


def _read_only(names: Mapping[str, object]) -> ReadOnlyInputError:
    return ReadOnlyInputError(f"The inputs {', '.join(names)} are read-only.")


def _validate_code(tree: ast.Module, names: Mapping[str, object]) -> None:
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Import, ast.ImportFrom))
            or isinstance(node, ast.Name)
            and node.id.startswith("__")
            or isinstance(node, ast.Attribute)
            and node.attr.startswith("__")
        ):
            raise CalculationError("The calculator accepts deterministic expressions and local variables.")
        if isinstance(node, ast.Name) and node.id in names and isinstance(node.ctx, ast.Store | ast.Del):
            raise _read_only(names)


def _snapshot_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def evaluate(code: str, inputs: Mapping[str, object] | None = None) -> JsonValue:
    """Run code with each input bound to a global of the same name and return its JSON value.

    Raise CalculationError when the code is rejected, fails, exceeds a limit or produces a value that is not
    JSON, and its subclass ReadOnlyInputError when the code changes an input. Input names must be identifiers
    that do not start with two underscores, and input values must be JSON.
    """
    from pydantic_monty import ResourceLimits

    inputs = dict(inputs or {})
    if not all(name.isidentifier() and not keyword.iskeyword(name) and not name.startswith("__") for name in inputs):
        raise ValueError(f"Input names must be identifiers without a leading double underscore: {list(inputs)}")
    try:
        if not code.strip() or len(code) > MAX_CODE_CHARS:
            raise CalculationError(f"Supply a calculation of at most {MAX_CODE_CHARS} characters.")
        _validate_code(ast.parse(code), inputs)
        original = _snapshot_json(inputs)
        limits = ResourceLimits(
            max_feed_duration_secs=3.0,
            max_turn_duration_secs=3.0,
            max_memory=32 * 1024 * 1024,
            max_suspensions=0,
            max_recursion_depth=100,
        )
        snapshots = ", ".join(f"{name!r}: {name}" for name in inputs)
        with _pool().checkout(limits=limits) as session:
            # Keep the original object references so aliases and functions cannot silently edit inputs.
            session.feed_run(f"__snapshots = {{{snapshots}}}", inputs=inputs)
            result = session.feed_run(code)
            try:
                changed = _snapshot_json(session.feed_run("__snapshots")) != original
            except (TypeError, ValueError):
                changed = True
            if changed:
                raise _read_only(inputs)
            if result is None:
                result = session.feed_run("result")
        return TypeAdapter(JsonValue).validate_python(result)
    except CalculationError:
        raise
    except Exception as exc:
        raise CalculationError(str(exc)) from exc
