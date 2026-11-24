"""Redact registered secrets from logs and error details."""

from __future__ import annotations

import threading

MASK = "••••"


class Redactor:
    _lock = threading.Lock()
    _secrets: set[str] = set()

    @classmethod
    def register(cls, secret: str | None) -> None:
        if secret and len(secret) >= 6:
            with cls._lock:
                cls._secrets.add(secret)

    @classmethod
    def redact(cls, text: str) -> str:
        if not text:
            return text
        with cls._lock:
            secrets = sorted(cls._secrets, key=len, reverse=True)
        for s in secrets:
            if s in text:
                text = text.replace(s, MASK)
        return text

    @classmethod
    def redact_obj(cls, value: object) -> object:
        if isinstance(value, str):
            return cls.redact(value)
        if isinstance(value, dict):
            return {k: cls.redact_obj(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(cls.redact_obj(v) for v in value)
        return value
