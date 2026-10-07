"""生成请求 / 结果 / 报价值对象（18-mediagen.md §2）。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from fireside_kernel.ids import ActId, AgentTraceId, ChannelId, EntityId, GenerationId, WorldId

from fireside_mediagen.purposes import MediaPurpose, Unit


@dataclass(frozen=True, kw_only=True)
class Prompt:
    text: str
    negative: str | None = None
    seed: int | None = None


@dataclass(frozen=True, kw_only=True)
class MediaCallContext:
    world_id: WorldId | None = None
    job_id: GenerationId | None = None
    channel_id: ChannelId | None = None
    act_id: ActId | None = None
    entity_id: EntityId | None = None
    model_override: str | None = None  # StylePreset.model 解析到这里
    purpose_model_overrides: Mapping[str, str] | None = None  # 世界级覆盖：purpose → model id
    trace_id: AgentTraceId | None = None


@dataclass(frozen=True, kw_only=True)
class ReferenceInput:
    data: bytes
    mime: str
    role: Literal["init", "style", "mask"] = "init"


@dataclass(frozen=True, kw_only=True)
class GenerationRequest:
    purpose: MediaPurpose | str
    prompt: Prompt
    options: Mapping[str, Any] = field(default_factory=dict)
    count: int = 1
    references: tuple[ReferenceInput, ...] = ()
    ctx: MediaCallContext = field(default_factory=MediaCallContext)


@dataclass(frozen=True, kw_only=True)
class GeneratedBlob:
    data: bytes
    mime: str
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    seed: int | None = None
    provider_meta: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class MediaUsage:
    units: int
    unit: Unit
    cost_usd_micros: int
    cost_unknown: bool
    model: str
    latency_ms: int


@dataclass(frozen=True, kw_only=True)
class GenerationResult:
    outputs: tuple[GeneratedBlob, ...]
    usage: MediaUsage
    filtered: int = 0  # 被提供方过滤掉的数量（部分成功）


@dataclass(frozen=True, kw_only=True)
class Progress:
    stage: Literal["queued", "submitted", "rendering", "downloading"]
    done: int = 0
    total: int = 1
    eta_s: float | None = None


@dataclass(frozen=True, kw_only=True)
class MediaQuoteLine:
    purpose: MediaPurpose
    model: str
    count: int
    unit: Unit
    units: int
    est_usd_micros: int
    cost_unknown: bool


@dataclass(frozen=True, kw_only=True)
class MediaQuote:
    lines: tuple[MediaQuoteLine, ...]
    total_usd_micros: int
    cost_unknown: bool
