"""只读查询：``GET /acts/{id}/candidates``、``GET /channels/{id}/conflicts``。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict

logger = logging.getLogger(__name__)


def list_candidates(uow: Any, act_id: str, *, status: str | None = None) -> list[FactCandidate]:
    items = list(uow.candidates.list_for_act(act_id))
    if status is not None:
        items = [c for c in items if c.status == status]
    logger.debug("list candidates act=%s → %d", act_id, len(items))
    return items


def list_conflicts(
    uow: Any, channel_id: str, *, status: str | None = "open", act_id: str | None = None
) -> list[Conflict]:
    items = list(
        uow.conflicts.list_for_act(act_id) if act_id else uow.conflicts.list_for_channel(channel_id, status=status)
    )
    if act_id:
        items = [k for k in items if k.channel_id == channel_id and (status is None or k.status == status)]
    logger.debug("list conflicts channel=%s act=%s status=%s → %d", channel_id, act_id, status, len(items))
    return items
