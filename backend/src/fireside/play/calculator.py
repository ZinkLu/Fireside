"""The table's calculator: live document attributes, shared state and past rolls as read-only inputs."""

from collections.abc import Mapping, Sequence
from typing import Any

from fireside_calc import CalculationError, ReadOnlyInputError, evaluate

from fireside.models.play import CalcResult

#: The value that persists game state changes, which the table applies after the calculation. The code is
#: top-level Python, so this is its final expression (or the value assigned to result), never a return statement.
APPLY_PATTERN = "{'result': value, 'apply': [{'doc': ref, 'key': key, 'value': value}]}"

_READ_ONLY = (
    f"docs, state and rolls are read-only inputs. To persist a change, end the code with {APPLY_PATTERN} "
    "as its final expression. Omit 'doc' for shared game state; a value of None clears the runtime value."
)


def run_calculation(
    code: str,
    *,
    docs: Mapping[str, Mapping[str, Any]] | None = None,
    state: Mapping[str, Any] | None = None,
    rolls: Sequence[int] = (),
    reason: str = "",
) -> CalcResult:
    try:
        result = evaluate(code, {"docs": dict(docs or {}), "state": dict(state or {}), "rolls": list(rolls)})
    except ReadOnlyInputError:
        return CalcResult(code=code, reason=reason, error=_READ_ONLY)
    except CalculationError as exc:
        return CalcResult(code=code, reason=reason, error=str(exc)[:500])
    return CalcResult(code=code, reason=reason, result=result)


__all__ = ["APPLY_PATTERN", "run_calculation"]
