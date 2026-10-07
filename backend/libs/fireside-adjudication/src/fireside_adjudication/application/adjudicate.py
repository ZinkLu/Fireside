"""用例：裁定 / 手动裁定（12-adjudication.md §4.3 / §4.5）。

过程写进只有驱动席看得见的裁定子场次，结果写到公屏；两条事件的受众都由 channel 计算（INV-1）。
只读 ``matrix.adjudication`` 字段，不看任何写法预设（INV-3）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from fireside_channel.domain.model import Author, Channel, Content, Seat
from fireside_channel.domain.ports import ActCastProvider, ChannelRepository, SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, NotFound, ValidationError
from fireside_kernel.ids import ActId, ChannelId, EntityId, EventId, RunId, SeatId

from fireside_adjudication.application.registry import DEFAULT_ENGINES, EngineRegistry
from fireside_adjudication.domain.errors import AdjudicationFailed, PermissionMatrixViolation
from fireside_adjudication.domain.model import REVEALS, Adjudication, CheckRequest, CheckResult, Reveal
from fireside_adjudication.domain.phrasing import phrase_result, render_process
from fireside_adjudication.domain.ports import CharacterProbe, Rng
from fireside_adjudication.engines.manual import ManualEngine

if TYPE_CHECKING:
    from fireside_channel.application.events import ChannelEventService

logger = logging.getLogger(__name__)


async def _sheet(probe: CharacterProbe, entity_id: EntityId | None) -> Mapping[str, Any]:
    """角色卡（开放结构，形状由规则引擎决定，故值为 ``Any``）。没有角色 → 空卡。"""
    if not entity_id:
        return {}
    return dict(await probe.sheet(entity_id) or {})


def _reveal(channel: Channel, reveal: str | None) -> Reveal:
    r = reveal or channel.settings.adjudication.reveal
    if r not in REVEALS:
        raise ValidationError("未知的结果公开方式", {"reveal": r})
    return cast("Reveal", r)


class AdjudicationService(BaseService):
    """裁定 / 手动裁定。"""

    channels: ChannelRepository
    seats: SeatRepository
    channel_event_service: ChannelEventService

    async def _channel_checked(self, channel_id: ChannelId) -> Channel:
        c = await self.channels.get(channel_id)
        if c is None:
            raise NotFound("channel", channel_id)
        if not c.permissions.adjudication:
            logger.info("adjudication refused by matrix channel=%s", channel_id)
            raise PermissionMatrixViolation(details={"channel_id": channel_id})
        return c

    async def _actor(
        self, cast_provider: ActCastProvider, *, channel_id: ChannelId, act_id: ActId, seat_id: SeatId
    ) -> Seat:
        seat = await self.seats.get(seat_id)
        if seat is None or seat.channel_id != channel_id:
            raise NotFound("seat", seat_id)
        if seat.role != "character":
            raise ValidationError("驱动席不做检定", {"seat_id": seat_id})
        cast = await cast_provider.cast(act_id)
        if seat_id not in cast.present_seat_ids:
            raise ValidationError("这个席位不在本幕场上", {"seat_id": seat_id})
        return seat

    async def _write(
        self,
        cast_provider: ActCastProvider,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        process_text: str,
        process_author: Author,
        result_text: str,
        run_id: RunId | None,
    ) -> tuple[EventId, EventId]:
        driver = await self.seats.driver_seat(channel_id)
        sub = await self.channel_event_service.ensure_sub_channel(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            kind="adjudication",
            member_seat_ids=[driver.id],
            opened_by="driver",
            run_id=run_id,
        )
        e1 = await self.channel_event_service.append_event(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            kind="adjudication_process",
            author=process_author,
            content=Content(text=process_text),
            sub_channel_id=sub.id,
            run_id=run_id,
        )
        e2 = await self.channel_event_service.append_event(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            kind="adjudication_result",
            author=Author.system(),
            content=Content(text=result_text),
            run_id=run_id,
        )
        return e1.id, e2.id

    async def adjudicate(
        self,
        cast_provider: ActCastProvider,
        probe: CharacterProbe,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        request: CheckRequest,
        rng: Rng,
        engine_name: str | None = None,
        registry: EngineRegistry = DEFAULT_ENGINES,
        reveal: str | None = None,
        run_id: RunId | None = None,
    ) -> Adjudication:
        """矩阵 → 席位 → 引擎解析 → 过程（裁定子场次）→ 结果（公屏）。

        ``engine_name`` / ``reveal`` 为空时取剧本设置 ``settings.adjudication``。
        引擎异常 → ``AdjudicationFailed``，不写事件。
        """
        logger.info(
            "adjudicate channel=%s act=%s seat=%s skill=%s run=%s",
            channel_id,
            act_id,
            request.actor_seat_id,
            request.skill,
            run_id,
        )
        channel = await self._channel_checked(channel_id)
        request.validate()
        seat = await self._actor(cast_provider, channel_id=channel_id, act_id=act_id, seat_id=request.actor_seat_id)
        name = await probe.display_name(seat.entity_id)
        how = _reveal(channel, reveal)
        engine = registry.get(engine_name or channel.settings.adjudication.rules_engine)
        sheet = await _sheet(probe, seat.entity_id)
        try:
            result: CheckResult = engine.resolve(request, sheet, rng)
        except DomainError:
            raise
        except Exception as exc:
            logger.exception("rules engine %s failed seat=%s skill=%s", engine.name, seat.id, request.skill)
            raise AdjudicationFailed(details={"engine": engine.name, "error": type(exc).__name__}) from exc
        e1, e2 = await self._write(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            process_text=render_process(name, request, result),
            process_author=Author.system(),
            result_text=phrase_result(name, request.intent, result, how),
            run_id=run_id,
        )
        logger.info(
            "adjudicated seat=%s engine=%s roll=%s total=%s success=%s process=%s result=%s",
            seat.id,
            engine.name,
            result.roll,
            result.total,
            result.success,
            e1,
            e2,
        )
        return Adjudication(result=result, process_event_id=e1, result_event_id=e2)

    async def manual_adjudicate(
        self,
        cast_provider: ActCastProvider,
        probe: CharacterProbe,
        *,
        channel_id: ChannelId,
        act_id: ActId,
        actor_seat_id: SeatId,
        intent: str,
        success: bool,
        note: str = "",
        reveal: str | None = None,
        run_id: RunId | None = None,
    ) -> Adjudication:
        """驱动席不掷骰直接裁定：同样写两条事件，``breakdown.engine = "manual"``，无 roll。"""
        logger.info(
            "manual adjudicate channel=%s act=%s seat=%s success=%s", channel_id, act_id, actor_seat_id, success
        )
        channel = await self._channel_checked(channel_id)
        request = CheckRequest(actor_seat_id=actor_seat_id, skill="", intent=intent)
        request.validate()
        seat = await self._actor(cast_provider, channel_id=channel_id, act_id=act_id, seat_id=actor_seat_id)
        name = await probe.display_name(seat.entity_id)
        how = _reveal(channel, reveal)
        result = ManualEngine.result(success, note)
        e1, e2 = await self._write(
            cast_provider,
            channel_id=channel_id,
            act_id=act_id,
            process_text=(note.strip() or render_process(name, request, result)),
            process_author=Author.driver(),
            result_text=phrase_result(name, intent, result, how),
            run_id=run_id,
        )
        logger.info("manual adjudicated seat=%s success=%s process=%s result=%s", seat.id, success, e1, e2)
        return Adjudication(result=result, process_event_id=e1, result_event_id=e2)
