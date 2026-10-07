"""前置条件：``capabilities.blockers`` 与 409 同源（AC-SRV-02）。同一函数被用例执行时抛出第一条。"""

from __future__ import annotations

import logging
from typing import Literal

from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.ports import CandidateRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed
from fireside_kernel.ids import ActId, CandidateId
from fireside_timeline.domain.model import Act
from fireside_timeline.domain.ports import ActRepository, BranchRepository
from fireside_world.domain.predicates import single_value_slot

from fireside_rehearsal.domain.model import ActRecord
from fireside_rehearsal.domain.ports import ActEventCounter, ActRecordRepository, RunRepository

logger = logging.getLogger(__name__)

Intent = Literal["run", "commit", "redo"]

#: ``capabilities`` 的形状：三个布尔开关 + 阻塞码列表（直接作为 API 载荷）。
Capabilities = dict[str, bool | list[str]]


def _run_blockers(kind: str, rec: ActRecord | None) -> list[DomainError]:
    if kind == "tidy":
        return [
            PreconditionFailed(ErrorCode.E_VALIDATION, "这是一幕整理草稿，先写方向再推演", {"blocker": "tidy_draft"})
        ]
    if rec is not None and not rec.present_seat_ids:
        return [PreconditionFailed(ErrorCode.E_VALIDATION, "这一幕还没有在场的人", {"blocker": "no_cast"})]
    return []


class PreconditionService(BaseService):
    """幕的前置条件（推演 / 定稿 / 重推）。"""

    acts: ActRepository
    branches: BranchRepository
    events: ActEventCounter
    act_records: ActRecordRepository
    runs: RunRepository
    candidates: CandidateRepository

    async def check(self, act_id: ActId, intent: Intent) -> list[DomainError]:
        errs: list[DomainError] = []
        act = await self.acts.get(act_id)
        if act is None:
            return [DomainError(ErrorCode.E_NOT_FOUND, "幕不存在")]
        if act.status != "draft":
            errs.append(PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿"))
            return errs
        active = await self.runs.active_for_branch(act.branch_id)
        if active is not None:
            errs.append(PreconditionFailed(ErrorCode.E_RUN_ACTIVE, "这条线正在推演", {"run_id": active.id}))
        rec = await self.act_records.get(act_id)
        kind = rec.kind if rec else "tidy"
        if intent == "run":
            errs += _run_blockers(kind, rec)
        elif intent == "commit":
            errs += await self._commit_blockers(act, kind, rec)
        elif intent == "redo":
            if await self.events.count_for_act(act_id) == 0 and (rec is None or rec.summary is None):
                errs.append(
                    PreconditionFailed(ErrorCode.E_VALIDATION, "这一幕还没有内容可以重推", {"blocker": "empty"})
                )
        return errs

    async def _commit_blockers(self, act: Act, kind: str, rec: ActRecord | None) -> list[DomainError]:
        errs: list[DomainError] = []
        if kind == "rehearsal" and (rec is None or rec.summary is None):
            errs.append(PreconditionFailed(ErrorCode.E_SUMMARY_REQUIRED, "定稿前需要先有总结"))
        b = await self.branches.get(act.branch_id)
        if b is not None and b.tip_act_id != act.parent_act_id:
            errs.append(PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了，请回到最新一幕"))
        contradictions = await self._adopted_contradictions(act.id)
        if contradictions:
            errs.append(
                PreconditionFailed(
                    ErrorCode.E_VALIDATION,
                    "采纳的设定之间互相矛盾",
                    {"blocker": "adopted_contradiction", "pairs": contradictions},
                )
            )
        return errs

    async def _adopted_contradictions(self, act_id: ActId) -> list[list[CandidateId]]:
        try:
            cands = [c for c in await self.candidates.list_for_act(act_id) if c.status == "adopted" and c.structured]
        except Exception:  # noqa: BLE001 - curation 仓储不可用时不阻塞
            return []
        groups: dict[tuple[str, str, str], list[FactCandidate]] = {}
        for c in cands:
            t = c.structured
            if t is not None and t.predicate in ("located_in", "status_is"):
                groups.setdefault(single_value_slot(t.subject, t.predicate, t.qualifier), []).append(c)
        out = []
        for cs in groups.values():
            keys = {c.structured.object_key() for c in cs if c.structured is not None}
            if len(keys) > 1:
                out.append([c.id for c in cs])
        return out

    async def require(self, act_id: ActId, intent: Intent) -> None:
        errs = await self.check(act_id, intent)
        if errs:
            logger.info("precondition failed act=%s intent=%s code=%s", act_id, intent, errs[0].code)
            raise errs[0]

    async def capabilities(self, act_id: ActId) -> Capabilities:
        run = await self.check(act_id, "run")
        commit = await self.check(act_id, "commit")
        redo = await self.check(act_id, "redo")
        blockers: list[str] = []
        for e in (*run, *commit, *redo):
            if e.code.value not in blockers:
                blockers.append(e.code.value)
        return {"can_run": not run, "can_commit": not commit, "can_redo": not redo, "blockers": blockers}
