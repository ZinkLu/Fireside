"""本包依赖的端口（19-media.md §3.1）。全部同步；实现在 store / mediagen / llm。

uow 上的仓储属性以 Protocol 声明（结构化子类型）：``uow.media_assets`` ``uow.media_bindings``
``uow.style_presets`` ``uow.generations``，外加读取的 world / timeline / channel / rehearsal 仓储。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Protocol

from fireside_kernel.blobs import BlobStore
from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent
from fireside_kernel.paging import Page
from fireside_world.domain.model import Knowledge

from fireside_media.domain.asset import MediaAsset, References
from fireside_media.domain.binding import MediaBinding, Target
from fireside_media.domain.generation import GenerationJob
from fireside_media.domain.style import StylePreset


# ------------------------------------------------------------------ 仓储
class MediaAssetRepository(Protocol):
    def add(self, a: MediaAsset) -> None: ...
    def get(self, asset_id: str) -> MediaAsset | None: ...
    def by_ids(self, ids: Iterable[str]) -> list[MediaAsset]: ...
    def find_by_blob(self, world_id: str | None, ref: str) -> MediaAsset | None: ...
    def update_meta(
        self,
        asset_id: str,
        *,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] | None = None,
        role: str | None = None,
        status: str | None = None,
        license_note: str | None = None,
        clear: Sequence[str] = (),
    ) -> MediaAsset: ...
    def list(
        self,
        world_id: str | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        bound_to: Target | None = None,
        q: str | None = None,
        ids: Iterable[str] | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Page[MediaAsset]: ...
    def delete(self, asset_id: str) -> None: ...
    def references(self, asset_id: str) -> References: ...
    def blob_refs(self) -> dict[str, list[str]]: ...  # blob_ref → [asset_id]（含 archived）
    def assets_for_export(
        self, world_id: str, *, act_ids: Sequence[str] = (), channel_id: str | None = None, include: str = "all"
    ) -> list[dict[str, Any]]: ...


class MediaBindingRepository(Protocol):
    def add(self, b: MediaBinding) -> MediaBinding | None: ...  # 单槽位冲突 → 替换，返回被替换者
    def get(self, binding_id: str) -> MediaBinding | None: ...
    def remove(self, binding_id: str) -> None: ...
    def update_knowledge(self, binding_id: str, knowledge: Knowledge) -> MediaBinding: ...
    def for_target(self, target: Target) -> list[MediaBinding]: ...
    def for_targets(self, targets: Iterable[Target]) -> list[MediaBinding]: ...
    def for_asset(self, asset_id: str) -> list[MediaBinding]: ...
    def for_world(self, world_id: str) -> list[MediaBinding]: ...


class StylePresetRepository(Protocol):
    def add(self, p: StylePreset) -> None: ...
    def get(self, preset_id: str) -> StylePreset | None: ...
    def update(self, p: StylePreset) -> None: ...
    def delete(self, preset_id: str) -> None: ...
    def list(self, world_id: str) -> list[StylePreset]: ...
    def set_default(self, world_id: str, preset_id: str | None) -> None: ...
    def default_for(self, world_id: str) -> StylePreset | None: ...


class GenerationJobRepository(Protocol):
    def add(self, job: GenerationJob) -> None: ...
    def get(self, job_id: str) -> GenerationJob | None: ...
    def update(self, job: GenerationJob) -> None: ...
    def list(
        self, world_id: str, *, status: str | None = None, cursor: str | None = None, limit: int = 50
    ) -> Page[GenerationJob]: ...
    def active_count(self, world_id: str) -> int: ...
    def active(self) -> list[GenerationJob]: ...


class MediaUow(Protocol):
    """本包用例需要的 uow 形状（``fireside_store.SqliteUnitOfWork`` 满足）。"""

    clock: Clock
    media_assets: MediaAssetRepository
    media_bindings: MediaBindingRepository
    style_presets: StylePresetRepository
    generations: GenerationJobRepository
    worlds: Any
    entities: Any
    facts: Any
    terminations: Any
    acts: Any
    channels: Any
    seats: Any
    act_records: Any

    def collect(self, event: DomainEvent) -> None: ...


UowFactory = Callable[..., Any]  # factory(readonly=False) → 上下文管理的 uow


# ------------------------------------------------------------------ 探测（store 用 Pillow / 标准库实现）
class ImageProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int, int]: ...  # (mime, w, h)
    def thumbnail(self, data: bytes, max_px: int) -> tuple[bytes, str]: ...
    def strip_metadata(self, data: bytes) -> bytes: ...


class AudioProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int | None]: ...  # (mime, duration_ms)


# ------------------------------------------------------------------ 生成网关（18-mediagen.md §3.2，同步版）
class MediaGateway(Protocol):
    def generate(
        self, req: Any, *, on_progress: Callable[[Any], None] | None = None, timeout_s: float | None = None
    ) -> Any: ...  # → GenerationResult(outputs, usage)
    def resolve_model(self, purpose: Any, ctx: Any) -> Any: ...  # → MediaModelSpec


class MediaQuoteEstimator(Protocol):
    def quote(self, purpose: Any, options: Mapping[str, Any], count: int, ctx: Any) -> Any: ...  # → MediaQuote


class TextGateway(Protocol):
    """``fireside_llm.Gateway`` 的子集：仅 polish=true 时调用，purpose=media_prompt。"""

    def call(
        self,
        purpose: Any,
        messages: Sequence[Any],
        *,
        ctx: Any,
        output_schema: Any = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout_s: float | None = None,
    ) -> tuple[Any, Any]: ...


__all__ = [
    "AudioProbe",
    "BlobStore",
    "GenerationJobRepository",
    "ImageProbe",
    "MediaAssetRepository",
    "MediaBindingRepository",
    "MediaGateway",
    "MediaQuoteEstimator",
    "MediaUow",
    "StylePresetRepository",
    "TextGateway",
    "UowFactory",
]
