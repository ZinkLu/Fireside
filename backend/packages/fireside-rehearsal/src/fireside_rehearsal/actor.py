"""角色实例 agent 的接口。

实例是临时的（PRD §6.2）：不持有可变状态，每一轮由推演循环从持久层 hydrate 出
context 后构造，退出时由推演循环负责回写。

P2（可见性由构造保证）：构造出的 agent 只携带角色自身档案；该角色"知道什么"
由调用方以 hydration 投影传入，不进 instructions。
"""

from typing import Protocol

from fireside_world import CharacterProfile
from pydantic import BaseModel, Field
from pydantic_ai import Agent


class ActorTurn(BaseModel):
    """编剧模式下角色在一轮中的产出：动作与台词。"""

    action: str = Field(description="角色做了什么（第三人称，简短；可为空字符串）")
    dialogue: str = Field(description="角色说了什么（可为空字符串）")


class PlayerTurn(ActorTurn):
    """TRPG 模式下玩家 Agent 的产出：多了"要判定的尝试"与"桌外发言"两层。"""

    attempt: str = Field(
        default="",
        description="这一轮想尝试的、结果不确定的行动（撬锁、说服守卫、翻墙……），写清楚做什么；没有就留空",
    )
    ooc: str = Field(
        default="",
        description="跳出角色对同桌玩家说的话（卡住了、看不懂线索、想跳过……）；没有就留空",
    )


class ActorAgentBuilder(Protocol):
    """按角色档案构造一次性实例。player_persona 非空 = TRPG 模式的玩家 Agent。"""

    def __call__(
        self,
        profile: CharacterProfile,
        model: str | None = None,
        player_persona: str | None = None,
    ) -> Agent[None, ActorTurn]: ...
