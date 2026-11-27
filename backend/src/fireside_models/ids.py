"""Identifier derivations shared by persistence and services."""

from __future__ import annotations

import hashlib


def stable_id(prefix: str, key: str) -> str:
    value = int.from_bytes(hashlib.sha256(key.encode()).digest()[:16])
    charset = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    return prefix + "_" + "".join(charset[(value >> (5 * i)) & 31] for i in reversed(range(26)))
