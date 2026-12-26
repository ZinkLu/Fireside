"""The table's calculator: Python over the live attributes of documents and past rolls, whose set_doc calls are the
runtime values it asks the table to change."""

from collections.abc import Mapping, Sequence

from fireside_calc import CalculationError, evaluate, json_value
from fireside_dice import DiceError, parse_formula
from pydantic import JsonValue

from fireside_models.play import CalcEdit, CalcResult, RollOutcome
from fireside_models.rule import RuleSnapshot
from fireside_models.world import Entity
from fireside_play.live import checked_attribute

# Monty copies host inputs. Apply the recorded value inside the sandbox so all aliases see it.
_SET_DOC = """
def set_doc(doc, key, value):
    field, present, saved = _record(doc, key, value)
    if present:
        docs[doc][field] = saved
    else:
        docs[doc].pop(field, None)
"""


def _kept(roll: RollOutcome) -> list[int] | None:
    """Replay the selectors on recorded faces. Older events may lack a complete pool."""
    try:
        terms = parse_formula(roll.formula)
    except DiceError:
        return None
    if sum(t.count for t in terms if t.sides) != len(roll.dice):
        return None
    kept: list[int] = []
    start = 0
    for term in terms:
        if term.sides:
            kept.extend(term.select(roll.dice[start : start + term.count]))
            start += term.count
    return kept


def run_calculation(
    code: str,
    *,
    docs: Mapping[str, Mapping[str, JsonValue]] | None = None,
    refs: Mapping[str, Entity] | None = None,
    snapshot: RuleSnapshot | None = None,
    rolls: Sequence[int] = (),
    roll_details: Sequence[RollOutcome] = (),
    reason: str = "",
) -> CalcResult:
    """Run code over docs and rolls, and report the edits its set_doc calls recorded, in the order it made them.

    docs maps references to the live attributes of documents, for the code to read. set_doc(doc, key, value) records
    one edit of the document that the reference doc names; a value of None clears the runtime value, so the frozen
    attribute shows again. Reads see local edits immediately. The table validates and commits once the code has
    finished. The code works on its own copy of docs and rolls, so changing them keeps nothing.
    """
    documents = dict(docs or {})
    edits: list[CalcEdit] = []

    def record(doc: str, key: str, value: JsonValue) -> tuple[str, bool, JsonValue]:
        if not isinstance(doc, str) or doc not in documents:
            raise KeyError(f"docs has no document {doc!r}: name the document by one of the references in docs.")
        if not isinstance(key, str):
            raise TypeError(f"set_doc names the attribute with a string key, not {key!r}.")
        saved = json_value(value, "The value of set_doc")
        edits.append(CalcEdit(doc=doc, key=key, value=saved))
        # Resolve spelling without validating the new value until the whole batch is ready.
        field = checked_attribute(snapshot, refs[doc], key, None) if refs else key
        frozen = refs[doc].attributes if refs else documents[doc]
        return (field, True, saved) if saved is not None else (field, field in frozen, frozen.get(field))

    try:
        details = [
            {
                "formula": r.formula,
                "total": r.value,
                "faces": list(r.dice),
                "kept": _kept(r),
                "actor": r.actor,
                "secret": r.secret,
            }
            for r in roll_details
        ]
        inputs = {"docs": documents, "rolls": list(rolls), "roll_details": details}
        value = evaluate(code, inputs, {"_record": record}, setup=_SET_DOC)
    except CalculationError as exc:
        return CalcResult(code=code, reason=reason, error=str(exc)[:500])
    return CalcResult(code=code, reason=reason, result=value, edits=tuple(edits))


__all__ = ["run_calculation"]
