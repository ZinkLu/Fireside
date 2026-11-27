"""Prefixed resource identifiers built on monotonic ULIDs."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Mapping
from typing import Final

from fireside_kernel.errors import ErrorCode, ValidationError

logger = logging.getLogger(__name__)

# Prefixes of the identifier kinds in use. The kernel owns only domain event IDs; applications register theirs.
_PREFIXES: dict[str, str] = {"dev": "DomainEvent"}
_PREFIX_FORMAT: Final = re.compile(r"^[a-z]{2,8}$")


def register_prefixes(prefixes: Mapping[str, str]) -> None:
    """Register identifier prefixes by resource kind; registering the same pair again has no effect."""
    for prefix, kind in prefixes.items():
        if not _PREFIX_FORMAT.fullmatch(prefix):
            raise ValueError(f"invalid id prefix: {prefix!r}")
        existing = _PREFIXES.setdefault(prefix, kind)
        if existing != kind:
            raise ValueError(f"id prefix {prefix!r} is already registered for {existing}")


_CROCKFORD: Final[str] = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LEN: Final[int] = 26


class _MonotonicUlid:
    """Generate sortable IDs even when multiple are requested within one millisecond."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_ms = -1
        self._last_rand = 0

    def next(self, now_ms: int | None = None) -> str:
        with self._lock:
            ms = int(time.time() * 1000) if now_ms is None else now_ms
            if ms <= self._last_ms:
                ms = self._last_ms
                self._last_rand += 1
                if self._last_rand >= (1 << 80):
                    raise RuntimeError("ULID random component overflow within one millisecond")
            else:
                self._last_ms = ms
                self._last_rand = int.from_bytes(os.urandom(10), "big") >> 1  # Reserve space for monotonic increments.
            value = (ms << 80) | self._last_rand
        out = []
        for _ in range(_ULID_LEN):
            out.append(_CROCKFORD[value & 0x1F])
            value >>= 5
        return "".join(reversed(out))


_generator = _MonotonicUlid()


def new_id(prefix: str) -> str:
    """Create a prefixed resource identifier."""
    if prefix not in _PREFIXES:
        raise ValueError(f"unknown id prefix: {prefix!r}")
    return f"{prefix}_{_generator.next()}"


def parse_id(value: str, expected_prefix: str) -> str:
    """Validate the identifier format and prefix."""
    prefix, sep, body = value.partition("_")
    if not sep or prefix != expected_prefix or len(body) != _ULID_LEN or any(c not in _CROCKFORD for c in body):
        logger.debug("parse_id rejected value=%r expected_prefix=%s", value, expected_prefix)
        raise ValidationError(
            f"Invalid identifier: {value!r}",
            details={"expected_prefix": expected_prefix, "value": value, "code": ErrorCode.E_VALIDATION.value},
        )
    return value
