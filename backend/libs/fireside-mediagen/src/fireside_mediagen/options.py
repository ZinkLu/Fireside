"""参数校验与能力降级（18-mediagen.md §3.2 validate_options / §4.4 c）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fireside_kernel.errors import ValidationError

from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec

logger = logging.getLogger(__name__)

# 由网关单独处理、不进 options 的键
RESERVED = frozenset({"n", "count"})


def _allowed(o: OptionSpec) -> dict[str, Any]:
    if o.kind == "enum":
        return {"values": list(o.values or ())}
    return {"kind": o.kind, "min": o.min, "max": o.max}


def _coerce(name: str, o: OptionSpec, value: Any) -> object:  # noqa: ANN401 - 用户提交的任意 JSON 选项值，int()/float() 转换失败由 TypeError 分支处理
    if o.kind == "enum":
        values = tuple(o.values or ())
        if value in values:
            return value
        for v in values:  # "1024x1024" 与 1024 这类宽松比较
            if str(v) == str(value):
                return v
        raise ValidationError(
            f"参数 {name} 的取值不在允许范围内", {"option": name, "value": value, "allowed": _allowed(o)}
        )
    if o.kind in ("int", "float"):
        try:
            num: int | float = int(value) if o.kind == "int" else float(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                f"参数 {name} 需要数字", {"option": name, "value": value, "allowed": _allowed(o)}
            ) from exc
        if (o.min is not None and num < o.min) or (o.max is not None and num > o.max):
            raise ValidationError(f"参数 {name} 超出范围", {"option": name, "value": value, "allowed": _allowed(o)})
        return num
    return str(value)


def validate_options(spec: MediaModelSpec, options: Mapping[str, Any]) -> dict[str, Any]:
    """填缺省、裁掉不支持的键（记 warning）、越界 → ``E_VALIDATION(details={option, allowed})``。"""
    out: dict[str, Any] = {}
    for key, value in options.items():
        if key in RESERVED:
            continue
        if key not in spec.options:
            logger.warning("option %s not supported by %s; dropped", key, spec.id)
            continue
        if value is None:
            continue
        out[key] = _coerce(key, spec.options[key], value)
    for key, o in spec.options.items():
        if key not in out and o.default is not None:
            out[key] = o.default
    logger.debug("options for %s validated: %s", spec.id, out)
    return out


def parse_size(value: object, default: tuple[int, int] = (512, 512)) -> tuple[int, int]:
    if isinstance(value, str) and "x" in value:
        w, _, h = value.partition("x")
        try:
            return max(1, int(w)), max(1, int(h))
        except ValueError:
            return default
    return default


def aspect_to_size(aspect: object, base: int = 512) -> tuple[int, int]:
    if isinstance(aspect, str) and ":" in aspect:
        a, _, b = aspect.partition(":")
        try:
            wa, hb = float(a), float(b)
        except ValueError:
            return base, base
        if wa >= hb:
            return base, max(1, round(base * hb / wa))
        return max(1, round(base * wa / hb)), base
    return base, base
