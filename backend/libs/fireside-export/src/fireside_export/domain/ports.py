"""export 的端口（10-export.md §3.1）。

world / channel / timeline 的查询经注入的仓储与它们的 Service 完成（仓储声明见 ``ExportRepos``）；
rehearsal 的 ``ActRecord``（``act_records.by_ids``）、curation 的批注（``annotations.for_acts``）、
media 的素材清单（``media_assets.assets_for_export``）只按 CONVENTIONS §5 钉死的方法名读取，
本包不 import rehearsal / curation / media——读到的对象按下面的只读 ``Protocol``（``*View``）结构化地使用。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO, ClassVar, Literal, Protocol

from fireside_channel.domain.ports import ChannelRepos
from fireside_kernel.blobs import BlobRef
from fireside_kernel.ids import (
    ActId,
    AnnotationId,
    ChannelId,
    EntityId,
    EventId,
    ExportId,
    FactId,
    MediaAssetId,
    SeatId,
    WorldId,
)
from fireside_timeline.domain.ports import TimelineRepos
from fireside_world.domain.ports import EntityRepository, FactRepository, TerminationRepository, WorldRepository

from fireside_export.domain.job import ExportJob, ExportOptions, ExportStatus, IncludeMedia
from fireside_export.domain.tree import RenderTree

#: 交换文档（30-contracts/03-exchange-schema）：线上格式，只在序列化边界以 JSON 对象（dict）出现。
ExchangeDocument = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class Artifact:
    mime: str
    filename: str
    data: bytes


class ArtifactStore(Protocol):
    """``$FIRESIDE_HOME/exports/<job_id>/``；实现 ``fireside_store.files.artifacts.LocalArtifactStore``。

    方法是同步的文件 IO：用例一律经 ``asyncio.to_thread`` 调用，不在事件循环里直接读写。
    """

    # 导出与作品发布共用此端口；目录键可能是 ExportId 或 WorkVersionId。
    def put(self, job_id: str, filename: str, data: bytes, mime: str) -> str: ...
    def open(self, ref: str) -> BinaryIO: ...
    def size(self, ref: str) -> int: ...
    def exists(self, ref: str) -> bool: ...
    def read(self, ref: str) -> bytes: ...


class BlobReader(Protocol):
    """bundle 打包素材字节用（``kernel.BlobStore`` 的只读子集；同步，由渲染线程调用）。"""

    def read(self, ref: BlobRef) -> bytes: ...


@dataclass(frozen=True, kw_only=True)
class ProseBlock:
    anchor_ids: tuple[str, ...]
    text: str
    kind: Literal["paragraph", "narration"] = "paragraph"


class ProseGateway(Protocol):
    """仅 ``prose_polish=true`` 时被调用；实现固定 purpose=render_prose，并把 job_id 带入账本归因（INV-9）。

    会调用模型：调用方保证不在写事务内。
    """

    async def polish(self, blocks: Sequence[ProseBlock], *, job_id: ExportId) -> Sequence[ProseBlock]: ...


class Renderer(Protocol):
    """渲染器：``render`` 是 async——实现应把 CPU / 阻塞部分（zip、PDF、模板）放进 ``asyncio.to_thread``。"""

    format: ClassVar[str]
    mime: ClassVar[str]
    extension: ClassVar[str]
    is_async: ClassVar[bool]
    needs_tree: ClassVar[bool]

    async def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact: ...


class ExportJobRepository(Protocol):
    async def add(self, job: ExportJob) -> None: ...
    async def get(self, job_id: ExportId) -> ExportJob | None: ...
    async def update(self, job: ExportJob) -> None: ...
    async def delete(self, job_id: ExportId) -> None: ...
    async def list(self, *, status: ExportStatus | None = None, limit: int = 100) -> Sequence[ExportJob]: ...


# ====================================================================== 只读视图（别的上下文的领域对象）
class DirectionView(Protocol):
    @property
    def text(self) -> str: ...
    @property
    def granularity(self) -> str: ...


class AchievementView(Protocol):
    @property
    def goal(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def evidence_event_ids(self) -> Sequence[EventId]: ...


class DeviationView(Protocol):
    @property
    def kind(self) -> str: ...
    @property
    def text(self) -> str: ...
    @property
    def evidence_event_ids(self) -> Sequence[EventId]: ...
    @property
    def disposition(self) -> str | None: ...


class SummaryView(Protocol):
    @property
    def achievement(self) -> Sequence[AchievementView]: ...
    @property
    def deviations(self) -> Sequence[DeviationView]: ...


class UsageView(Protocol):
    @property
    def tokens_in(self) -> int: ...
    @property
    def tokens_out(self) -> int: ...
    @property
    def cost_usd_micros(self) -> int: ...


class ActRecordView(Protocol):
    """``fireside_rehearsal.domain.model.ActRecord`` 的只读子集。"""

    @property
    def act_id(self) -> ActId: ...
    @property
    def direction(self) -> DirectionView | None: ...
    @property
    def present_seat_ids(self) -> Sequence[SeatId]: ...
    @property
    def summary(self) -> SummaryView | None: ...
    @property
    def usage(self) -> UsageView: ...


class ActRecordReader(Protocol):
    async def by_ids(self, act_ids: Sequence[ActId]) -> Mapping[ActId, ActRecordView]: ...


class AnnotationRefsView(Protocol):
    @property
    def event_ids(self) -> Sequence[EventId]: ...
    @property
    def fact_ids(self) -> Sequence[FactId]: ...


class AnnotationView(Protocol):
    """``fireside_curation.domain.annotation.Annotation`` 的只读子集。"""

    @property
    def id(self) -> AnnotationId: ...
    @property
    def act_id(self) -> ActId: ...
    @property
    def kind(self) -> str: ...
    @property
    def text(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def refs(self) -> AnnotationRefsView: ...
    @property
    def resolved_act_id(self) -> ActId | None: ...


class AnnotationReader(Protocol):
    async def for_acts(self, channel_id: ChannelId, act_ids: Sequence[ActId]) -> Sequence[AnnotationView]: ...


class KnowledgeView(Protocol):
    @property
    def scope(self) -> str: ...
    @property
    def known_by(self) -> Sequence[EntityId]: ...


class ExportBindingView(Protocol):
    """素材绑定（30-contracts/03 §7 ``assets[].bindings[]``）。"""

    @property
    def target_kind(self) -> str: ...
    @property
    def target_id(self) -> str: ...
    @property
    def slot(self) -> str: ...
    @property
    def sort_order(self) -> int: ...
    @property
    def knowledge(self) -> KnowledgeView | None: ...


class ExportAssetView(Protocol):
    """``fireside_media`` 的 ``ExportAsset``：30-contracts/03 §7 的素材条目 + 内部 ``blob_ref``。

    ``provenance`` 已是导出形态（本地 id 已去掉）：一个 JSON 对象（``Mapping``），或一个 JSON 形态与之相同的
    dataclass / Pydantic 模型——本包按 JSON 原样写进交换文档。
    """

    @property
    def id(self) -> MediaAssetId: ...
    @property
    def kind(self) -> str: ...
    @property
    def role(self) -> str: ...
    @property
    def mime(self) -> str: ...
    @property
    def sha256(self) -> str: ...
    @property
    def size_bytes(self) -> int: ...
    @property
    def width(self) -> int | None: ...
    @property
    def height(self) -> int | None: ...
    @property
    def duration_ms(self) -> int | None: ...
    @property
    def filename(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def caption(self) -> str | None: ...
    @property
    def tags(self) -> Sequence[str]: ...
    @property
    def provenance(self) -> object: ...
    @property
    def bindings(self) -> Sequence[ExportBindingView]: ...
    @property
    def blob_ref(self) -> str: ...


class MediaExportReader(Protocol):
    async def assets_for_export(
        self,
        world_id: WorldId,
        *,
        act_ids: Sequence[ActId] = (),
        channel_id: ChannelId | None = None,
        include: IncludeMedia = "all",
    ) -> Sequence[ExportAssetView]: ...


class ExportRepos(TimelineRepos, ChannelRepos, Protocol):
    """export 读取的仓储（``fireside_store.SqlRepositories`` 结构化满足）。

    每个属性的返回类型由 ``fireside_store.bindings`` 绑定到同名仓储，Service 直接把它们写成字段。
    """

    @property
    def worlds(self) -> WorldRepository: ...
    @property
    def entities(self) -> EntityRepository: ...
    @property
    def facts(self) -> FactRepository: ...
    @property
    def terminations(self) -> TerminationRepository: ...
    @property
    def act_records(self) -> ActRecordReader: ...
    @property
    def annotations(self) -> AnnotationReader: ...
    @property
    def media_assets(self) -> MediaExportReader: ...
    @property
    def exports(self) -> ExportJobRepository: ...
