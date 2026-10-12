"""本包依赖的端口（19-media.md §3.1）。实现在 store / mediagen / llm。

- 仓储：``media_assets`` ``media_bindings`` ``style_presets`` ``generations``（全部 ``async``），
  外加读取的 world / timeline / channel / rehearsal 仓储——以本包需要的最小 Protocol 声明（结构化子类型），
  ``fireside_store.SqlRepositories`` 同时满足；``MediaRepos`` 的每个属性的返回类型由组合根绑定，Service 直接注入。
- 探测器（Pillow / 标准库）与 ``BlobStore`` 是同步的本地 IO：应用层一律经 ``asyncio.to_thread`` 调用。
- 生成网关 / 文本网关是异步的；模型调用不得发生在写事务里。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Protocol

from fireside_kernel.blobs import BlobStore
from fireside_kernel.ids import (
    ActId,
    BindingId,
    ChannelId,
    EntityId,
    EventId,
    GenerationId,
    MediaAssetId,
    SeatId,
    StylePresetId,
    VoiceProfileId,
    WorldId,
)
from fireside_kernel.paging import Page
from fireside_kernel.repositories import Repositories, TransactionScope
from fireside_llm.purposes import Purpose
from fireside_llm.types import CallContext, Message, Usage
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.purposes import MediaPurpose
from fireside_mediagen.types import GenerationRequest, GenerationResult, MediaCallContext, MediaQuote, Progress
from fireside_world.domain.model import Knowledge
from fireside_world.domain.ports import (
    EntityRepository,
    EventsForGraphQuery,
    FactReferenceRepository,
    FactRepository,
    TerminationRepository,
    WorldRepository,
)
from pydantic import BaseModel

from fireside_media.domain.asset import MediaAsset, References
from fireside_media.domain.binding import MediaBinding, Target
from fireside_media.domain.generation import GenerationJob
from fireside_media.domain.style import StylePreset
from fireside_media.domain.transfer import ExportAsset
from fireside_media.domain.voice import VoiceLine, VoiceProfile


# ------------------------------------------------------------------ 本包仓储
class MediaAssetRepository(Protocol):
    async def add(self, a: MediaAsset) -> None: ...
    async def get(self, asset_id: MediaAssetId) -> MediaAsset | None: ...
    async def by_ids(self, ids: Iterable[MediaAssetId]) -> list[MediaAsset]: ...
    async def find_by_blob(self, world_id: WorldId | None, ref: str) -> MediaAsset | None: ...
    async def update_meta(
        self,
        asset_id: MediaAssetId,
        *,
        title: str | None = None,
        caption: str | None = None,
        tags: Sequence[str] | None = None,
        role: str | None = None,
        status: str | None = None,
        license_note: str | None = None,
        clear: Sequence[str] = (),
    ) -> MediaAsset: ...
    async def delete(self, asset_id: MediaAssetId) -> None: ...
    async def references(self, asset_id: MediaAssetId) -> References: ...
    async def blob_refs(self) -> dict[str, list[MediaAssetId]]: ...  # blob_ref → [asset_id]（含 archived）
    async def assets_for_export(
        self,
        world_id: WorldId,
        *,
        act_ids: Sequence[ActId] = (),
        channel_id: ChannelId | None = None,
        include: str = "all",
    ) -> list[ExportAsset]: ...

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(
        self,
        world_id: WorldId | None,
        *,
        kind: str | None = None,
        role: str | None = None,
        status: str | None = "active",
        bound_to: Target | None = None,
        q: str | None = None,
        ids: Iterable[MediaAssetId] | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> Page[MediaAsset]: ...


class MediaBindingRepository(Protocol):
    async def add(self, b: MediaBinding) -> MediaBinding | None: ...  # 单槽位冲突 → 替换，返回被替换者
    async def get(self, binding_id: BindingId) -> MediaBinding | None: ...
    async def remove(self, binding_id: BindingId) -> None: ...
    async def update_knowledge(self, binding_id: BindingId, knowledge: Knowledge) -> MediaBinding: ...
    async def for_target(self, target: Target) -> list[MediaBinding]: ...
    async def for_targets(self, targets: Iterable[Target]) -> list[MediaBinding]: ...
    async def for_asset(self, asset_id: MediaAssetId) -> list[MediaBinding]: ...
    async def for_world(self, world_id: WorldId) -> list[MediaBinding]: ...


class StylePresetRepository(Protocol):
    async def add(self, p: StylePreset) -> None: ...
    async def get(self, preset_id: StylePresetId) -> StylePreset | None: ...
    async def update(self, p: StylePreset) -> None: ...
    async def delete(self, preset_id: StylePresetId) -> None: ...
    async def set_default(self, world_id: WorldId, preset_id: StylePresetId | None) -> None: ...
    async def default_for(self, world_id: WorldId) -> StylePreset | None: ...

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(self, world_id: WorldId) -> list[StylePreset]: ...


class GenerationJobRepository(Protocol):
    async def add(self, job: GenerationJob) -> None: ...
    async def get(self, job_id: GenerationId) -> GenerationJob | None: ...
    async def update(self, job: GenerationJob) -> None: ...
    async def active_count(self, world_id: WorldId) -> int: ...
    async def active(self) -> list[GenerationJob]: ...

    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(
        self, world_id: WorldId, *, status: str | None = None, cursor: str | None = None, limit: int = 50
    ) -> Page[GenerationJob]: ...


class VoiceProfileRepository(Protocol):
    async def get(self, profile_id: VoiceProfileId) -> VoiceProfile | None: ...
    async def for_target(self, world_id: WorldId, entity_id: EntityId | None) -> VoiceProfile | None: ...
    async def save(self, p: VoiceProfile) -> None: ...  # 同一世界同一目标（旁白 / 人物）至多一条：有则覆盖
    async def delete(self, profile_id: VoiceProfileId) -> None: ...
    # 放在类末尾：方法名 ``list`` 会遮住类体里后续注解中的内置 ``list``
    async def list(self, world_id: WorldId) -> list[VoiceProfile]: ...


class VoiceLineRepository(Protocol):
    async def get(self, event_id: EventId) -> VoiceLine | None: ...
    async def by_events(self, event_ids: Iterable[EventId]) -> dict[EventId, VoiceLine]: ...
    async def save(self, line: VoiceLine) -> None: ...  # 按 event_id 插入或覆盖
    async def next_queued(self, channel_id: ChannelId) -> VoiceLine | None: ...  # 按幕、幕内顺序最早的一条
    async def by_status(self, statuses: Iterable[str], *, channel_id: ChannelId | None = None) -> list[VoiceLine]: ...
    async def channels_with_queued(self) -> list[ChannelId]: ...


# ------------------------------------------------------------------ 读取的他包仓储（最小形状）
class SceneView(Protocol):
    @property
    def place(self) -> str | None: ...
    @property
    def time(self) -> str | None: ...
    @property
    def setting(self) -> str | None: ...


class ActView(Protocol):
    @property
    def id(self) -> ActId: ...
    @property
    def channel_id(self) -> ChannelId: ...
    @property
    def scene(self) -> SceneView | None: ...


class ChannelView(Protocol):
    @property
    def id(self) -> ChannelId: ...
    @property
    def world_id(self) -> WorldId: ...


class SeatView(Protocol):
    @property
    def id(self) -> SeatId: ...
    @property
    def entity_id(self) -> EntityId | None: ...


class MediaActReader(Protocol):
    """timeline 的 ``acts`` 仓储（只读子集；也满足 world 查询要的 ``LineageProvider``）。"""

    async def get(self, act_id: ActId) -> ActView | None: ...
    async def lineage_ids(self, act_id: ActId) -> list[ActId]: ...
    async def depth_of(self, act_ids: Iterable[ActId]) -> dict[ActId, int]: ...


class MediaChannelReader(Protocol):
    async def get(self, channel_id: ChannelId) -> ChannelView | None: ...
    async def has_channels(self, world_id: WorldId) -> bool: ...


class MediaSeatReader(Protocol):
    async def by_ids(self, seat_ids: Iterable[SeatId]) -> Sequence[SeatView]: ...


class EventAuthorView(Protocol):
    @property
    def kind(self) -> str: ...
    @property
    def seat_id(self) -> SeatId | None: ...


class EventContentView(Protocol):
    @property
    def text(self) -> str: ...


class EventView(Protocol):
    """channel 的 ``Event``（只读子集）：配音只读记录类型、作者、正文与受众快照。"""

    @property
    def id(self) -> EventId: ...
    @property
    def channel_id(self) -> ChannelId: ...
    @property
    def act_id(self) -> ActId: ...
    @property
    def seq(self) -> int: ...
    @property
    def kind(self) -> str: ...
    @property
    def author(self) -> EventAuthorView: ...
    @property
    def content(self) -> EventContentView: ...
    @property
    def audience_seat_ids(self) -> Sequence[SeatId]: ...
    @property
    def sub_channel_kind(self) -> str | None: ...


class MediaEventReader(EventsForGraphQuery, Protocol):
    """channel 的 ``events`` 仓储（只读子集）。"""

    async def get_many(self, event_ids: Iterable[EventId]) -> Sequence[EventView]: ...
    async def by_acts(self, act_ids: Sequence[ActId]) -> Sequence[EventView]: ...


class MediaActRecordReader(Protocol):
    async def present_seat_ids(self, act_id: ActId) -> list[SeatId] | None: ...
    async def direction_text(self, act_id: ActId) -> str | None: ...


class MediaRepos(Repositories, Protocol):
    """本包用例需要的仓储容器形状（``fireside_store.SqlRepositories`` 满足）。"""

    @property
    def media_assets(self) -> MediaAssetRepository: ...
    @property
    def media_bindings(self) -> MediaBindingRepository: ...
    @property
    def style_presets(self) -> StylePresetRepository: ...
    @property
    def generations(self) -> GenerationJobRepository: ...
    @property
    def voice_profiles(self) -> VoiceProfileRepository: ...
    @property
    def voice_lines(self) -> VoiceLineRepository: ...
    @property
    def worlds(self) -> WorldRepository: ...
    @property
    def entities(self) -> EntityRepository: ...
    @property
    def facts(self) -> FactRepository: ...
    @property
    def terminations(self) -> TerminationRepository: ...
    @property
    def fact_refs(self) -> FactReferenceRepository: ...
    @property
    def events(self) -> MediaEventReader: ...
    @property
    def acts(self) -> MediaActReader: ...
    @property
    def channels(self) -> MediaChannelReader: ...
    @property
    def seats(self) -> MediaSeatReader: ...
    @property
    def act_records(self) -> MediaActRecordReader: ...


# ------------------------------------------------------------------ 探测（Pillow / 标准库实现；同步，经线程调用）
class ImageProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int, int]: ...  # (mime, w, h)
    def thumbnail(self, data: bytes, max_px: int) -> tuple[bytes, str]: ...
    def strip_metadata(self, data: bytes) -> bytes: ...


class AudioProbe(Protocol):
    def probe(self, data: bytes) -> tuple[str, int | None]: ...  # (mime, duration_ms)


# ------------------------------------------------------------------ 网关（18-mediagen.md §3.2 / 02-llm.md，异步）
ProgressFn = Callable[[Progress], None]


class MediaGateway(Protocol):
    """``fireside_mediagen.MediaGateway`` 的子集。"""

    async def generate(
        self, req: GenerationRequest, on_progress: ProgressFn | None = None, *, timeout_s: float | None = None
    ) -> GenerationResult: ...
    def resolve_model(self, purpose: MediaPurpose | str, ctx: MediaCallContext) -> MediaModelSpec: ...


class MediaQuoteEstimator(Protocol):
    """``MediaGateway.quote``（零模型调用）。"""

    async def quote(
        self,
        purpose: MediaPurpose | str,
        options: Mapping[str, object],
        count: int,
        ctx: MediaCallContext,
        *,
        characters: int | None = None,
    ) -> MediaQuote: ...


class TextGateway(Protocol):
    """``fireside_llm.Gateway`` 的子集：仅 polish=true 时调用，purpose=media_prompt。"""

    async def call(
        self,
        purpose: Purpose | str,
        messages: Sequence[Message],
        *,
        ctx: CallContext,
        output_schema: type[BaseModel] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout_s: float | None = None,
    ) -> tuple[object, Usage]: ...  # 输出：output_schema 实例或文本


__all__ = [
    "ActView",
    "AudioProbe",
    "BlobStore",
    "ChannelView",
    "EventAuthorView",
    "EventContentView",
    "EventView",
    "GenerationJobRepository",
    "ImageProbe",
    "MediaActReader",
    "MediaActRecordReader",
    "MediaAssetRepository",
    "MediaBindingRepository",
    "MediaChannelReader",
    "MediaEventReader",
    "MediaGateway",
    "MediaQuoteEstimator",
    "MediaRepos",
    "MediaSeatReader",
    "ProgressFn",
    "SceneView",
    "SeatView",
    "StylePresetRepository",
    "TextGateway",
    "TransactionScope",
    "VoiceLineRepository",
    "VoiceProfileRepository",
]
