"""前置条件：``capabilities.blockers`` 与 409 同源（AC-SRV-02）。同一函数被用例执行时抛出第一条。"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed

logger = logging.getLogger(__name__)

Intent = Literal["run", "commit", "redo"]


def check(uow: Any, act_id: str, intent: Intent) -> list[DomainError]:
    errs: list[DomainError] = []
    act = uow.acts.get(act_id)
    if act is None:
        return [DomainError(ErrorCode.E_NOT_FOUND, "幕不存在")]
    if act.status != "draft":
        errs.append(PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿"))
        return errs
    active = uow.runs.active_for_branch(act.branch_id)
    if active is not None:
        errs.append(PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"run_id": active.id}))
    rec = uow.act_records.get(act_id)
    kind = rec.kind if rec else "tidy"
    if intent == "run":
        if kind == "tidy":
            errs.append(
                PreconditionFailed(
                    ErrorCode.E_VALIDATION, "这是一幕整理草稿，先写方向再推演", {"blocker": "tidy_draft"}
                )
            )
        elif rec is not None and not rec.present_seat_ids:
            errs.append(PreconditionFailed(ErrorCode.E_VALIDATION, "这一幕还没有在场的人", {"blocker": "no_cast"}))
    elif intent == "commit":
        if kind == "rehearsal" and (rec is None or rec.summary is None):
            errs.append(PreconditionFailed(ErrorCode.E_SUMMARY_REQUIRED, "定稿前需要先有总结"))
        b = uow.branches.get(act.branch_id)
        if b is not None and b.tip_act_id != act.parent_act_id:
            errs.append(PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了，请回到最新一幕"))
        contradictions = _adopted_contradictions(uow, act_id)
        if contradictions:
            errs.append(
                PreconditionFailed(
                    ErrorCode.E_VALIDATION,
                    "采纳的设定之间互相矛盾",
                    {"blocker": "adopted_contradiction", "pairs": contradictions},
                )
            )
    elif intent == "redo":
        if uow.events.count_for_act(act_id) == 0 and (rec is None or rec.summary is None):
            errs.append(PreconditionFailed(ErrorCode.E_VALIDATION, "这一幕还没有内容可以重推", {"blocker": "empty"}))
    return errs


def _adopted_contradictions(uow: Any, act_id: str) -> list[list[str]]:
    try:
        cands = [c for c in uow.candidates.list_for_act(act_id) if c.status == "adopted" and c.structured]
    except Exception:  # noqa: BLE001 - curation 仓储不可用时不阻塞
        return []
    groups: dict[tuple[str, str], list[Any]] = {}
    for c in cands:
        if c.structured.predicate in ("located_in", "status_is"):
            groups.setdefault((c.structured.subject, c.structured.predicate), []).append(c)
    out = []
    for cs in groups.values():
        keys = {c.structured.object_key() for c in cs}
        if len(keys) > 1:
            out.append([c.id for c in cs])
    return out


def require(uow: Any, act_id: str, intent: Intent) -> None:
    errs = check(uow, act_id, intent)
    if errs:
        logger.info("precondition failed act=%s intent=%s code=%s", act_id, intent, errs[0].code)
        raise errs[0]


def capabilities(uow: Any, act_id: str) -> dict[str, Any]:
    run, commit, redo = (check(uow, act_id, i) for i in ("run", "commit", "redo"))  # type: ignore[arg-type]
    blockers: list[str] = []
    for e in (*run, *commit, *redo):
        if e.code.value not in blockers:
            blockers.append(e.code.value)
    return {"can_run": not run, "can_commit": not commit, "can_redo": not redo, "blockers": blockers}
