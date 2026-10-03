"""schema 驱动的通用生成器：为任意 pydantic 模型产出**合法**实例（test 提供方用）。

策略（让下游校验温和降级）：
- 字符串字段（含可选）尽量填短文本；名字像 id 的可选字符串留空（None）；
- 可选的嵌套对象 / Literal / 数字留 None；有缺省值的非字符串字段沿用缺省；
- 必填列表按 ``min_length`` 生成最少元素（通常为空）；必填嵌套模型递归生成；
- Literal 取第一个值；Enum 取第一个成员；数字满足 ge/gt/le/lt 约束。
"""

from __future__ import annotations

import dataclasses
import enum
import functools
import logging
import operator
import types
import typing
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

logger = logging.getLogger(__name__)

TextFn = Callable[[str, int], str]  # (字段名, 序号) → 文本
MAX_DEPTH = 6

_DEFAULT_TEXTS = ("好的。", "他沉默了一会儿。", "雾气渐浓。", "先这样。", "暂无。")


def _default_text(field: str, index: int) -> str:
    return _DEFAULT_TEXTS[index % len(_DEFAULT_TEXTS)]


def _looks_like_id(name: str) -> bool:
    n = name.lower()
    return n == "id" or n.endswith("_id") or n.endswith("_ids") or n.endswith("id_list") or n.endswith("_ref")


