"""Translate storage exceptions into domain errors."""

from __future__ import annotations

import logging
import re

from fireside_kernel.errors import DomainError, ErrorCode
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

logger = logging.getLogger(__name__)

_ERR_RE = re.compile(r"ERR:(E_[A-Z_]+):(\w+)")

#: Match specific UNIQUE column combinations before general conflicts.
UNIQUE_MAP: tuple[tuple[str, ErrorCode, str], ...] = (
    ("game_events.game_id, game_events.seq", ErrorCode.E_INTERNAL, "Event sequence conflict"),
)

_TRIGGER_TEXT: dict[ErrorCode, str] = {
    ErrorCode.E_IMMUTABLE: "This record is immutable",
}


def translate_db_error(exc: BaseException) -> DomainError:
    """Return a public error without exposing SQL parameters."""
    raw = exc.orig if isinstance(exc, DBAPIError) and exc.orig is not None else exc
    msg = str(raw)
    m = _ERR_RE.search(msg)
    if m:
        code = ErrorCode(m.group(1))
        return DomainError(
            code, _TRIGGER_TEXT.get(code, "Record violates a database constraint"), {"table": m.group(2)}
        )
    if "UNIQUE constraint failed" in msg:
        logger.info("db unique conflict: %s", msg)
        for needle, code, text in UNIQUE_MAP:
            if needle in msg:
                return DomainError(code, text)
        return DomainError(ErrorCode.E_VALIDATION, "Duplicate record")
    if "FOREIGN KEY constraint failed" in msg:
        logger.info("db foreign key conflict: %s", msg)
        return DomainError(ErrorCode.E_VALIDATION, "Referenced object does not exist")
    if "CHECK constraint failed" in msg or "NOT NULL constraint failed" in msg:
        logger.info("db constraint conflict: %s", msg)
        return DomainError(ErrorCode.E_VALIDATION, "Invalid data")
    if "database is locked" in msg:
        return DomainError(ErrorCode.E_INTERNAL, "Database is busy")
    if "readonly" in msg or "attempt to write" in msg:
        return DomainError(ErrorCode.E_INTERNAL, "Cannot write in a read-only transaction")
    logger.warning("db error: %s", msg)
    return DomainError(ErrorCode.E_INTERNAL, "Database error")


def is_db_error(exc: BaseException) -> bool:
    return isinstance(exc, SQLAlchemyError)


__all__ = ["UNIQUE_MAP", "is_db_error", "translate_db_error"]
