"""方向建议（D-026）：必须沿声明轴取值；2–3 条、取值互异，否则一次修复再 E_MODEL_OUTPUT_INVALID。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fireside_channel.domain.ports import ChannelRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import ErrorCode, NotFound, ProviderError
from fireside_kernel.ids import ActId
from fireside_llm import CallContext
from fireside_timeline.domain.ports import ActRepository

from fireside_rehearsal.domain.model import DirectionSuggestion
from fireside_rehearsal.domain.ports import ActRecordRepository, DirectionAssistant, StateDigest
from fireside_rehearsal.domain.rules import axis_values

if TYPE_CHECKING:
    from fireside_rehearsal.application.digest import DigestService

logger = logging.getLogger(__name__)


class SuggestService(BaseService):
    """方向建议：只读取数（``gather``）→ 事务外调用方向助手（``suggest_directions``）。"""

    acts: ActRepository
    channels: ChannelRepository
    act_records: ActRecordRepository
    assistant: DirectionAssistant
    digest_service: DigestService

    async def gather(self, act_id: ActId, axis: str) -> tuple[tuple[str, ...], StateDigest, CallContext]:
        act = await self.acts.get(act_id)
        if act is None:
            raise NotFound("act", act_id)
        rec = await self.act_records.get(act_id)
        channel = await self.channels.get(act.channel_id)
        if channel is None:
            raise NotFound("channel", act.channel_id)
        infos = await self.digest_service.seat_infos(channel.id, list(rec.present_seat_ids) if rec else None)
        values = axis_values(axis, [i.name for i in infos])
        digest = await self.digest_service.build_digest(act_id)
        ctx = CallContext(world_id=channel.world_id, channel_id=channel.id, branch_id=act.branch_id, act_id=act_id)
        return values, digest, ctx

    async def suggest_directions(
        self, axis: str, values: tuple[str, ...], digest: StateDigest, ctx: CallContext
    ) -> list[DirectionSuggestion]:
        """调用方先在只读路径上 ``gather``，再在事务外调用本方法（会调模型）。"""
        for attempt in range(2):
            out = await self.assistant.suggest(axis, values, digest, ctx)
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
