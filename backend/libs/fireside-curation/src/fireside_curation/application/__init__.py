"""curation 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service。"""

from fireside_curation.application._common import CurationCommonService
from fireside_curation.application.annotations import AnnotationService
from fireside_curation.application.decisions import DecisionService
from fireside_curation.application.facts import CurationFactService
from fireside_curation.application.materialize import MaterializeService
from fireside_curation.application.null_adapters import NullRetrieval, NullSemanticConflictJudge
from fireside_curation.application.queries import CurationQueryService
from fireside_curation.application.register import CandidateRegisterService

__all__ = [
    "AnnotationService",
    "CandidateRegisterService",
    "CurationCommonService",
    "CurationFactService",
    "CurationQueryService",
    "DecisionService",
    "MaterializeService",
    "NullRetrieval",
    "NullSemanticConflictJudge",
]
