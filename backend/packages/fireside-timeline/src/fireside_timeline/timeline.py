"""版本模型（PRD §10 / ADR-0001）：git 的对象模型，不是 git 的文件存储。

- 幕（Act，rehearsal 域）= commit：定稿后不可变，parent_act_id 连成一棵树
  （无 merge，故是树非 DAG）
- Branch = ref：指向 tip 幕的可移动指针；分支 = 新建一个 ref，O(1)、零拷贝
  （P5"像撤销一样便宜"）
- 正传（canon）= channel 上的一个指针；废弃分支不需要额外设计，
  它们就是未被正传指向的 ref（番外 / 弃稿）

Agent 会话不需要版本化：实例 context 是 (lineage × 成员资格 × 档案) 的纯函数，
换分支 = 重新 hydrate；分岔点之前的蒸馏缓存按 act_id 做 key，跨分支天然共享。

跨域引用一律用 id（act_id / fact_id），本协议不导入 rehearsal 的模型。
"""

from typing import Protocol

from fireside_world import Fact, new_id
from pydantic import BaseModel, Field


class Branch(BaseModel):
    """ref：一条平行线。术语包装（P6）：界面上叫"平行线 / 番外"，不叫 branch。"""

    id: str = Field(default_factory=new_id)
    channel_id: str
    name: str  # 用户可见名：正传 / 番外·李四活着……
    tip_act_id: str | None = None  # None = 空分支（尚无定稿的幕）


class CanonPointer(BaseModel):
    """正传指针：一个 channel 一个。id 即 channel_id。"""

    id: str
    branch_id: str


class Timeline(Protocol):
    def create_branch(self, channel_id: str, from_act_id: str | None, name: str) -> Branch:
        """从某幕开出新时间线（from_act_id=None = 从头开始）。只建 ref，不拷贝任何数据。"""
        ...

    def list_branches(self, channel_id: str) -> list[Branch]: ...

    def get_branch(self, branch_id: str) -> Branch | None: ...

    def canon(self, channel_id: str) -> Branch | None:
        """正传指针。剧本导出、Wikipedia 的 canon 视图都跟着它走。"""
        ...

    def set_canon(self, branch_id: str) -> None: ...

    def rename_branch(self, branch_id: str, name: str) -> Branch: ...

    def commit(self, branch_id: str, act_id: str) -> None:
        """这一幕定稿：幕封为不可变节点，分支 tip 前移。

        前置条件：act.parent_act_id == 该分支当前 tip（公屏 append-only 由此保证）。
        """
        ...

    def lineage(self, act_id: str) -> list[str]:
        """从首幕到该幕的 act id 链。hydration、公屏阅读顺序、
        fact 生效区间解析、语义 diff 的轨迹对比都建立在它上面。"""
        ...

    def fork_point(self, act_a: str | None, act_b: str | None) -> str | None:
        """两个位置的最近公共祖先幕（None = 从头就分开了）。对照视图从这里往后比。"""
        ...

    def cherry_pick_fact(self, fact_id: str, to_branch_id: str) -> Fact:
        """从废弃分支摘一条 fact 回正传：复制出生记录，归属到目标分支的 tip 幕。"""
        ...
