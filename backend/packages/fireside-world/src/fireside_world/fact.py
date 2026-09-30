"""Fact：约束未来的设定，资产模型两大类之一（PRD §7）。

归属层由出处直接决定（闸二）：是记录时已知的元数据，不是语义判断。

git 语义（ADR-0001）下 fact 是**不可变的出生记录**：出生值永远不变，模组导出
只读它（§7.4.2"取出生值"）。"生效终止"是另一条记录（FactTermination），归属在
触发它的幕上——A 分支守卫被杀、B 分支还活着，同一条 fact 在两条分支上各自成立。
"""

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from fireside_world.ids import new_id


class Origin(StrEnum):
    """一条写入的出处。"""

    WORLD_IMPORT = "world_import"  # 世界导入：SRD、作者手写设定
    DRIVER = "driver"  # 驱动席（GM / 导演）在幕中确立
    ACTOR = "actor"  # 角色实例（玩家 / 演员 Agent）的行动


class Layer(StrEnum):
    """归属层：决定一条 fact 进不进模组导出（PRD §7.4.2）。"""

    WORLD = "world"
    CHANNEL = "channel"


def layer_for(origin: Origin) -> Layer:
    """归属看出处，不看语义：驱动席与导入写下的是世界层，角色行动产生的是 channel 层。"""
    if origin is Origin.ACTOR:
        return Layer.CHANNEL
    return Layer.WORLD


class Fact(BaseModel):
    """状态的出生记录。写入后不可变。"""

    id: str = Field(default_factory=new_id)
    statement: str
    world_id: str = ""
    origin: Origin
    layer: Layer | None = None  # 留空则由出处推导
    channel_id: str | None = None  # channel 层 fact 的归属 channel
    born_act_id: str | None = None  # 出生的幕；None = 幕外写入（世界导入 / 世界层直接编辑）
    # 仅作者可见：不进任何角色实例的 context（P2）。角色自己知道的秘密写在档案里，
    # 这里只标"不是众所周知"。模组导出时落在 GM notes 而不是正文（§7.4.4）。
    secret: bool = False

    @model_validator(mode="after")
    def _derive_layer(self) -> "Fact":
        if self.layer is None:
            self.layer = layer_for(self.origin)
        return self


class FactTermination(BaseModel):
    """区间终止记录：「守卫被杀」使「守卫在门口」失效。

    只在祖先链包含 act_id 的分支上成立；模组导出无视它（取出生值）。
    """

    id: str = Field(default_factory=new_id)
    fact_id: str
    act_id: str  # 触发终止的幕
    caused_by_event_id: str | None = None
