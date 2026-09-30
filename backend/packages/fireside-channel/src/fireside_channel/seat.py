"""席位：人与 Agent 等价，随时可换（P3）。人占席位时受同样的可见性约束。"""

from enum import StrEnum

from fireside_world import new_id
from pydantic import BaseModel, Field


class Occupant(StrEnum):
    HUMAN = "human"
    AGENT = "agent"


# 玩家人格（TRPG 模式，PRD §8.6）：测模组测的是玩家会怎么玩，不是角色是谁。
# 受控取值（参照 MeepleLM 五人格），不自由生成——否则会均值收敛成同一个玩家。
PLAYER_PERSONAS: dict[str, str] = {
    "fighter": "爱战斗：遇事先想能不能打，喜欢正面冲突，对拖沓的谈判没耐心",
    "talker": "爱社交：想和每个 NPC 聊聊，喜欢说服、讨价还价和打听消息",
    "breaker": "爱破坏：想试试规则的边界，会去砸东西、偷东西、惹关键 NPC",
    "detail": "爱抠细节：仔细检查每个房间和每句话，追问线索，怀疑一切",
    "explorer": "爱探索：想去地图外的地方，偏离主线去看看拐角后面有什么",
}


class Seat(BaseModel):
    id: str = Field(default_factory=new_id)
    channel_id: str
    character_id: str
    occupant: Occupant = Occupant.AGENT
    is_driver: bool = False  # 驱动席：导演 / 旁白 / 裁定三职能（PRD §8.1）；MVP 由界面的使用者担任
    player_persona: str | None = None  # TRPG 模式下的玩家人格（PLAYER_PERSONAS 的键）
