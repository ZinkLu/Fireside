"""import 的端口（11-import.md §3.1）。

world / channel / timeline 的写入直接调用它们的 application 用例（同一 uow）；本文件只声明需要注入的外部能力
与 uow 上的 ``imports`` 仓储。``ExchangeSchema`` 由 server 注入 ``fireside_export.ExchangeSchemaValidator``
（本包不 import fireside_export）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from fireside_kernel.uow import UnitOfWork

from fireside_import.domain.extraction import ExtractionContext, RulebookExtraction, SceneExtraction, SceneSpan
from fireside_import.domain.job import Chunk, ImportItem, ImportJob


class SchemaErrorLike(Protocol):
    json_path: str
    message: str


class ExchangeSchema(Protocol):
    def validate(self, doc: Mapping[str, Any]) -> Sequence[SchemaErrorLike]: ...


class Extractor(Protocol):
    def extract_rulebook(self, chunk_text: str, ctx: ExtractionContext) -> RulebookExtraction: ...
    def split_scenes(self, text: str) -> Sequence[SceneSpan]: ...
    def extract_scene(self, scene_text: str, ctx: ExtractionContext) -> SceneExtraction: ...


class PdfTextExtractor(Protocol):
    def extract(self, data: bytes) -> str: ...


class AssetRestorer(Protocol):
    """CONVENTIONS §5.7：由 ``fireside_media.application.restore.restore_imported_asset`` 实现（server 绑定 blobs）。"""

    def __call__(
        self,
        uow: Any,
        world_id: str,
        asset: dict[str, Any],
        data: bytes | None,
        *,
        import_job_id: str,
        id_remap: Mapping[str, str],
    ) -> str | None: ...


class FileStore(Protocol):
    """原件存放（``$FIRESIDE_HOME/imports/<job_id>/source.<ext>``）；LocalArtifactStore 满足。"""

    def put(self, job_id: str, filename: str, data: bytes, mime: str) -> str: ...
    def read(self, ref: str) -> bytes: ...


class ActRecordWriter(Protocol):
    """剧本导入写幕内容（数据属 rehearsal；由组合根 / 测试提供，本包不 import rehearsal）。"""

    def write(self, uow: Any, act_id: str, *, direction_text: str, present_seat_ids: Sequence[str]) -> None: ...


class ImportRepository(Protocol):
    def add_job(self, job: ImportJob) -> None: ...
    def get_job(self, job_id: str) -> ImportJob | None: ...
    def update_job(self, job: ImportJob) -> None: ...
    def list_jobs(self, *, status: str | None = None, world_id: str | None = None) -> Sequence[ImportJob]: ...
    def add_items(self, items: Sequence[ImportItem]) -> None: ...
    def get_item(self, item_id: str) -> ImportItem | None: ...
    def update_item(self, item: ImportItem) -> None: ...
    def list_items(
        self,
        job_id: str,
        *,
        status: str | None = None,
        kind: str | None = None,
        limit: int = 100,
        after_id: str | None = None,
    ) -> Sequence[ImportItem]: ...
    def items_by_dedupe(self, job_id: str, key: str) -> Sequence[ImportItem]: ...
    def count_items(self, job_id: str) -> Mapping[str, int]: ...
    def upsert_chunks(self, chunks: Sequence[Chunk]) -> None: ...
    def next_pending_chunk(self, job_id: str) -> Chunk | None: ...
    def mark_chunk(self, job_id: str, index: int, status: str, error: str | None = None) -> None: ...
    def chunks(self, job_id: str) -> Sequence[Chunk]: ...


class ImportUow(UnitOfWork, Protocol):
    imports: ImportRepository
    worlds: Any
    entities: Any
    facts: Any
    terminations: Any
