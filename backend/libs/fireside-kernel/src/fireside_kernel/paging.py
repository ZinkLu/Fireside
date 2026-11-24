"""Opaque cursors and keyset pagination."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Generic, TypeVar

from fireside_kernel.errors import ValidationError

T = TypeVar("T")


@dataclass(frozen=True, kw_only=True)
class Page(Generic[T]):
    items: tuple[T, ...] = ()
    next_cursor: str | None = None


def encode_cursor(last_id: str) -> str:
    return base64.urlsafe_b64encode(last_id.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None, expected_prefix: str | None = None) -> str | None:
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        value = base64.urlsafe_b64decode(cursor + pad).decode("utf-8")
    except Exception as exc:  # noqa: BLE001
        raise ValidationError("Invalid cursor", {"cursor": cursor}) from exc
    if expected_prefix and not value.startswith(expected_prefix + "_"):
        raise ValidationError("Cursor resource type mismatch", {"cursor": cursor, "expected_prefix": expected_prefix})
    return value


def paginate(items: list[T], limit: int, id_of) -> Page[T]:  # type: ignore[no-untyped-def]
    """Return a page and the cursor for subsequent records."""
    if len(items) > limit:
        page = items[:limit]
        return Page(items=tuple(page), next_cursor=encode_cursor(id_of(page[-1])))
    return Page(items=tuple(items), next_cursor=None)
