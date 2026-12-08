"""The table's calculator: Python over live document attributes, shared state and past rolls, which reports the
runtime values the code changed in place."""

import json
from collections.abc import Mapping, Sequence

from fireside_calc import CalculationError, evaluate
from fireside_kernel.errors import ValidationError
from pydantic import JsonValue

from fireside.models.play import CalcEdit, CalcResult


def _canonical(value: JsonValue) -> str:
    # JSON text tells 1, 1.0 and true apart and ignores key order, unlike ==.
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _edits(doc: str | None, before: Mapping[str, JsonValue], after: Mapping[str, JsonValue]) -> list[CalcEdit]:
    """Each key whose value changed, with its new value; a removed key clears its value, as None does."""
    changed = [
        CalcEdit(doc=doc, key=key, value=value)
        for key, value in after.items()
        if key not in before or _canonical(value) != _canonical(before[key])
    ]
    return changed + [CalcEdit(doc=doc, key=key) for key in before if key not in after]


def _documents(before: Mapping[str, object], after: JsonValue) -> dict[str, JsonValue]:
    """docs as the code left it, which must name exactly the documents it started with."""
    if not isinstance(after, dict):
        raise ValidationError("docs must stay a dict of documents.")
    if added := [ref for ref in after if ref not in before]:
        raise ValidationError(
            f"docs has no document {added[0]!r}: a calculation changes only the attributes of existing module "
            "documents. Keep any other value in state."
        )
    if removed := [ref for ref in before if ref not in after]:
        raise ValidationError(
            f"A calculation cannot remove docs[{removed[0]!r}]. Clear one of its attributes instead, with "
            f"del docs[{removed[0]!r}][key]."
        )
    return after


def _changed(
    refs: Sequence[str], original: Mapping[str, JsonValue], after: Mapping[str, JsonValue]
) -> dict[str, JsonValue] | None:
    """The attributes a document ended with, or None when the code left them as they were. The code may change them
    through any of the document's references, as long as all of them end with the same attributes."""
    unchanged = _canonical(dict(original))
    versions: dict[str, tuple[str, dict[str, JsonValue]]] = {}
    for ref in refs:
        attributes = after[ref]
        if not isinstance(attributes, dict):
            raise ValidationError(
                f"docs[{ref!r}] must stay a dict of attributes. Change one with docs[{ref!r}][key] = value."
            )
        if (text := _canonical(attributes)) != unchanged:
            versions.setdefault(text, (ref, attributes))
    if len(versions) > 1:
        (first, _), (second, _) = list(versions.values())[:2]
        raise ValidationError(
            f"docs[{first!r}] and docs[{second!r}] are one document but ended with different attributes. "
            "Change it through one reference."
        )
    return next((attributes for _, attributes in versions.values()), None)


def _document_edits(before: Mapping[str, Mapping[str, JsonValue]], after: JsonValue) -> list[CalcEdit]:
    """The attributes the code changed in each document, named by the document's first reference.

    The references that share one dict in before are one document. A calculation changes only the attributes of
    the documents it was given: it cannot add or remove a document or turn one into something other than a dict.
    """
    documents = _documents(before, after)
    shared: dict[int, list[str]] = {}
    for ref, attributes in before.items():
        shared.setdefault(id(attributes), []).append(ref)
    edits: list[CalcEdit] = []
    for refs in shared.values():
        original = before[refs[0]]
        if (attributes := _changed(refs, original, documents)) is not None:
            edits.extend(_edits(refs[0], original, attributes))
    return edits


def _state_edits(before: Mapping[str, JsonValue], after: JsonValue) -> list[CalcEdit]:
    if not isinstance(after, dict):
        raise ValidationError("state must stay a dict of shared values.")
    return _edits(None, before, after)


def run_calculation(
    code: str,
    *,
    docs: Mapping[str, Mapping[str, JsonValue]] | None = None,
    state: Mapping[str, JsonValue] | None = None,
    rolls: Sequence[int] = (),
    reason: str = "",
) -> CalcResult:
    """Run code over docs, state and rolls, and report what it changed in docs and state as the result's edits.

    docs maps references to the live attributes of documents. References that share one dict are one document: the
    code sees one dict for them, and an edit names the document by its first reference. Deleting a key or setting it
    to None clears the runtime value. rolls is the code's own copy, so changing it keeps nothing.
    """
    documents = dict(docs or {})
    shared = dict(state or {})
    try:
        done = evaluate(code, {"docs": documents, "state": shared, "rolls": list(rolls)})
        edits = (*_document_edits(documents, done.inputs["docs"]), *_state_edits(shared, done.inputs["state"]))
    except CalculationError as exc:
        return CalcResult(code=code, reason=reason, error=str(exc)[:500])
    except ValidationError as exc:
        return CalcResult(code=code, reason=reason, error=exc.message)
    return CalcResult(code=code, reason=reason, result=done.value, edits=edits)


__all__ = ["run_calculation"]
