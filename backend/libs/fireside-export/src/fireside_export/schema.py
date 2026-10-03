"""交换文档 schema 的唯一发布点（30-contracts/03-exchange-schema.md §6，CONVENTIONS §5.7）。

``validate_exchange(doc)`` 返回 ``SchemaError(json_path, message)`` 列表（空 = 合法）；
``json_path`` 是 JSON 指针（如 ``/facts/0/layer``）。import 通过端口使用 ``ExchangeSchemaValidator``。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any, cast

from jsonschema import Draft202012Validator

logger = logging.getLogger(__name__)

EXCHANGE_VERSION = "1.1"
SCHEMA_FILENAME = "exchange-1.1.schema.json"


@dataclass(frozen=True)
class SchemaError:
    json_path: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.json_path, "message": self.message}


def schema_text() -> str:
    return (resources.files("fireside_export") / "schemas" / SCHEMA_FILENAME).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def load_schema() -> dict[str, Any]:  # JSON Schema 文档：开放 JSON 对象
    schema = json.loads(schema_text())
    Draft202012Validator.check_schema(schema)
    logger.debug("exchange schema loaded id=%s", schema.get("$id"))
    return schema


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    return Draft202012Validator(load_schema())


def _pointer(parts: Iterable[str | int]) -> str:
    out = ""
    for p in parts:
        out += "/" + str(p).replace("~", "~0").replace("/", "~1")
    return out or "/"


def validate_exchange(doc: object) -> list[SchemaError]:
    if not isinstance(doc, Mapping):
        return [SchemaError("/", "文档必须是 JSON 对象")]
    m = cast("Mapping[str, object]", doc)
    errors = [SchemaError(_pointer(e.absolute_path), e.message) for e in _validator().iter_errors(dict(m))]
    errors.sort(key=lambda e: (e.json_path, e.message))
    if errors:
        logger.info("exchange document failed schema validation errors=%d first=%s", len(errors), errors[0])
    return errors


class ExchangeSchemaValidator:
    """``fireside_import`` 的 ``ExchangeSchema`` 端口实现（server 注入）。"""

    version = EXCHANGE_VERSION

    def validate(self, doc: Mapping[str, Any]) -> list[SchemaError]:  # 交换文档：开放 JSON 对象
        return validate_exchange(doc)


def major_of(version: str | None) -> int | None:
    try:
        return int(str(version).split(".", 1)[0])
    except (TypeError, ValueError):
        return None
