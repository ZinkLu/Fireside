"""fireside-import：模组装载、规则书导入、剧本导入（design/10-backend/11-import.md）。

导入产物 ``provenance = {kind: import, author_role: importer}``：世界层零判断（INV-5）。模组装载零模型调用，
绝不产生 event / 终止记录（INV-4）。交换文档校验经注入的 ``ExchangeSchema`` 端口（本包不 import fireside_export）。
长时间的模型调用全部发生在写事务之外：runner 显式拿 ``uow_factory``，按"只读取数 → 抽取 → 短写事务"步进。
"""

from fireside_import.application.llm_extractor import LlmExtractor
from fireside_import.application.module_loader import LoadResult, check_document, load_module
from fireside_import.application.registry import ImporterRegistry
from fireside_import.application.review import ImportView, accept_items, get_import, reject_items
from fireside_import.application.rulebook import (
    ChunkSpec,
    RulebookImporter,
    check_upload,
    split_chunks,
    start_rulebook_import,
)
from fireside_import.application.runner import continue_import, jobs_to_resume, resume_import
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
    "ImportConfig",
    "ImportItem",
    "ImportJob",
    "ImportStats",
    "ImportView",
    "ImporterRegistry",
    "LlmExtractor",
    "LoadResult",
    "PdfTextExtractor",
    "ProposedEntity",
    "ProposedFact",
    "RulebookExtraction",
    "RulebookImporter",
    "SceneExtraction",
    "SceneSpan",
    "ScriptImporter",
    "SelfCheck",
    "StructuredByName",
    "accept_items",
    "check_document",
    "check_upload",
    "continue_import",
    "decode_text",
    "entity_dedupe_key",
    "fact_dedupe_key",
    "get_import",
    "jobs_to_resume",
    "load_module",
    "reject_items",
    "resume_import",
    "split_chunks",
    "split_scenes_by_rules",
    "start_rulebook_import",
]
