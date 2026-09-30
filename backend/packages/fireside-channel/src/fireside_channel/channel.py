"""Channel：战役 / 剧集的运行时实体（PRD §6）。

一个 channel 承载三样东西：公屏（append-only 消息流）、Agent 实例集、权限矩阵。
"""

from enum import StrEnum

from fireside_world import new_id
from pydantic import BaseModel, Field


class Mode(StrEnum):
    """模式 = channel 拓扑 + 权限矩阵的预设，不是两套代码（PRD §8.6）。"""

    SCREENWRITER = "screenwriter"  # 编剧模式
    TRPG = "trpg"  # TRPG 模式（MVP 暂不实装完整链路）


class SubChannelKind(StrEnum):
    """子 channel 类型（PRD §6.4）。由驱动席开辟，Agent 只能申请。"""

    PRIVATE = "private"  # 私聊
    DIRECTOR = "director"  # 导演指令（仅编剧模式）
    ADJUDICATION = "adjudication"  # 裁定（仅 TRPG 模式）
    OOC = "ooc"  # 桌外（仅 TRPG 模式）


class PermissionMatrix(BaseModel):
    """模式 = 这张表的预设取值。TRPG 模式关闭导演指令是架构层禁止 railroad。"""

    director_channel: bool  # 导演指令子 channel
    narrator: bool  # 旁白职能（主公屏）
    adjudication: bool  # 裁定子 channel
    ooc: bool  # 桌外子 channel
    private: bool = True  # 私聊两种模式都有

    @classmethod
    def preset(cls, mode: Mode) -> "PermissionMatrix":
        if mode is Mode.SCREENWRITER:
            return cls(director_channel=True, narrator=True, adjudication=False, ooc=False)
        return cls(director_channel=False, narrator=True, adjudication=True, ooc=True)


class Channel(BaseModel):
    """主 channel（= 一部剧本 / 一场游戏）或子 channel。

    可见性由成员资格在构造上保证：非成员的实例 hydration 不包含本 channel 的内容。
    """

    id: str = Field(default_factory=new_id)
    world_id: str
    name: str
    mode: Mode = Mode.SCREENWRITER
    permissions: PermissionMatrix | None = None  # 留空则按 mode 取预设
    parent_id: str | None = None  # 子 channel 挂在主 channel 下
    kind: SubChannelKind | None = None  # None = 主 channel
    attached_act_id: str | None = None  # 子 channel 挂在某一幕上（§6.4：幕内开辟，幕结束关闭），随幕参与版本
    member_character_ids: list[str] = Field(default_factory=list)
    location: str = ""  # 子 channel 发生的地点；降级摘要只用它和成员名（§6.4 受限生成）
    closed: bool = False  # 子 channel 已关闭（降级摘要已投递）

    @property
    def is_sub(self) -> bool:
        return self.kind is not None

    def effective_permissions(self) -> PermissionMatrix:
        return self.permissions or PermissionMatrix.preset(self.mode)
