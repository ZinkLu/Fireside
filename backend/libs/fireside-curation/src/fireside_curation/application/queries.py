"""只读查询：``GET /acts/{id}/candidates``、``GET /channels/{id}/conflicts``。"""

from __future__ import annotations

import logging
from typing import TypeGuard

from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict, ConflictStatus
from fireside_curation.domain.ports import CurationRepos

logger = logging.getLogger(__name__)


def _is_conflict_status(v: str) -> TypeGuard[ConflictStatus]:
    return v in ("open", "resolved")


async def list_candidates(repos: CurationRepos, act_id: str, *, status: str | None = None) -> list[FactCandidate]:
    items = list(await repos.candidates.list_for_act(act_id))
    if status is not None:
        items = [c for c in items if c.status == status]
    logger.debug("list candidates act=%s status=%s → %d", act_id, status, len(items))
    return items


async def list_conflicts(
    repos: CurationRepos, channel_id: str, *, status: str | None = "open", act_id: str | None = None
) -> list[Conflict]:
    if act_id:
        items: list[Conflict] = [
            k
            for k in await repos.conflicts.list_for_act(act_id)
            if k.channel_id == channel_id and (status is None or k.status == status)
        ]
    elif status is None:
        items = list(await repos.conflicts.list_for_channel(channel_id))
    elif _is_conflict_status(status):
        items = list(await repos.conflicts.list_for_channel(channel_id, status=status))
    else:
        logger.debug("list conflicts: unknown status %r → empty", status)
        items = []
    logger.debug("list conflicts channel=%s act=%s status=%s → %d", channel_id, act_id, status, len(items))
    return items
