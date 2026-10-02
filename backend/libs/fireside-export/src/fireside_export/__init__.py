"""fireside-export：投影（模组 / 剧本）、交换 schema、渲染器（design/10-backend/10-export.md）。

依赖：kernel / world / channel / timeline（application 查询）；rehearsal / curation / media 的数据只按
CONVENTIONS §5 钉死的仓储方法名读取（只读 Protocol 视图），不 import 这些包。全部用例 ``async``。
结构决策零模型调用；``prose_polish`` 是唯一的模型介入点。
"""

from fireside_export.application.compose import compose_tree
from fireside_export.application.llm_prose import LlmProseGateway
from fireside_export.application.polish import PolishResult, polish_tree
from fireside_export.application.projections import (
    BornInfo,
    FactOnLineage,
    ModuleInputs,
    ScriptInputs,
    build_module_document,
    build_script_document,
    facts_on_lineage,
    gather_module,
    gather_script,
)
from fireside_export.application.registry import RendererRegistry
from fireside_export.application.use_cases import (
    BuiltDocument,
    Download,
    build_document,
    create_export,
    get_export,
    interrupt_unfinished,
    open_download,
    preview_export,
    render_export,
)
from fireside_export.config import ExportConfig
from fireside_export.domain.errors import ExportFailed, UnknownFormat
from fireside_export.domain.job import (
    ArtifactInfo,
    ExportError,
    ExportJob,
    ExportKind,
    ExportOptions,
    ExportSnapshot,
    ExportTarget,
)
from fireside_export.domain.ports import (
    Artifact,
    ArtifactStore,
    ExchangeDocument,
    ExportAssetView,
    ExportRepos,
    ProseBlock,
    ProseGateway,
    Renderer,
)
from fireside_export.domain.tree import Anchor, RenderTree, Section
from fireside_export.schema import EXCHANGE_VERSION, ExchangeSchemaValidator, SchemaError, validate_exchange

__all__ = [
    "EXCHANGE_VERSION",
    "Anchor",
    "Artifact",
    "ArtifactInfo",
    "ArtifactStore",
    "BornInfo",
    "BuiltDocument",
    "Download",
    "ExchangeDocument",
    "ExchangeSchemaValidator",
    "ExportConfig",
    "ExportAssetView",
    "ExportError",
    "ExportFailed",
    "ExportJob",
    "ExportKind",
    "ExportOptions",
    "ExportRepos",
    "ExportSnapshot",
    "ExportTarget",
    "FactOnLineage",
    "LlmProseGateway",
    "ModuleInputs",
    "PolishResult",
    "ProseBlock",
    "ProseGateway",
    "RenderTree",
    "Renderer",
    "RendererRegistry",
    "SchemaError",
    "ScriptInputs",
    "Section",
    "UnknownFormat",
    "build_document",
    "build_module_document",
    "build_script_document",
    "compose_tree",
    "create_export",
    "facts_on_lineage",
    "gather_module",
    "gather_script",
    "get_export",
    "interrupt_unfinished",
    "open_download",
    "polish_tree",
    "preview_export",
    "render_export",
    "validate_exchange",
]
