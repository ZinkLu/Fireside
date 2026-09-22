"""世界与角色：可 fork 的长期资产（PRD §6）。角色持久，实例临时（实例在 channel 域）。"""

from pydantic import BaseModel, Field

from fireside_world.ids import new_id


class World(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str
    description: str = ""


class CharacterProfile(BaseModel):
    """角色档案（持久层）。实例进入 channel 时从这里 hydrate，退出时回写事件。"""

    id: str = Field(default_factory=new_id)
    world_id: str
    name: str
    persona: str  # 角色人格描述，沿声明的轴设定以防趋同（PRD §8.6）
