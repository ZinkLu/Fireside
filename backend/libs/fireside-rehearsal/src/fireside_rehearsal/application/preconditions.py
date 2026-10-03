"""前置条件：``capabilities.blockers`` 与 409 同源（AC-SRV-02）。同一函数被用例执行时抛出第一条。"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed
from fireside_world.domain.predicates import single_value_slot

logger = logging.getLogger(__name__)

Intent = Literal["run", "commit", "redo"]


async def check(repos: Any, act_id: str, intent: Intent) -> list[DomainError]:
    errs: list[DomainError] = []
    act = await repos.acts.get(act_id)
    if act is None:
        return [DomainError(ErrorCode.E_NOT_FOUND, "幕不存在")]
    if act.status != "draft":
        errs.append(PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿"))
        return errs
    active = await repos.runs.active_for_branch(act.branch_id)
    if active is not None:
        errs.append(PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"run_id": active.id}))
    rec = await repos.act_records.get(act_id)
    kind = rec.kind if rec else "tidy"
    if intent == "run":
        errs += _run_blockers(kind, rec)
    elif intent == "commit":
        errs += await _commit_blockers(repos, act, kind, rec)
    elif intent == "redo":
        if await repos.events.count_for_act(act_id) == 0 and (rec is None or rec.summary is None):
            errs.append(PreconditionFailed(ErrorCode.E_VALIDATION, "这一幕还没有内容可以重推", {"blocker": "empty"}))
    return errs


def _run_blockers(kind: str, rec: Any) -> list[DomainError]:
    if kind == "tidy":
        return [
            PreconditionFailed(ErrorCode.E_VALIDATION, "这是一幕整理草稿，先写方向再推演", {"blocker": "tidy_draft"})
        ]
    if rec is not None and not rec.present_seat_ids:
        return [PreconditionFailed(ErrorCode.E_VALIDATION, "这一幕还没有在场的人", {"blocker": "no_cast"})]
    return []


async def _commit_blockers(repos: Any, act: Any, kind: str, rec: Any) -> list[DomainError]:
    errs: list[DomainError] = []
    if kind == "rehearsal" and (rec is None or rec.summary is None):
        errs.append(PreconditionFailed(ErrorCode.E_SUMMARY_REQUIRED, "定稿前需要先有总结"))
    b = await repos.branches.get(act.branch_id)
    if b is not None and b.tip_act_id != act.parent_act_id:
        errs.append(PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了，请回到最新一幕"))
    contradictions = await _adopted_contradictions(repos, act.id)
    if contradictions:
        errs.append(
            PreconditionFailed(
                ErrorCode.E_VALIDATION,
                "采纳的设定之间互相矛盾",
                {"blocker": "adopted_contradiction", "pairs": contradictions},
            )
        )
    return errs


async def _adopted_contradictions(repos: Any, act_id: str) -> list[list[str]]:
    try:
        cands = [c for c in await repos.candidates.list_for_act(act_id) if c.status == "adopted" and c.structured]
    except Exception:  # noqa: BLE001 - curation 仓储不可用时不阻塞
        return []
    groups: dict[tuple[str, str, str], list[Any]] = {}
    for c in cands:
        t = c.structured
        if t.predicate in ("located_in", "status_is"):
            groups.setdefault(single_value_slot(t.subject, t.predicate, t.qualifier), []).append(c)
    out = []
    for cs in groups.values():
        keys = {c.structured.object_key() for c in cs}
        if len(keys) > 1:
            out.append([c.id for c in cs])
    return out


async def require(repos: Any, act_id: str, intent: Intent) -> None:
    errs = await check(repos, act_id, intent)
    if errs:
        logger.info("precondition failed act=%s intent=%s code=%s", act_id, intent, errs[0].code)
        raise errs[0]


async def capabilities(repos: Any, act_id: str) -> dict[str, Any]:
    run = await check(repos, act_id, "run")
    commit = await check(repos, act_id, "commit")
    redo = await check(repos, act_id, "redo")
    blockers: list[str] = []
    for e in (*run, *commit, *redo):
        if e.code.value not in blockers:
            blockers.append(e.code.value)
    return {"can_run": not run, "can_commit": not commit, "can_redo": not redo, "blockers": blockers}
