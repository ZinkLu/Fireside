"""判重键与文本解码（11-import.md §4.2）。零模型。"""

from __future__ import annotations

import codecs
import logging

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.text import normalize_name, normalize_statement, statement_hash

logger = logging.getLogger(__name__)


def fact_dedupe_key(statement: str) -> str:
    """与 store 的 ``facts.statement_hash`` 同一算法（kernel.statement_hash），可直接查库判重。"""
    return statement_hash(statement)


def entity_dedupe_key(kind: str, name: str) -> str:
    return f"{kind}:{normalize_name(name)}"


def same_statement(a: str, b: str) -> bool:
    return normalize_statement(a) == normalize_statement(b)


def decode_text(data: bytes, *, filename: str = "") -> str:
    """UTF-8（含 BOM）→ UTF-16（有 BOM）→ GB18030；仍失败 → E_IMPORT_INVALID。"""
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8) :].decode("utf-8")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    for enc in ("utf-8", "gb18030"):
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if enc != "utf-8":
            logger.info("decoded %s as %s", filename or "upload", enc)
        return text
    raise DomainError(
        ErrorCode.E_IMPORT_INVALID, "无法识别文件的文字编码，请另存为 UTF-8 后再试", {"filename": filename}
    )
