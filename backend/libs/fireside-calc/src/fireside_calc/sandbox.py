"""Resource-bounded Python calculations over JSON inputs, run in the Monty sandbox.

Code runs in Monty, a sandboxed Python interpreter written in Rust, on a pool of worker processes that the whole
process shares; the pool starts on first use and stops at exit. Monty isolates the code by itself. A calculation may
not call the host at all, so anything that needs it fails: files, the environment, sleeping and undefined names
alike. Monty offers no reflection through dunder attributes either. The pure modules it bundles, such as math, json,
re, itertools, collections and datetime, import normally. Each calculation is limited in time, memory and recursion
depth, and its printed output is discarded.

Each input is bound to a global of the same name, and the code may change it in place: the evaluation returns every
input as the code left it, next to the value, for the caller to compare with what it passed. Rebinding an input's
name changes only that name. An object that appears at several places in the inputs is one object in the sandbox,
so a change through one place shows at all of them. Monty's parser does not support del statements yet, so deleting
an item, del x[k], runs as x.pop(k).

The value is the final expression, or the variable result when the code ends with a statement or the final
expression is None; it is None when the code sets no result. The value and the inputs must stay JSON.
"""

from __future__ import annotations

import ast
import atexit
import json
import keyword
import threading
from collections.abc import Mapping
from typing import TYPE_CHECKING, Final, NamedTuple, override

from pydantic import JsonValue, TypeAdapter

if TYPE_CHECKING:
    from pydantic_monty import Monty, MontyError

#: The longest code a calculation accepts, in characters.
MAX_CODE_CHARS: Final = 16384
#: The most a calculation may print, in bytes. Printed output is discarded; printing more is a MemoryError.
MAX_PRINTED_BYTES: Final = 64 * 1024

#: The global that keeps the inputs as they were bound, so that rebinding a name cannot hide a change made in place.
_INPUTS: Final = "__calc_inputs"
_JSON: Final = TypeAdapter(JsonValue)
_POOL: Monty | None = None
_LOCK = threading.Lock()


class CalculationError(ValueError):
    """The code failed or exceeded a limit, or its value or an input is not JSON. The message says why."""


class Evaluation(NamedTuple):
    """What a calculation produced: its value, and each input as the code left it."""

    value: JsonValue
    inputs: dict[str, JsonValue]


def _pool() -> Monty:
    from pydantic_monty import Monty

    global _POOL
    with _LOCK:
        if _POOL is None:
            _POOL = Monty(min_processes=1, max_processes=2, request_timeout=15)
            _POOL.__enter__()
            atexit.register(_POOL.__exit__, None, None, None)
        return _POOL


class _ItemDeletions(ast.NodeTransformer):
    """Turn a del statement whose targets are all items into one pop call per target, in the same order."""

    @override
    def visit_Delete(self, node: ast.Delete) -> ast.stmt | list[ast.stmt]:
        targets = [
            t
            for target in node.targets
            for t in (target.elts if isinstance(target, ast.Tuple | ast.List) else [target])
        ]
        items = [t for t in targets if isinstance(t, ast.Subscript) and not isinstance(t.slice, ast.Slice)]
        if len(items) < len(targets):
            return node
        pops = [ast.Expr(ast.Call(ast.Attribute(t.value, "pop", ast.Load()), [t.slice], [])) for t in items]
        return [ast.copy_location(pop, node) for pop in pops]


def _pop_deleted_items(code: str) -> str:
    """Rewrite deletions of items as pop calls. Code that does not parse, or that deletes a name, an attribute or a
    slice, is left for Monty to report."""
    if "del" not in code:
        return code
    try:
        tree = ast.parse(code)
        if not any(isinstance(node, ast.Delete) for node in ast.walk(tree)):
            return code
        ends_with_del = isinstance(tree.body[-1], ast.Delete)
        tree = _ItemDeletions().visit(tree)
        if ends_with_del:
            # A del statement has no value, so the rewritten code still ends without one.
            tree.body.append(ast.Expr(ast.Constant(None)))
        return ast.unparse(ast.fix_missing_locations(tree))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return code


def _input_name(name: str) -> bool:
    return name.isidentifier() and not keyword.iskeyword(name) and not name.startswith("__")


def _describe(exc: MontyError) -> str:
    """A Monty error the way Python reports it: its type and message, and the line of a syntax error."""
    from pydantic_monty import MontySyntaxError

    if isinstance(exc, MontySyntaxError):
        frames = exc.traceback()
        return exc.display("type-msg") + (f" (line {frames[-1].line})" if frames else "")
    return str(exc)


def _json(value: object, subject: str) -> JsonValue:
    try:
        checked = _JSON.validate_python(value)
        # JSON text must be able to hold it too, which an integer of more than 4300 digits fails.
        json.dumps(checked)
    except ValueError as exc:
        raise CalculationError(f"{subject} must be JSON. {exc}") from exc
    return checked


def evaluate(code: str, inputs: Mapping[str, object] | None = None) -> Evaluation:
    """Run code with each input bound to a global of the same name; return its value and the inputs as it left them.

    Raise CalculationError when the code fails, exceeds a limit, or leaves a value or an input that is not JSON.
    Input names must be identifiers that do not start with two underscores, and input values must be JSON. The
    caller's own inputs never change, because the sandbox works on its copy of them.
    """
    from pydantic_monty import CollectString, MontyError, ResourceLimits

    inputs = dict(inputs or {})
    if not all(_input_name(name) for name in inputs):
        raise ValueError(f"Input names must be identifiers without a leading double underscore: {list(inputs)}")
    if not code.strip() or len(code) > MAX_CODE_CHARS:
        raise CalculationError(f"Supply a calculation of at most {MAX_CODE_CHARS} characters.")
    limits = ResourceLimits(
        max_feed_duration_secs=3.0,
        max_turn_duration_secs=3.0,
        max_memory=32 * 1024 * 1024,
        max_suspensions=0,
        max_recursion_depth=100,
    )
    # result starts as None unless it is an input. The inputs are bound again under _INPUTS: Monty binds each object
    # once wherever it appears, so that name keeps the very objects the code changes.
    bound = {"result": None, **inputs, _INPUTS: inputs}
    try:
        with _pool().checkout(limits=limits) as session:
            printed = CollectString(max_bytes=MAX_PRINTED_BYTES)
            value = session.feed_run(_pop_deleted_items(code), inputs=bound, print_callback=printed)
            if value is None:
                after, value = session.feed_run(f"({_INPUTS}, result)")
            else:
                after = session.feed_run(_INPUTS)
        return Evaluation(_json(value, "The value"), {name: _json(after[name], name) for name in inputs})
    except CalculationError:
        raise
    except MontyError as exc:
        raise CalculationError(_describe(exc)) from exc
    except Exception as exc:
        raise CalculationError(str(exc)) from exc
