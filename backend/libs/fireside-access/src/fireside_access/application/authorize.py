"""能力判定与裁剪（13-access.md §4.2 / §4.3）。服务端逐请求校验；前端隐藏只是体验。"""

from __future__ import annotations

import logging

from fireside_channel.domain.model import SubChannel
from fireside_channel.domain.ports import SubChannelRepository
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, VisibilityDenied
from fireside_kernel.ids import SeatId, SubChannelId

from fireside_access.domain.model import Capability, RedactionPlan, ViewContext
from fireside_access.domain.policy import capabilities_for, redaction_for

logger = logging.getLogger(__name__)


def capabilities(view: ViewContext) -> frozenset[Capability]:
    return capabilities_for(view)


def require(view: ViewContext, cap: Capability | str) -> None:
    c = Capability(cap)
    if c in capabilities_for(view):
        return
    logger.info(
        "capability denied cap=%s view=%s seat=%s guest=%s", c, view.view, view.effective_seat_id, view.is_guest
    )
    if not view.is_author and not view.is_guest:
        raise VisibilityDenied("先回到作者视图", {"capability": c.value})
    raise VisibilityDenied(details={"capability": c.value})


def require_own_seat(view: ViewContext, seat_id: SeatId) -> None:
    """人类回合：角色视图下 ``seat_id`` 必须是自己的席位；作者视图（owner）允许。"""
    if view.is_author:
        return
    require(view, Capability.human_turn_own_seat)
    if seat_id != view.effective_seat_id:
        raise VisibilityDenied("只能替自己的席位说话", {"seat_id": seat_id})


def redaction(view: ViewContext) -> RedactionPlan:
    return redaction_for(view)


class AuthorizeService(BaseService):
    """需要读仓储的能力判定（其余判定是纯函数，见模块级）。"""

    sub_channels: SubChannelRepository

    async def require_sub_channel(self, view: ViewContext, sub_channel_id: SubChannelId) -> SubChannel:
        """作者视图：全部；角色视图：仅成员，否则 E_VISIBILITY_DENIED。返回子场次。"""
        sub = await self.sub_channels.get(sub_channel_id)
        if sub is None:
            raise NotFound("sub_channel", sub_channel_id)
        if view.is_author:
            return sub
        if view.effective_seat_id not in sub.member_seat_ids:
            logger.info("sub channel denied sub=%s seat=%s", sub_channel_id, view.effective_seat_id)
            raise VisibilityDenied("这段私下场次不在你的视角里", {"sub_channel_id": sub_channel_id})
        return sub
