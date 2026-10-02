"""用例共享的读取与草稿辅助。"""

from __future__ import annotations

import logging
from typing import cast

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_timeline.application import service as tl
from fireside_timeline.domain.model import Act
from fireside_world.domain.model import Knowledge
from fireside_world.domain.ports import WorldRepos

from fireside_curation.domain.annotation import Annotation
from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict
from fireside_curation.domain.ports import CurationRepos

logger = logging.getLogger(__name__)


def world_view(repos: CurationRepos) -> WorldRepos:
    """同一个仓储容器，以 world 用例的端口类型交出去（``acts`` 的声明与 timeline 不同，静态上需要显式转换）。"""
    return cast("WorldRepos", repos)


async def get_candidate(repos: CurationRepos, candidate_id: str) -> FactCandidate:
    c = await repos.candidates.get(candidate_id)
    if c is None:
        raise NotFound("candidate", candidate_id)
    return c


async def get_conflict(repos: CurationRepos, conflict_id: str) -> Conflict:
    k = await repos.conflicts.get(conflict_id)
    if k is None:
        raise NotFound("conflict", conflict_id)
    return k


async def get_annotation(repos: CurationRepos, annotation_id: str) -> Annotation:
    a = await repos.annotations.get(annotation_id)
    if a is None:
        raise NotFound("annotation", annotation_id)
    return a


async def ensure_draft(repos: CurationRepos, branch_id: str) -> tuple[Act, bool]:
    """分支已有草稿 → 用之；否则开一幕整理草稿（reason="tidy"，D-014）。返回 (草稿, 是否新开)。"""
    b = await tl.get_branch(repos, branch_id)
    if b.draft_act_id:
        logger.debug("ensure_draft reuse branch=%s draft=%s", branch_id, b.draft_act_id)
        return await tl.get_act(repos, b.draft_act_id), False
    act = await tl.open_draft(repos, branch_id, reason="tidy", force=True)
    logger.info("tidy draft opened branch=%s act=%s", branch_id, act.id)
    return act, True


async def decision_target(repos: CurationRepos, c: FactCandidate) -> tuple[str, bool, bool]:
    """决策的物化目标幕：草稿期 = 候选所在幕；幕已定稿 = 其创建分支的草稿（无则开整理草稿）。

    返回 (目标幕 id, 是否迟采纳, 是否新开了整理草稿)。已有决策且其目标仍是草稿时沿用。
    """
    act = await tl.get_act(repos, c.act_id)
    if act.status == "draft":
        return act.id, False, False
    if act.status != "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经弃掉了", {"act_id": act.id})
    if c.decision is not None and c.decision.materialize_in_act_id != act.id:
        prev = await repos.acts.get(c.decision.materialize_in_act_id)
        if prev is not None and prev.status == "draft":
            logger.debug("decision target reuse previous draft=%s candidate=%s", prev.id, c.id)
            return prev.id, True, False
    target, opened = await ensure_draft(repos, act.branch_id)
    return target.id, True, opened


async def validate_knowledge(repos: CurationRepos, world_id: str, k: Knowledge) -> Knowledge:
    """尽早拦下非法的知晓者（定稿时 world 还会再校验一次）。"""
    if k.scope == "common":
        if k.known_by:
            raise ValidationError("公共知识不需要列出知晓者", {"known_by": list(k.known_by)})
        return k
    if k.scope != "secret":
        raise ValidationError("未知的知晓范围", {"scope": k.scope})
    known = tuple(dict.fromkeys(k.known_by))
    for eid in known:
        e = await repos.entities.get(eid)
        if e is None or e.world_id != world_id or e.kind != "character":
            raise ValidationError("知晓者必须是本世界的人物", {"entity_id": eid})
    return Knowledge(scope="secret", known_by=known)
