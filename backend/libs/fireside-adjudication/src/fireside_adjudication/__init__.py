"""fireside-adjudication：规则引擎端口与缺省系统中立 d20（design/10-backend/12-adjudication.md）。

依赖：kernel / world / channel。过程进裁定子场次（受众仅驱动席），结果进公屏；受众由 channel 计算。
"""

from fireside_adjudication.application.adjudicate import adjudicate, manual_adjudicate
from fireside_adjudication.application.registry import DEFAULT_ENGINES, ENTRY_POINT_GROUP, EngineRegistry
from fireside_adjudication.config import AdjudicationConfig
from fireside_adjudication.domain.errors import AdjudicationFailed, PermissionMatrixViolation
from fireside_adjudication.domain.model import Adjudication, Breakdown, CheckRequest, CheckResult, Modifier
from fireside_adjudication.domain.phrasing import margin_band, phrase_result, render_process
from fireside_adjudication.domain.ports import Rng, RulesEngine, SeededRng, SystemRng, seed_for
from fireside_adjudication.engines.generic_d20 import GenericD20Engine
from fireside_adjudication.engines.manual import ManualEngine

__all__ = [
    "DEFAULT_ENGINES",
    "ENTRY_POINT_GROUP",
    "AdjudicationConfig",
    "Adjudication",
    "AdjudicationFailed",
    "Breakdown",
    "CheckRequest",
    "CheckResult",
    "EngineRegistry",
    "GenericD20Engine",
    "ManualEngine",
    "Modifier",
    "PermissionMatrixViolation",
    "Rng",
    "RulesEngine",
    "SeededRng",
    "SystemRng",
    "adjudicate",
    "manual_adjudicate",
    "margin_band",
    "phrase_result",
    "render_process",
    "seed_for",
]
