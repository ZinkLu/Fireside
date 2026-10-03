"""channel 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。"""

from fireside_channel.application.channels import ChannelService, SeatSpec
from fireside_channel.application.events import ChannelEventService
from fireside_channel.application.queries import ChannelQueryService, SubChannelDetail

__all__ = ["ChannelEventService", "ChannelQueryService", "ChannelService", "SeatSpec", "SubChannelDetail"]
