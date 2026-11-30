"""The table's calculator: frozen documents, game state and past rolls as read-only inputs to fireside_calc."""

from collections.abc import Mapping, Sequence
from typing import Any

from fireside_calc import CalculationError, ReadOnlyInputError, evaluate

from fireside.models.play import CalcResult

#: Game state changes are returned as edits, which the table applies after the calculation.
_READ_ONLY = (
    "docs, state and rolls are read-only inputs. To persist a change, return "
    "{'result': value, 'apply': [{'seat': name, 'key': key, 'value': value}]}. "
    "Omit 'seat' for shared game state."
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
