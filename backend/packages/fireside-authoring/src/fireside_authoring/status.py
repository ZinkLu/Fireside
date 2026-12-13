"""Single canonical status catalog for authoring progress updates."""

from __future__ import annotations

from collections.abc import Callable

StatusCallback = Callable[[str, str, dict[str, str]], None]

STATUS_MESSAGES: dict[str, str] = {
    "reading_workspace": "Reading workspace",
    "searching_sources": "Searching sources",
    "finding_documents": "Finding documents",
    "reading_document": "Reading document",
    "reading_proposal": "Reading proposal",
    "editing_document": "Editing document",
    "creating_document": "Creating document",
    "updating_document": "Updating document",
    "organizing_directory": "Organizing directory",
    "updating_workspace": "Updating workspace",
    "reviewing_changes": "Reviewing changes",
    "discarding_changes": "Discarding changes",
    "generating_reply": "Generating reply",
    "saving_reply": "Saving reply",
}

_CODE_BY_MESSAGE: dict[str, str] = {message: code for code, message in STATUS_MESSAGES.items()}


def status_message(code: str) -> str:
    """Return the canonical English fallback message for a status code."""
    return STATUS_MESSAGES[code]


def emit_status(
    callback: StatusCallback | None,
    code: str,
    args: dict[str, str] | None = None,
) -> None:
    """Emit a structured (message, code, args) authoring progress update."""
    if callback is not None:
        callback(STATUS_MESSAGES[code], code, dict(args) if args else {})


def tool_status_adapter(callback: StatusCallback | None) -> Callable[[str], None] | None:
    """Adapt ToolHost's string status hook to structured (message, code, args) updates."""
    if callback is None:
        return None

    def _forward(message: str) -> None:
        callback(message, _CODE_BY_MESSAGE.get(message, ""), {})

    return _forward


__all__ = [
    "STATUS_MESSAGES",
    "StatusCallback",
    "emit_status",
    "status_message",
    "tool_status_adapter",
]
