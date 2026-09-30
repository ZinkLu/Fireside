"""Channel 域：战役 / 剧集的运行时实体。

不变式：
- 可见性由构造保证（成员资格决定 hydration 投影），不由模型遵守指令保证
- 公屏 append-only，幕的 commit 是对它的快照
- 模式是配置（权限矩阵预设），不是代码分叉
"""

from fireside_channel.channel import Channel, Mode, PermissionMatrix, SubChannelKind
from fireside_channel.event import Event, EventLog
from fireside_channel.hydration import Hydrator
from fireside_channel.repository import ChannelRepository
from fireside_channel.screen import Message, MessageKind, PublicScreen
from fireside_channel.seat import PLAYER_PERSONAS, Occupant, Seat

__all__ = [
    "PLAYER_PERSONAS",
    "Channel",
    "ChannelRepository",
    "Event",
    "EventLog",
    "Hydrator",
    "Message",
    "MessageKind",
    "Mode",
    "Occupant",
    "PermissionMatrix",
    "PublicScreen",
    "Seat",
    "SubChannelKind",
]
