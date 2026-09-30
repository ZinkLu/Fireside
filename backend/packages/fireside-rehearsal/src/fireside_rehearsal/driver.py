"""驱动席的三个职能中需要 LLM 的部分（PRD §8.1）。驱动席本身由人担任，
这些 agent 是它的助手：人没亲笔写的，由它们补上。

- 导演：幕前把整幕方向拆成每个角色的私下提示（IBSEN 的 director-actor）。
  给梗概不给台词（§8.2 规则一）；提示落在各自的导演指令子 channel，角色之间互不可见。
- 旁白：主公屏上的环境描述，所有在场者可见；不泄露任何人的意图。
- 裁定：给一次尝试定检定项与难度；掷骰由代码完成，模型不碰随机数。
"""

from pydantic import BaseModel, Field


class DirectorNote(BaseModel):
    character: str = Field(description="角色名，与给出的名单完全一致")
    note: str = Field(description="只给这个角色的私下提示：意图与要到达的地方，不写台词")


class DirectorOutput(BaseModel):
    notes: list[DirectorNote]


class NarrationOutput(BaseModel):
    text: str = Field(description="旁白正文")


class AdjudicationOutput(BaseModel):
    skill: str = Field(description="检定项，如 力量 / 说服 / 察觉 / 潜行")
    difficulty: int = Field(description="难度，5（很容易）到 25（几乎不可能）")
