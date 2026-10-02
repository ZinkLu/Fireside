"""与 ``fireside_mediagen`` 请求类型的桥接（18-mediagen.md §2）。

优先使用 ``fireside_mediagen`` 导出的 ``GenerationRequest`` / ``Prompt`` / ``MediaCallContext`` /
``ReferenceInput`` / ``MediaPurpose``；该包不可用时退回字段同名的本地镜像（测试替身只读属性）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class Prompt:
    text: str
    negative: str | None = None
    seed: int | None = None


@dataclass(frozen=True, kw_only=True)
class MediaCallContext:
    world_id: str | None
    job_id: str | None
    channel_id: str | None = None
    act_id: str | None = None
    entity_id: str | None = None
    model_override: str | None = None


@dataclass(frozen=True, kw_only=True)
class ReferenceInput:
    data: bytes
    mime: str
    role: str = "style"


@dataclass(frozen=True, kw_only=True)
class GenerationRequest:
    purpose: Any
    prompt: Prompt
    options: Mapping[str, Any] = field(default_factory=dict)
    count: int = 1
    references: tuple[Any, ...] = ()
    ctx: Any = None


def _mg(name: str) -> Any:
    """依次在 ``fireside_mediagen`` / ``.types`` / ``.purposes`` 中查找；找不到返回 None。"""
    import importlib

    for mod_name in ("fireside_mediagen", "fireside_mediagen.types", "fireside_mediagen.purposes"):
        try:
            mod = importlib.import_module(mod_name)  # 延迟导入：并行开发期该包可能尚未就绪
        except Exception:  # noqa: BLE001
            continue
        obj = getattr(mod, name, None)
        if obj is not None:
            return obj
    logger.debug("fireside_mediagen.%s not available; using local mirror", name)
    return None


def purpose_value(purpose: str) -> Any:
    cls = _mg("MediaPurpose")
    if cls is not None:
        try:
            return cls(purpose)
        except Exception:  # noqa: BLE001
            logger.warning("MediaPurpose(%r) rejected by mediagen; passing plain string", purpose)
    return purpose


def make_prompt(*, text: str, negative: str | None, seed: int | None) -> Any:
    cls = _mg("Prompt") or Prompt
    return cls(text=text, negative=negative, seed=seed)


def _construct(cls: Any, kw: dict[str, Any]) -> Any:
    try:
        return cls(**kw)
    except TypeError:
        import dataclasses

        if not dataclasses.is_dataclass(cls):
            raise
        names = {f.name for f in dataclasses.fields(cls)}
        dropped = sorted(set(kw) - names)
        logger.warning("%s does not accept %s; dropping", getattr(cls, "__name__", cls), dropped)
        return cls(**{k: v for k, v in kw.items() if k in names})


def make_ctx(**kw: Any) -> Any:
    cls = _mg("MediaCallContext") or MediaCallContext
    return _construct(cls, kw)


def make_reference(*, data: bytes, mime: str, role: str = "style") -> Any:
    cls = _mg("ReferenceInput") or ReferenceInput
    return cls(data=data, mime=mime, role=role)


def make_request(
    *, purpose: str, prompt: Any, options: Mapping[str, Any], count: int, references: tuple[Any, ...], ctx: Any
) -> Any:
    cls = _mg("GenerationRequest") or GenerationRequest
    return cls(
        purpose=purpose_value(purpose),
        prompt=prompt,
        options=dict(options),
        count=count,
        references=references,
        ctx=ctx,
    )


def as_plain(obj: Any) -> Any:
    """把 mediagen 的值对象（dataclass / pydantic / Mapping / StrEnum）转成可 JSON 序列化的值。"""
    import dataclasses
    import enum

    if obj is None or isinstance(obj, str | int | float | bool):
        return obj
    if isinstance(obj, enum.Enum):
        return obj.value
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: as_plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    dump = getattr(obj, "model_dump", None)
    if callable(dump):
        return as_plain(dump(mode="json"))
    if isinstance(obj, Mapping):
        return {str(k): as_plain(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple | set | frozenset):
        return [as_plain(v) for v in obj]
    if isinstance(obj, bytes):
        return None
    if hasattr(obj, "__dict__"):
        return {k: as_plain(v) for k, v in vars(obj).items() if not k.startswith("_")}
    return str(obj)


__all__ = [
    "GenerationRequest",
    "MediaCallContext",
    "Prompt",
    "ReferenceInput",
    "as_plain",
    "make_ctx",
    "make_prompt",
    "make_reference",
    "make_request",
    "purpose_value",
]
