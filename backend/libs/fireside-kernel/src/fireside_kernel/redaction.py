"""密钥脱敏（10-backend/01-kernel.md §4.9，AC-LLM-07）。

本包**不配置**任何 logging handler：日志由应用入口自行配置。这里只提供一个可选的
``RedactingFilter``，入口可以把它挂到自己的 handler 上，让已登记的密钥字面值在输出前被替换为 ``••••``。
"""

from __future__ import annotations

import logging
import threading
from typing import override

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


class RedactingFilter(logging.Filter):
    """把格式化后的消息中已登记的密钥替换掉。挂在 handler 上使用。"""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        red = Redactor.redact(msg)
        if red != msg:
            record.msg, record.args = red, None
        return True
