"""import 的端口（11-import.md §3.1）。

world / channel / timeline 的写入调用它们的 Service；本文件声明需要注入的外部能力与 ``imports`` 仓储。
``ExchangeSchema`` 由 server 注入 ``fireside_export.ExchangeSchemaValidator``
（本包不 import fireside_export）。会调用模型或访问数据库的端口一律 ``async``。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from fireside_channel.domain.ports import ChannelRepos
from fireside_kernel.ids import ActId, ImportId, ImportItemId, MediaAssetId, SeatId, WorldId
from fireside_timeline.domain.ports import TimelineRepos
from fireside_world.domain.ports import EntityRepository, FactRepository, TerminationRepository, WorldRepository

from fireside_import.domain.extraction import ExtractionContext, RulebookExtraction, SceneExtraction, SceneSpan
from fireside_import.domain.job import (
    Chunk,
    ChunkStatus,
    ImportItem,
    ImportJob,
    ImportStatus,
    ItemCounts,
    ItemKind,
    ItemStatus,
)


class SchemaErrorLike(Protocol):
    @property
    def json_path(self) -> str: ...
    @property
    def message(self) -> str: ...


class ExchangeSchema(Protocol):
    """交换文档校验（纯 CPU，同步）。"""

    def validate(self, doc: Mapping[str, Any]) -> Sequence[SchemaErrorLike]: ...  # 交换文档：开放 JSON 对象


class Extractor(Protocol):
    """模型抽取（会调用模型）：调用方保证不在写事务内。"""

    async def extract_rulebook(self, chunk_text: str, ctx: ExtractionContext) -> RulebookExtraction: ...
    async def split_scenes(self, text: str) -> Sequence[SceneSpan]: ...
    async def extract_scene(self, scene_text: str, ctx: ExtractionContext) -> SceneExtraction: ...


class PdfTextExtractor(Protocol):
    """PDF → 文本（同步 CPU / IO；用例经 ``asyncio.to_thread`` 调用）。"""

    def extract(self, data: bytes) -> str: ...


class AssetRestorer(Protocol):
    """还原一条导入素材（CONVENTIONS §5.7）：由 ``fireside_media`` 的 ``MediaRestoreService.restore_imported_asset``
    实现，组合根把那个方法交进来（进程级单例）。
    返回新（或去重命中的既有）资产 id；缺字节 / 不合规返回 None。

    ``asset`` 是交换文档里 ``assets[]`` 的一条（线上格式，已过 schema 校验）：素材条目的形状归 media 所有，
    由 ``fireside_media.ExportAsset.from_document`` 解析成有类型的记录——本包不重复建模。
    在调用方的写事务里执行（与世界、设定同一事务）；不调用模型。
    """

    async def __call__(
        self,
        world_id: WorldId,
        asset: Mapping[str, Any],
        data: bytes | None,
        *,
        import_job_id: ImportId,
        id_remap: Mapping[str, str],
    ) -> MediaAssetId | None: ...


class FileStore(Protocol):
    """原件存放（``$FIRESIDE_HOME/imports/<job_id>/source.<ext>``）；LocalArtifactStore 满足。

    同步文件 IO：用例经 ``asyncio.to_thread`` 调用。
    """

    def put(self, job_id: ImportId, filename: str, data: bytes, mime: str) -> str: ...
    def read(self, ref: str) -> bytes: ...


class ActRecordWriter(Protocol):
    """剧本导入写幕内容（数据属 rehearsal；由组合根 / 测试提供，本包不 import rehearsal）。"""

    async def write(self, act_id: ActId, *, direction_text: str, present_seat_ids: Sequence[SeatId]) -> None: ...


class ImportRepository(Protocol):
    async def add_job(self, job: ImportJob) -> None: ...
    async def get_job(self, job_id: ImportId) -> ImportJob | None: ...
    async def update_job(self, job: ImportJob) -> None: ...
    async def list_jobs(
        self, *, status: ImportStatus | None = None, world_id: WorldId | None = None
    ) -> Sequence[ImportJob]: ...
    async def add_items(self, items: Sequence[ImportItem]) -> None: ...
    async def get_item(self, item_id: ImportItemId) -> ImportItem | None: ...
    async def update_item(self, item: ImportItem) -> None: ...
    async def list_items(
        self,
        job_id: ImportId,
        *,
        status: ItemStatus | None = None,
        kind: ItemKind | None = None,
        limit: int = 100,
        after_id: ImportItemId | None = None,
    ) -> Sequence[ImportItem]: ...
    async def items_by_dedupe(self, job_id: ImportId, key: str) -> Sequence[ImportItem]: ...
    async def count_items(self, job_id: ImportId) -> ItemCounts: ...
    async def upsert_chunks(self, chunks: Sequence[Chunk]) -> None: ...
    async def next_pending_chunk(self, job_id: ImportId) -> Chunk | None: ...
    async def mark_chunk(self, job_id: ImportId, index: int, status: ChunkStatus, error: str | None = None) -> None: ...
    async def chunks(self, job_id: ImportId) -> Sequence[Chunk]: ...


class ImportRepos(TimelineRepos, ChannelRepos, Protocol):
    """import 读写的仓储（``fireside_store.SqlRepositories`` 结构化满足）。

    每个属性的返回类型由 ``fireside_store.bindings`` 绑定到同名仓储，Service 直接把它们写成字段。
    """

    @property
    def imports(self) -> ImportRepository: ...
    @property
    def worlds(self) -> WorldRepository: ...
    @property
    def entities(self) -> EntityRepository: ...
    @property
    def facts(self) -> FactRepository: ...
    @property
    def terminations(self) -> TerminationRepository: ...
