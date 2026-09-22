"""角色实例 agent 的接口。

实例是临时的（PRD §6.2）：不持有可变状态，每幕由推演循环从持久层 hydrate 出
context 后构造，退出时由推演循环负责回写。

P2（可见性由构造保证）：构造出的 agent 只携带角色自身档案；该角色"知道什么"
由调用方以消息历史（hydration 投影）传入，不进 instructions。
"""

from typing import Protocol

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from fireside_world import CharacterProfile


class ActorTurn(BaseModel):
    """角色在一轮中的产出：动作与台词。"""

    action: str = Field(description="角色做了什么（第三人称，可为空字符串）")
    dialogue: str = Field(description="角色说了什么（可为空字符串）")


class ActorAgentBuilder(Protocol):
    """按角色档案构造一次性实例。model 为 pydantic-ai 模型标识，None 取全局默认。"""

    def __call__(self, profile: CharacterProfile, model: str | None = None) -> Agent[None, ActorTurn]: ...
