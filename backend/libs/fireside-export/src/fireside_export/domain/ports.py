"""export 的端口（10-export.md §3.1）。

实施取舍：world / channel / timeline 的查询直接通过 ``uow`` 上的仓储（结构化子类型，见 ``ExportUow``）完成；
rehearsal 的 ``ActRecord``（``uow.act_records.export_view``）、curation 的批注（``uow.annotations.for_acts``）、
media 的素材清单（``uow.media_assets.assets_for_export``）都只按 CONVENTIONS §5.7 钉死的方法名读取，
本包不 import rehearsal / media。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO, ClassVar, Protocol

from fireside_kernel.uow import UnitOfWork

from fireside_export.domain.job import ExportJob, ExportOptions
from fireside_export.domain.tree import RenderTree

ExchangeDocument = dict[str, Any]


@dataclass(frozen=True, kw_only=True)
class Artifact:
    mime: str
    filename: str
    data: bytes


class ArtifactStore(Protocol):
    """``$FIRESIDE_HOME/exports/<job_id>/``；实现 ``fireside_store.files.artifacts.LocalArtifactStore``。"""

    def put(self, job_id: str, filename: str, data: bytes, mime: str) -> str: ...
    def open(self, ref: str) -> BinaryIO: ...
    def size(self, ref: str) -> int: ...
    def exists(self, ref: str) -> bool: ...
    def read(self, ref: str) -> bytes: ...


@dataclass(frozen=True, kw_only=True)
class ProseBlock:
    anchor_ids: tuple[str, ...]
    text: str
    kind: str = "paragraph"  # paragraph | narration


class ProseGateway(Protocol):
    """仅 ``prose_polish=true`` 时被调用；实现固定 purpose=render_prose，并把 job_id 带入账本归因（INV-9）。"""

    def polish(self, blocks: Sequence[ProseBlock], *, job_id: str) -> Sequence[ProseBlock]: ...


class Renderer(Protocol):
    format: ClassVar[str]
    mime: ClassVar[str]
    extension: ClassVar[str]
    is_async: ClassVar[bool]
    needs_tree: ClassVar[bool]

    def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact: ...


class ExportJobRepository(Protocol):
    def add(self, job: ExportJob) -> None: ...
    def get(self, job_id: str) -> ExportJob | None: ...
    def update(self, job: ExportJob) -> None: ...
    def list(self, *, status: str | None = None, limit: int = 100) -> Sequence[ExportJob]: ...


class ActRecordExportView(Protocol):
    def export_view(self, act_ids: Sequence[str]) -> Mapping[str, Mapping[str, Any]]: ...


class ExportUow(UnitOfWork, Protocol):
    """export 读取的 uow 属性（store 的 UoW 结构化满足）。"""

    worlds: Any
    entities: Any
    facts: Any
    terminations: Any
    acts: Any
    branches: Any
    timelines: Any
    channels: Any
    seats: Any
    sub_channels: Any
    events: Any
    act_records: ActRecordExportView
    exports: ExportJobRepository
