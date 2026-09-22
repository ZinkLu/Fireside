"""席位：人与 Agent 等价，随时可换（P3）。人占席位时受同样的可见性约束。"""

from enum import StrEnum

from pydantic import BaseModel, Field
from fireside_world import new_id


class Occupant(StrEnum):
    HUMAN = "human"
    AGENT = "agent"


class Seat(BaseModel):
    id: str = Field(default_factory=new_id)
    channel_id: str
    character_id: str
    occupant: Occupant = Occupant.AGENT
    is_driver: bool = False  # 驱动席：导演 / 旁白 / 裁定三职能（PRD §8.1）
