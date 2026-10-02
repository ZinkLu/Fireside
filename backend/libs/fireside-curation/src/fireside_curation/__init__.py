"""fireside-curation：候选决策、冲突、pick / promote / revise / retract、批注（design/10-backend/08-curation.md）。

依赖：kernel / world / channel / timeline。不 import 任何模型 SDK（语义冲突经端口注入）。
"""

from fireside_curation.application.annotations import create_annotation, list_annotations, update_annotation
from fireside_curation.application.decisions import adopt, discard, resolve
from fireside_curation.application.facts import pick, promote, retract, revise
from fireside_curation.application.materialize import clear_act_decisions, materialize_adopted
from fireside_curation.application.null_adapters import NullRetrieval, NullSemanticConflictJudge
from fireside_curation.application.queries import list_candidates, list_conflicts
from fireside_curation.application.register import detect_conflicts, register_candidates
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
    "adopt",
    "author_role_of",
    "clear_act_decisions",
    "create_annotation",
    "default_knowledge",
    "default_known_by",
    "default_layer",
    "detect_conflicts",
    "discard",
    "list_annotations",
    "list_candidates",
    "list_conflicts",
    "materialize_adopted",
    "pick",
    "promote",
    "register_candidates",
    "resolve",
    "retract",
    "revise",
    "single_valued_contradictions",
    "structural_conflicts",
    "update_annotation",
]
