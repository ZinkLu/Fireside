"""fireside-import：模组装载、规则书导入、剧本导入（design/10-backend/11-import.md）。

导入产物 ``provenance = {kind: import, author_role: importer}``：世界层零判断（INV-5）。模组装载零模型调用，
绝不产生 event / 终止记录（INV-4）。交换文档校验经注入的 ``ExchangeSchema`` 端口（本包不 import fireside_export）。
长时间的模型调用全部发生在写事务之外：导入器持有 ``TransactionScope``，按"只读取数 → 抽取 → 短写事务"步进。
全部用例是 Service（``ModuleLoaderService`` / ``RulebookImportService`` / ``ImportReviewService`` /
``ImportRunnerService``，导入器 ``RulebookImporter`` / ``ScriptImporter``）的 ``async`` 方法，依赖由 IoC 注入。
"""

from fireside_import.application.common import ImportCommonService
from fireside_import.application.llm_extractor import LlmExtractor
from fireside_import.application.module_loader import LoadResult, ModuleLoaderService, check_document
from fireside_import.application.registry import ImporterRegistry
from fireside_import.application.review import ImportReviewService, ImportView
from fireside_import.application.rulebook import (
    ChunkSpec,
    RulebookImporter,
    RulebookImportService,
    check_upload,
    split_chunks,
)
from fireside_import.application.runner import ImportRunnerService, Steppable
from fireside_import.application.script import ScriptImporter, split_scenes_by_rules
from fireside_import.config import ImportConfig
from fireside_import.domain.extraction import (
    ExtractionContext,
    RulebookExtraction,
    SceneExtraction,
    SceneSpan,
)
from fireside_import.domain.job import (
    Chunk,
    ImportItem,
    ImportJob,
    ImportStats,
    ItemCounts,
    ProposedEntity,
    ProposedFact,
    SelfCheck,
    StructuredByName,
)
from fireside_import.domain.normalize import decode_text, entity_dedupe_key, fact_dedupe_key
from fireside_import.domain.ports import (
    ActRecordWriter,
    AssetRestorer,
    ExchangeSchema,
    Extractor,
    FileStore,
    ImportRepos,
    PdfTextExtractor,
)

__all__ = [
    "ActRecordWriter",
    "AssetRestorer",
    "Chunk",
    "ChunkSpec",
    "ExchangeSchema",
    "ExtractionContext",
    "Extractor",
    "FileStore",
    "ImportCommonService",
    "ImportConfig",
    "ImportItem",
    "ImportJob",
    "ImportRepos",
    "ImportReviewService",
    "ImportRunnerService",
    "ImportStats",
    "ImportView",
    "ImporterRegistry",
    "ItemCounts",
    "LlmExtractor",
    "LoadResult",
    "ModuleLoaderService",
    "PdfTextExtractor",
    "ProposedEntity",
    "ProposedFact",
    "RulebookExtraction",
    "RulebookImportService",
    "RulebookImporter",
    "SceneExtraction",
    "SceneSpan",
    "ScriptImporter",
    "SelfCheck",
    "Steppable",
    "StructuredByName",
    "check_document",
    "check_upload",
    "decode_text",
    "entity_dedupe_key",
    "fact_dedupe_key",
    "split_chunks",
    "split_scenes_by_rules",
]
