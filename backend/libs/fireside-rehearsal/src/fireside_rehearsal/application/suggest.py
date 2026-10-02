"""方向建议（D-026）：必须沿声明轴取值；2–3 条、取值互异，否则一次修复再 E_MODEL_OUTPUT_INVALID。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llm import CallContext

from fireside_rehearsal.application.digest import build_digest, seat_infos
from fireside_rehearsal.domain.rules import axis_values

logger = logging.getLogger(__name__)


def gather(uow: Any, act_id: str, axis: str) -> tuple[tuple[str, ...], Any, CallContext]:
    act = uow.acts.get(act_id)
    rec = uow.act_records.get(act_id)
    channel = uow.channels.get(act.channel_id)
    names = [i.name for i in seat_infos(uow, channel.id, list(rec.present_seat_ids) if rec else None)]
    values = axis_values(axis, names)
    digest = build_digest(uow, act_id)
    ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=act.branch_id, act_id=act_id)
    return values, digest, ctx


def suggest_directions(
    assistant: Any, axis: str, values: tuple[str, ...], digest: Any, ctx: CallContext
) -> list[dict[str, str]]:
    """调用方先用只读 UoW ``gather``，再在事务外调用本函数。"""
    for attempt in range(2):
        out = assistant.suggest(axis, values, digest, ctx)
        picked = [s for s in out if s.get("axis_value") in values and s.get("text", "").strip()]
        distinct = {s["axis_value"] for s in picked}
        if 2 <= len(picked) <= 3 and len(distinct) == len(picked):
            logger.info("direction suggestions axis=%s n=%d", axis, len(picked))
            return picked
        if len(distinct) >= 2:
            seen: set[str] = set()
            dedup = []
            for s in picked:
                if s["axis_value"] not in seen:
                    seen.add(s["axis_value"])
                    dedup.append(s)
            if 2 <= len(dedup) <= 3:
                return dedup[:3]
            if len(dedup) > 3:
                return dedup[:3]
        logger.warning("direction suggestions invalid (attempt %d): %s", attempt + 1, out)
    raise ProviderError(
        ErrorCode.E_MODEL_OUTPUT_INVALID, "建议没有沿着选定的方向给出不同的取值", purpose="direction_suggest"
    )
