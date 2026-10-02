"""fireside-channel：剧本 / 牌局、权限矩阵、席位、子 channel、事件、受众快照、降级摘要
（design/10-backend/05-channel.md）。

依赖：fireside-kernel。守护：INV-1 / INV-3 / INV-6 / INV-10。
"""

from fireside_channel.domain.model import (
    ActCast,
    Author,
    Channel,
    ChannelSettings,
    Content,
    Event,
    Occupant,
    PlayerPersona,
    Seat,
    SubChannel,
)
from fireside_channel.domain.permissions import PermissionMatrix

__all__ = [
    "ActCast",
    "Author",
    "Channel",
    "ChannelSettings",
    "Content",
    "Event",
    "Occupant",
    "PermissionMatrix",
    "PlayerPersona",
    "Seat",
    "SubChannel",
]
