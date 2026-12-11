"""The table's calculator: Python over the live attributes of documents and past rolls, whose set_doc calls are the
runtime values it asks the table to change."""

from collections.abc import Mapping, Sequence

from fireside_calc import CalculationError, evaluate, json_value
from pydantic import JsonValue

from fireside_models.play import CalcEdit, CalcResult


def run_calculation(
    code: str,
    *,
    docs: Mapping[str, Mapping[str, JsonValue]] | None = None,
    rolls: Sequence[int] = (),
    reason: str = "",
) -> CalcResult:
    """Run code over docs and rolls, and report the edits its set_doc calls recorded, in the order it made them.

    docs maps references to the live attributes of documents, for the code to read. set_doc(doc, key, value) records
    one edit of the document that the reference doc names; a value of None clears the runtime value, so the frozen
    attribute shows again. An edit is only recorded here: the table validates and commits the edits once the code has
    finished. The code works on its own copy of docs and rolls, so changing them keeps nothing.
    """
    documents = dict(docs or {})
    edits: list[CalcEdit] = []

    def set_doc(doc: str, key: str, value: JsonValue) -> None:
        if not isinstance(doc, str) or doc not in documents:
            raise KeyError(f"docs has no document {doc!r}: name the document by one of the references in docs.")
        if not isinstance(key, str):
            raise TypeError(f"set_doc names the attribute with a string key, not {key!r}.")
        edits.append(CalcEdit(doc=doc, key=key, value=json_value(value, "The value of set_doc")))

    # A wrong call reads as it would for a global function: set_doc() missing 1 required positional argument.
    set_doc.__qualname__ = "set_doc"
    try:
        value = evaluate(code, {"docs": documents, "rolls": list(rolls)}, {"set_doc": set_doc})
    except CalculationError as exc:
        return CalcResult(code=code, reason=reason, error=str(exc)[:500])
    return CalcResult(code=code, reason=reason, result=value, edits=tuple(edits))


__all__ = ["run_calculation"]
