"""可见性查询（03-domain-model.md §11.4，05-channel.md §4.7）。INV-1：角色可见事件只从这里来。"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, VisibilityDenied
from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, SeatId, SubChannelId

from fireside_channel.domain.event_graph import (
    EventGraphEntity,
    EventGraphOptions,
    EventGraphSearchContext,
    EventGraphView,
    build_event_graph,
)
from fireside_channel.domain.model import Event, EventKind, ScreenAct, SubChannel
from fireside_channel.domain.ports import EventRepository, SeatRepository, SubChannelRepository
from fireside_channel.domain.rules import visible_to_all

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class SubChannelDetail:
    sub_channel: SubChannel
    events: list[Event] = field(default_factory=list)


class ChannelQueryService(BaseService):
    """可见性查询（INV-1：角色可见事件只从这里来）。"""

    events: EventRepository
    sub_channels: SubChannelRepository
    seats: SeatRepository

    async def visible_events(
        self, seat_id: SeatId, act_ids: Sequence[ActId], upto: tuple[ActId, int] | None = None
    ) -> list[Event]:
        """受众快照含该席位的事件；``upto=(当前幕, seq)`` 只截当前幕。按 (血统位置, seq) 排序。"""
        events = list(await self.events.visible(seat_id, act_ids, upto))
        logger.debug("visible events seat=%s acts=%d → %d", seat_id, len(act_ids), len(events))
        return events

    async def author_view_events(self, act_ids: Sequence[ActId]) -> list[Event]:
        return list(await self.events.by_acts(act_ids))

    async def shared_events(
        self, channel_id: ChannelId, act_ids: Sequence[ActId], *, kinds: Collection[EventKind] | None = None
    ) -> list[Event]:
        """这些幕里所有当前席位都看得见的主公屏事件（公共叙事），按 (血统位置, seq) 排序。

        给只能用公共内容的场景（如按故事生成配色）：私下场次、内心独白、导演备注与受限受众的事件都不在内。
        """
        seat_ids = {s.id for s in await self.seats.by_channel(channel_id)}
        events = [
            e
            for e in await self.events.by_acts(act_ids)
            if e.channel_id == channel_id and visible_to_all(e, seat_ids) and (kinds is None or e.kind in kinds)
        ]
        logger.debug("shared events channel=%s acts=%d → %d", channel_id, len(act_ids), len(events))
        return events

    async def screen(self, act_ids: Sequence[ActId], as_seat: SeatId | None = None) -> list[ScreenAct]:
        src = await self.visible_events(as_seat, act_ids) if as_seat else await self.author_view_events(act_ids)
        grouped: dict[ActId, list[Event]] = {a: [] for a in act_ids}
        for e in src:
            grouped.setdefault(e.act_id, []).append(e)
        return [ScreenAct(act_id=a, events=grouped.get(a, [])) for a in act_ids]

    async def event_graph(
        self,
        *,
        branch_id: BranchId,
        act_ids: Sequence[ActId],
        depth_of: Mapping[ActId, int],
        entities: Sequence[EventGraphEntity],
        entity_of_seat: Mapping[SeatId, EntityId],
        as_seat: SeatId | None = None,
        options: EventGraphOptions = EventGraphOptions(),
        search_context: EventGraphSearchContext | None = None,
    ) -> EventGraphView:
        # 可见性必须在派生节点、关系、统计与遍历之前裁决（INV-1）。
        events = await self.visible_events(as_seat, act_ids) if as_seat else await self.author_view_events(act_ids)
        result = build_event_graph(
            branch_id=branch_id,
            events=events,
            depth_of=depth_of,
            entities=entities,
            entity_of_seat=entity_of_seat,
            options=options,
            search_context=search_context,
        )
        logger.info(
            "event graph branch=%s seat=%s focus=%s nodes=%d truncated=%s",
            branch_id,
            as_seat,
            options.focus,
            result.meta.returned_nodes,
            result.meta.truncated,
        )
        return result

    async def sub_channel_detail(self, sub_id: SubChannelId, as_seat: SeatId | None = None) -> SubChannelDetail:
        s = await self.sub_channels.get(sub_id)
        if s is None:
            raise NotFound("sub_channel", sub_id)
        if as_seat and as_seat not in s.member_seat_ids:
            raise VisibilityDenied("这段私下场次不在你的视角里", {"sub_channel_id": sub_id})
        return SubChannelDetail(sub_channel=s, events=list(await self.events.by_sub_channel(sub_id)))

    async def requests(self, act_id: ActId) -> list[Event]:
        return list(await self.events.requests(act_id))