def _constraints(metadata: Sequence[Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m in metadata or ():
        for attr in ("min_length", "max_length", "ge", "gt", "le", "lt", "multiple_of"):
            v = getattr(m, attr, None)
            if v is not None:
                out[attr] = v
        inner = getattr(m, "metadata", None)  # pydantic FieldInfo 嵌套
        if isinstance(inner, (list, tuple)):
            out.update(_constraints(inner))
    return out


def _strip_annotated(tp: object) -> tuple[object, dict[str, Any]]:
    cons: dict[str, Any] = {}
    while typing.get_origin(tp) is Annotated:
        args = typing.get_args(tp)
        tp = args[0]
        cons.update(_constraints(args[1:]))
    return tp, cons


def _is_union(tp: object) -> bool:
    origin = typing.get_origin(tp)
    return origin is Union or origin is types.UnionType


def _split_optional(tp: object) -> tuple[object, bool]:
    if _is_union(tp):
        args = typing.get_args(tp)
        non_none = [a for a in args if a is not type(None)]
        allows_none = len(non_none) != len(args)
        if len(non_none) == 1:
            return non_none[0], allows_none
        return functools.reduce(operator.or_, non_none) if non_none else type(None), allows_none
    return tp, tp is type(None) or tp is Any


def _num(kind: type, cons: Mapping[str, Any]) -> int | float:
    lo = cons.get("ge")
    if lo is None and cons.get("gt") is not None:
        lo = cons["gt"] + (1 if kind is int else 1e-6)
    hi = cons.get("le")
    if hi is None and cons.get("lt") is not None:
        hi = cons["lt"] - (1 if kind is int else 1e-6)
    value: float = 0
    if lo is not None and value < lo:
        value = lo
    if hi is not None and value > hi:
        value = hi
    return int(value) if kind is int else float(value)


class _Gen:
    def __init__(self, text_fn: TextFn) -> None:
        self.text_fn = text_fn
        self.counter = 0

    def text(self, field: str, cons: Mapping[str, Any]) -> str:
        s = self.text_fn(field, self.counter) or "好"
        self.counter += 1
        max_len = cons.get("max_length")
        if max_len is not None:
            s = s[: max(int(max_len), 0)]
        min_len = cons.get("min_length")
        if min_len is not None and len(s) < int(min_len):
            s = s + "。" * (int(min_len) - len(s))
        return s

    # ------------------------------------------------------------ 值
    def value(self, tp: object, field: str, depth: int, cons: Mapping[str, Any] | None = None) -> object:
        tp, extra = _strip_annotated(tp)
        cons = {**(cons or {}), **extra}
        base, allows_none = _split_optional(tp)
        if base is type(None):
            return None
        if depth > MAX_DEPTH:
            return None if allows_none else self._minimal(base, field, cons)
        if _is_union(base):
            return self._union_value(base, field, depth, cons)
        origin = typing.get_origin(base)
        if origin is Literal:
            return typing.get_args(base)[0]
        if base is Any or base is object:
            return self.text(field, cons)
        return self._structured_value(base, origin, field, depth, cons)

    def _union_value(self, tp: object, field: str, depth: int, cons: Mapping[str, Any]) -> object:
        """多选一的联合：取第一个生成得出来的分支。"""
        for arg in typing.get_args(tp):
            try:
                return self.value(arg, field, depth, cons)
            except TypeError:
                continue
        return None

    def _structured_value(
        self, base: object, origin: object, field: str, depth: int, cons: Mapping[str, Any]
    ) -> object:
        """具体类与容器；认不出的具体类抛 ``TypeError``（联合分支据此跳过）。"""
        if isinstance(base, type):
            found, val = self._class_value(base, field, depth, cons)
            if found:
                return val
        if origin in (list, set, frozenset, Sequence, typing.Sequence, tuple) or base in (list, set, frozenset, tuple):
            return self.sequence(base, field, depth, cons)
        if origin in (dict, Mapping, typing.Mapping) or base is dict:
            return dict[str, Any]()
        if isinstance(base, type):
            raise TypeError(f"cannot generate value for {base!r}")
        return None

    def _class_value(self, base: type, field: str, depth: int, cons: Mapping[str, Any]) -> tuple[bool, object]:
        """具体类（模型 / 枚举 / 标量 / 数据类 / TypedDict）→ (是否认得, 值)。"""
        scalars: dict[type, Any] = {
            bool: False,
            bytes: "",
            datetime: datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
            date: "2026-01-01",
            time: "00:00:00",
        }
        if issubclass(base, BaseModel):
            return True, self.model_data(base, depth + 1)
        if issubclass(base, enum.Enum):
            return True, next(iter(base)).value
        if base in scalars:
            return True, scalars[base]
        if base is int or base is float:
            return True, _num(base, cons)
        if base is str:
            return True, self.text(field, cons)
        if dataclasses.is_dataclass(base):
            return True, self.dataclass_data(base, depth + 1)
        if typing.is_typeddict(base):
            hints = typing.get_type_hints(base, include_extras=True)
            return True, {k: self.value(v, k, depth + 1) for k, v in hints.items()}
        return False, None

    def _minimal(self, tp: object, field: str, cons: Mapping[str, Any]) -> object:
        if tp is str:
            return self.text(field, cons)
        if tp in (int, float):
            return _num(tp, cons)
        if tp is bool:
            return False
        origin = typing.get_origin(tp)
        if origin in (list, set, frozenset, tuple):
            return list[Any]()
        if origin is dict:
            return dict[str, Any]()
        return None

    def sequence(self, tp: object, field: str, depth: int, cons: Mapping[str, Any]) -> list[object]:
        args = typing.get_args(tp)
        origin = typing.get_origin(tp) or tp
        if origin is tuple and args and not (len(args) == 2 and args[1] is Ellipsis):
            return [self.value(a, field, depth + 1) for a in args]
        item = args[0] if args else str
        n = int(cons.get("min_length") or 0)
        return [self.value(item, field, depth + 1) for _ in range(n)]

    # ------------------------------------------------------------ 结构
    def field_value(
        self, name: str, ann: object, metadata: Sequence[Any], required: bool, depth: int
    ) -> tuple[bool, object]:
        """返回 (是否显式给值, 值)。"""
        tp, cons = _strip_annotated(ann)
        cons.update(_constraints(metadata))
        base, allows_none = _split_optional(tp)
        base_plain, _ = _strip_annotated(base)
        if base_plain is str and not (allows_none and _looks_like_id(name)):
            return True, self.text(name, cons)
        if allows_none:
            return True, None
        if not required:
            return False, None
        return True, self.value(tp, name, depth, cons)

    def model_data(self, model: type[BaseModel], depth: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, f in model.model_fields.items():
            given, value = self.field_value(name, f.annotation, f.metadata, f.is_required(), depth)
            if given:
                out[f.alias or name] = value
        return out

    def dataclass_data(self, cls: type, depth: int) -> dict[str, Any]:
        hints = typing.get_type_hints(cls, include_extras=True)
        out: dict[str, Any] = {}
        for f in dataclasses.fields(cls):
            required = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
            given, value = self.field_value(f.name, hints.get(f.name, Any), (), required, depth)
            if given:
                out[f.name] = value
        return out


def generate_data(model: type[BaseModel], text_fn: TextFn | None = None) -> dict[str, Any]:
    return _Gen(text_fn or _default_text).model_data(model, 0)


def generate_instance(model: type[BaseModel], text_fn: TextFn | None = None) -> BaseModel:
    """产出合法实例；字段策略导致不合法时依次退回：去掉可选文本 → 全部用缺省。"""
    data = generate_data(model, text_fn)
    try:
        return model.model_validate(data)
    except PydanticValidationError as exc:
        logger.warning(
            "generic generator produced invalid %s (%d error(s)); retrying with minimal data",
            model.__name__,
            exc.error_count(),
        )
    fields = model.model_fields
    minimal = {k: v for k, v in data.items() if fields.get(k) is None or fields[k].is_required()}
    try:
        return model.model_validate(minimal)
    except PydanticValidationError:
        logger.exception("generic generator could not satisfy schema %s", model.__name__)
        raise
