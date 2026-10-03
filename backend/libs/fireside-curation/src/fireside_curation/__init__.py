"""fireside-curation：候选决策、冲突、pick / promote / revise / retract、批注（design/10-backend/08-curation.md）。

依赖：kernel / world / channel / timeline。不 import 任何模型 SDK（语义冲突经端口注入）。
"""

from fireside_curation.application import (
    AnnotationService,
    CandidateRegisterService,
    CurationCommonService,
    CurationFactService,
    CurationQueryService,
    DecisionService,
    MaterializeService,
    NullRetrieval,
    NullSemanticConflictJudge,
)
from fireside_curation.domain.annotation import Annotation, AnnotationRefs
from fireside_curation.domain.candidate import CandidateDraft, Decision, FactCandidate
from fireside_curation.domain.conflict import SINGLE_VALUED, Conflict, Resolution
from fireside_curation.domain.ports import CurationRepos, Retrieval, SemanticConflictJudge, SemanticVerdict
from fireside_curation.domain.provenance_rules import (
    CandidateRejected,
    author_role_of,
    default_knowledge,
    default_known_by,
    default_layer,
)
from fireside_curation.domain.results import AdoptResult, Materialized, PickResult, ResolveResult
from fireside_curation.domain.structural import single_valued_contradictions, structural_conflicts

__all__ = [
    "AnnotationService",
    "CandidateRegisterService",
    "CurationCommonService",
    "CurationFactService",
    "CurationQueryService",
    "DecisionService",
    "MaterializeService",
    "SINGLE_VALUED",
    "AdoptResult",
    "Annotation",
    "AnnotationRefs",
    "CandidateDraft",
    "CandidateRejected",
    "Conflict",
    "CurationRepos",
    "Decision",
    "FactCandidate",
    "Materialized",
    "NullRetrieval",
    "NullSemanticConflictJudge",
    "PickResult",
    "Resolution",
    "ResolveResult",
    "Retrieval",
    "SemanticConflictJudge",
    "SemanticVerdict",
    "author_role_of",
    "default_knowledge",
    "default_known_by",
    "default_layer",
    "single_valued_contradictions",
    "structural_conflicts",
]
