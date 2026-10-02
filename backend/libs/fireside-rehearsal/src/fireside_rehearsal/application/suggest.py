"""方向建议（D-026）：必须沿声明轴取值；2–3 条、取值互异，否则一次修复再 E_MODEL_OUTPUT_INVALID。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llm import CallContext

from fireside_rehearsal.application.digest import build_digest, seat_infos
from fireside_rehearsal.domain.model import DirectionSuggestion
from fireside_rehearsal.domain.rules import axis_values

logger = logging.getLogger(__name__)


async def gather(repos: Any, act_id: str, axis: str) -> tuple[tuple[str, ...], Any, CallContext]:
    act = await repos.acts.get(act_id)
    rec = await repos.act_records.get(act_id)
    channel = await repos.channels.get(act.channel_id)
    names = [i.name for i in await seat_infos(repos, channel.id, list(rec.present_seat_ids) if rec else None)]
    values = axis_values(axis, names)
    digest = await build_digest(repos, act_id)
    ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=act.branch_id, act_id=act_id)
    return values, digest, ctx


async def suggest_directions(
    assistant: Any, axis: str, values: tuple[str, ...], digest: Any, ctx: CallContext
) -> list[DirectionSuggestion]:
    """调用方先在只读路径上 ``gather``，再在事务外调用本函数（会调模型）。"""
    for attempt in range(2):
        out: list[DirectionSuggestion] = await assistant.suggest(axis, values, digest, ctx)
        picked = [s for s in out if s.axis_value in values and s.text.strip()]
        dedup: list[DirectionSuggestion] = []
        seen: set[str] = set()
        for s in picked:
            if s.axis_value not in seen:
                seen.add(s.axis_value)
                dedup.append(s)
        if len(dedup) >= 2:
            logger.info("direction suggestions axis=%s n=%d (raw %d)", axis, min(len(dedup), 3), len(picked))
            return dedup[:3]
        logger.warning("direction suggestions invalid (attempt %d): %s", attempt + 1, out)
    raise ProviderError(
        ErrorCode.E_MODEL_OUTPUT_INVALID, "建议没有沿着选定的方向给出不同的取值", purpose="direction_suggest"
    )
