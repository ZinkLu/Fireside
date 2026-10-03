"""受限输出（02-llm.md §4.4 f）：pydantic → JSON schema、从文本中抽 JSON、校验、修复提示。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

logger = logging.getLogger(__name__)

REPAIR_PROMPT = (
    "你上一条输出不符合要求的 JSON 结构。校验错误如下：\n{errors}\n"
    "请只输出一个符合下面 JSON schema 的 JSON 对象，不要输出任何解释、前后缀或代码块标记。\n"
    "JSON schema：\n{schema}"
)

SCHEMA_INSTRUCTION = (
    "请只输出一个符合下面 JSON schema 的 JSON 对象，不要输出任何解释、前后缀或代码块标记。\nJSON schema：\n{schema}"
)

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def json_schema_of(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()


def schema_name_of(model: type[BaseModel]) -> str:
    name = re.sub(r"[^A-Za-z0-9_-]", "_", model.__name__)[:64]
    return name or "output"


def extract_json(text: str) -> object:
    """容忍代码块与前后缀，取第一个完整 JSON 值。失败抛 ``ValueError``。"""
    if text is None:
        raise ValueError("empty output")
    candidates = [text.strip()]
    m = _FENCE_RE.search(text)
    if m:
        candidates.insert(0, m.group(1).strip())
    decoder = json.JSONDecoder()
    for cand in candidates:
        if not cand:
            continue
        try:
            return json.loads(cand)
        except ValueError:
            pass
        for i, ch in enumerate(cand):
            if ch in "{[":
                try:
                    value, _ = decoder.raw_decode(cand[i:])
                    return value
                except ValueError:
                    continue
    raise ValueError("no JSON value found in output")


def validate_output(text: str, model: type[BaseModel]) -> tuple[BaseModel | None, list[dict[str, str]]]:
    """返回 (实例, []) 或 (None, 错误列表[{loc, msg}])。错误不含原文全文。"""
    try:
        data = extract_json(text)
    except ValueError as exc:
        return None, [{"loc": "$", "msg": str(exc)}]
    try:
        return model.model_validate(data), []
    except PydanticValidationError as exc:
        errors = [
            {"loc": "$." + ".".join(str(x) for x in e["loc"]) if e["loc"] else "$", "msg": e["msg"]}
            for e in exc.errors()[:20]
        ]
        return None, errors


def repair_message(errors: list[dict[str, str]], schema: dict[str, Any]) -> str:
    lines = "\n".join(f"- {e['loc']}: {e['msg']}" for e in errors)
    return REPAIR_PROMPT.format(errors=lines, schema=json.dumps(schema, ensure_ascii=False))


def schema_instruction(schema: dict[str, Any]) -> str:
    return SCHEMA_INSTRUCTION.format(schema=json.dumps(schema, ensure_ascii=False))
