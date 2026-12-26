"""Resource-bounded Python calculations over JSON inputs, run in the Monty sandbox.

Code runs in Monty, a sandboxed Python interpreter written in Rust, on a pool of worker processes that the whole
process shares; the pool starts on first use and stops at exit. Monty isolates the code by itself, and the code reaches
the host only through the functions its caller passes: files and the environment stay out of reach, an undefined name
is a NameError, and sleeping exceeds a sleep limit of zero. Monty offers no reflection through dunder attributes
either. The pure modules it bundles, such as math, json, re, itertools, collections and datetime, import normally.
Each calculation is limited in time, memory, recursion depth and host calls, and its printed output is discarded.

Each input is bound to a global of the same name. The code works on its own copy, so nothing it does to an input
reaches the caller. Each function is called by its name: it runs in the host on the arguments converted to Python
values, and an exception it raises fails that call inside the sandbox, where the code may catch it.

The value is the final expression, or the variable result when the code ends with a statement or the final
expression is None; it is None when the code sets no result. The value must be JSON.
"""

from __future__ import annotations

import atexit
import json
import keyword
import threading
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue, TypeAdapter

if TYPE_CHECKING:
    from pydantic_monty import Monty, MontyError

#: The longest code a calculation accepts, in characters.
MAX_CODE_CHARS: Final = 16384
#: The most a calculation may print, in bytes. Printed output is discarded; printing more is a MemoryError.
MAX_PRINTED_BYTES: Final = 64 * 1024
#: The most host calls a calculation may make: calls of its functions and lookups of undefined names alike.
MAX_HOST_CALLS: Final = 1000

_JSON: Final = TypeAdapter(JsonValue)
_POOL: Monty | None = None
_LOCK = threading.Lock()


class CalculationError(ValueError):
    """The code failed or exceeded a limit, or a value is not JSON. The message says why."""


def _pool() -> Monty:
    from pydantic_monty import Monty

    global _POOL
    with _LOCK:
        if _POOL is None:
            _POOL = Monty(min_processes=1, max_processes=2, request_timeout=15)
            _POOL.__enter__()
            atexit.register(_POOL.__exit__, None, None, None)
        return _POOL


def _global_name(name: str) -> bool:
    return name.isidentifier() and not keyword.iskeyword(name) and not name.startswith("__")


def _describe(exc: MontyError) -> str:
    """A Monty error the way Python reports it: its type and message, and the line of a syntax error."""
    from pydantic_monty import MontySyntaxError

    if isinstance(exc, MontySyntaxError):
        frames = exc.traceback()
        return exc.display("type-msg") + (f" (line {frames[-1].line})" if frames else "")
    return str(exc)


def json_value(value: object, subject: str) -> JsonValue:
    """The value as JSON, or a CalculationError that names subject and says why it is not JSON."""
    try:
        checked = _JSON.validate_python(value)
        # JSON text must be able to hold it too, which an integer of more than 4300 digits fails.
        json.dumps(checked)
    except ValueError as exc:
        raise CalculationError(f"{subject} must be JSON. {exc}") from exc
    return checked


def _result_lists(value: object) -> object:
    """Normalize returned tuples only. Host function arguments still use strict JSON validation."""
    if isinstance(value, (tuple, list)):
        return [_result_lists(item) for item in value]
    if isinstance(value, dict):
        return {key: _result_lists(item) for key, item in value.items()}
    return value


def evaluate(
    code: str,
    inputs: Mapping[str, object] | None = None,
    functions: Mapping[str, Callable[..., object]] | None = None,
    *,
    setup: str = "",
) -> JsonValue:
    """Run code with each input bound to a global of the same name and each function callable by its name, and return
    its value. Optional setup defines local functions in a separate feed so line numbers and the
    code length limit apply to the caller's code alone.

    Raise CalculationError when the code fails, exceeds a limit, or leaves a value that is not JSON. Input and function
    names must be identifiers that do not start with two underscores, and input values must be JSON.
    """
    from pydantic_monty import CollectString, MontyError, ResourceLimits

    inputs = dict(inputs or {})
    functions = dict(functions or {})
    names = [*inputs, *functions]
    if not all(_global_name(name) for name in names):
        raise ValueError(f"Input and function names must be identifiers without a leading double underscore: {names}")
    if not code.strip() or len(code) > MAX_CODE_CHARS:
        raise CalculationError(f"Supply a calculation of at most {MAX_CODE_CHARS} characters.")
    limits = ResourceLimits(
        max_feed_duration_secs=3.0,
        max_turn_duration_secs=3.0,
        max_memory=32 * 1024 * 1024,
        max_suspensions=MAX_HOST_CALLS,
        max_recursion_depth=100,
        max_total_sleep_secs=0,
    )
    try:
        with _pool().checkout(limits=limits) as session:
            printed = CollectString(max_bytes=MAX_PRINTED_BYTES)
            # result starts as None unless it is an input.
            if setup:
                session.feed_run(setup)
            value = session.feed_run(
                code, inputs={"result": None, **inputs}, external_lookup=functions, print_callback=printed
            )
            if value is None:
                value = session.feed_run("result")
        return json_value(_result_lists(value), "The value")
    except CalculationError:
        raise
    except MontyError as exc:
        raise CalculationError(_describe(exc)) from exc
    except Exception as exc:
        raise CalculationError(str(exc)) from exc
