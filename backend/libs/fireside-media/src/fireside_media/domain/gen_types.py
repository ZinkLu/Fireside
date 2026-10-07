"""与 ``fireside_mediagen`` 请求类型的桥接（18-mediagen.md §2）：构造 ``GenerationRequest`` 等值对象，
并把网关返回的值对象转成可存进作业快照（``GenerationJob.quote / usage``，JSON）的纯数据。
"""

from __future__ import annotations

import dataclasses
import enum
import logging
from collections.abc import Mapping
from typing import Literal

from fireside_kernel.ids import ActId, ChannelId, EntityId, GenerationId, WorldId
from fireside_mediagen.purposes import MediaPurpose
from fireside_mediagen.types import GenerationRequest, MediaCallContext, Prompt, ReferenceInput

logger = logging.getLogger(__name__)

#: JSON 值（作业快照里的 quote / usage 是网关值对象的 JSON 形态）
JsonValue = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]


def purpose_value(purpose: str) -> MediaPurpose | str:
    try:
        return MediaPurpose(purpose)
    except ValueError:
        logger.warning("MediaPurpose(%r) rejected by mediagen; passing plain string", purpose)
        return purpose


def make_prompt(*, text: str, negative: str | None, seed: int | None) -> Prompt:
    return Prompt(text=text, negative=negative, seed=seed)


def make_ctx(
    *,
    world_id: WorldId | None,
    job_id: GenerationId | None,
    act_id: ActId | None = None,
    entity_id: EntityId | None = None,
    channel_id: ChannelId | None = None,
    model_override: str | None = None,
) -> MediaCallContext:
    return MediaCallContext(
        world_id=world_id,
        job_id=job_id,
        act_id=act_id,
        entity_id=entity_id,
        channel_id=channel_id,
        model_override=model_override,
    )


def make_reference(*, data: bytes, mime: str, role: Literal["init", "style", "mask"] = "style") -> ReferenceInput:
    return ReferenceInput(data=data, mime=mime, role=role)


def make_request(
    *,
    purpose: str,
    prompt: Prompt,
    options: Mapping[str, object],
    count: int,
    references: tuple[ReferenceInput, ...],
    ctx: MediaCallContext,
) -> GenerationRequest:
    return GenerationRequest(
        purpose=purpose_value(purpose),
        prompt=prompt,
        options=dict(options),
        count=count,
        references=references,
        ctx=ctx,
    )


def as_plain(obj: object) -> JsonValue:
    """把 mediagen 的值对象（dataclass / pydantic / Mapping / StrEnum）转成可 JSON 序列化的值。"""
    if obj is None or isinstance(obj, str | int | float | bool):
        return obj
    if isinstance(obj, enum.Enum):
        return as_plain(obj.value)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: as_plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    dump = getattr(obj, "model_dump", None)
    if callable(dump):
        return as_plain(dump(mode="json"))
    if isinstance(obj, Mapping):
        return {str(k): as_plain(v) for k, v in obj.items()}
    if isinstance(obj, bytes):
        return None
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [as_plain(v) for v in obj]
    if hasattr(obj, "__dict__"):  # 测试替身（SimpleNamespace）
        return {k: as_plain(v) for k, v in vars(obj).items() if not k.startswith("_")}
    return str(obj)


def as_plain_dict(obj: object) -> dict[str, JsonValue] | None:
    """``as_plain`` 且结果必须是 JSON 对象（作业的 quote / usage 快照）；否则 None。"""
    out = as_plain(obj)
    return out if isinstance(out, dict) else None


__all__ = [
    "JsonValue",
    "as_plain",
    "as_plain_dict",
    "make_ctx",
    "make_prompt",
    "make_reference",
    "make_request",
    "purpose_value",
]
