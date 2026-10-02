"""用例共享的读取与草稿辅助。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_timeline.application import service as tl
from fireside_timeline.domain.model import Act
from fireside_world.domain.model import Knowledge

from fireside_curation.domain.annotation import Annotation
from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict

logger = logging.getLogger(__name__)


def get_candidate(uow: Any, candidate_id: str) -> FactCandidate:
    c = uow.candidates.get(candidate_id)
    if c is None:
        raise NotFound("candidate", candidate_id)
    return c


def get_conflict(uow: Any, conflict_id: str) -> Conflict:
    k = uow.conflicts.get(conflict_id)
    if k is None:
        raise NotFound("conflict", conflict_id)
    return k


def get_annotation(uow: Any, annotation_id: str) -> Annotation:
    a = uow.annotations.get(annotation_id)
    if a is None:
        raise NotFound("annotation", annotation_id)
    return a


def ensure_draft(uow: Any, branch_id: str) -> tuple[Act, bool]:
    """分支已有草稿 → 用之；否则开一幕整理草稿（reason="tidy"，D-014）。返回 (草稿, 是否新开)。"""
    b = tl.get_branch(uow, branch_id)
    if b.draft_act_id:
        logger.debug("ensure_draft reuse branch=%s draft=%s", branch_id, b.draft_act_id)
        return tl.get_act(uow, b.draft_act_id), False
    act = tl.open_draft(uow, branch_id, reason="tidy", force=True)
    logger.info("tidy draft opened branch=%s act=%s", branch_id, act.id)
    return act, True


def decision_target(uow: Any, c: FactCandidate) -> tuple[str, bool, bool]:
    """决策的物化目标幕：草稿期 = 候选所在幕；幕已定稿 = 其创建分支的草稿（无则开整理草稿）。

    返回 (目标幕 id, 是否迟采纳, 是否新开了整理草稿)。已有决策且其目标仍是草稿时沿用。
    """
    act = tl.get_act(uow, c.act_id)
    if act.status == "draft":
        return act.id, False, False
    if act.status != "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经弃掉了", {"act_id": act.id})
    if c.decision is not None and c.decision.materialize_in_act_id != act.id:
        prev = uow.acts.get(c.decision.materialize_in_act_id)
        if prev is not None and prev.status == "draft":
            return prev.id, True, False
    target, opened = ensure_draft(uow, act.branch_id)
    return target.id, True, opened


def validate_knowledge(uow: Any, world_id: str, k: Knowledge) -> Knowledge:
    """尽早拦下非法的知晓者（定稿时 world 还会再校验一次）。"""
    if k.scope == "common":
        if k.known_by:
            raise ValidationError("公共知识不需要列出知晓者", {"known_by": list(k.known_by)})
        return k
    if k.scope != "secret":
        raise ValidationError("未知的知晓范围", {"scope": k.scope})
    known = tuple(dict.fromkeys(k.known_by))
    for eid in known:
        e = uow.entities.get(eid)
        if e is None or e.world_id != world_id or e.kind != "character":
            raise ValidationError("知晓者必须是本世界的人物", {"entity_id": eid})
    return Knowledge(scope="secret", known_by=known)
