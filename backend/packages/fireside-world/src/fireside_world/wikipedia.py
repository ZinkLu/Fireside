"""Wikipedia：设定库，一切交付物的结构化表达（PRD §7.1）。

模组与剧本都是它的渲染输出。写入前有两道闸：
- 闸一（约不约束未来）：语义判断，由推演域的总结 agent 完成，产出"设定候选"；
- 闸二（归属层）：出处元数据，写入时由 layer_for 直接决定，不经过 LLM。

冲突不自动裁决：diff 抛给人，由作者决定哪个作数（§9.3）。

版本语义（ADR-0001）：fact 是不可变出生记录，终止是独立记录；
"某分支位置上生效的设定"沿幕的祖先链（timeline 域的 lineage）解析。
"""

from typing import Protocol

from fireside_world.fact import Fact, FactTermination, Layer
from fireside_world.world import CharacterProfile, World


class Wikipedia(Protocol):
    def add_fact(self, fact: Fact) -> None: ...

    def get_fact(self, fact_id: str) -> Fact | None: ...

    def list_facts(
        self,
        world_id: str,
        layer: Layer | None = None,
        channel_id: str | None = None,
    ) -> list[Fact]:
        """出生记录的过滤查询。模组导出 = list_facts(world_id, layer=WORLD)——
        只读出生值，天然无视任何分支上的终止记录（§7.4.2）。"""
        ...

    def effective_facts(
        self,
        world_id: str,
        at_act_id: str | None,
        layer: Layer | None = None,
        draft_act_id: str | None = None,
    ) -> list[Fact]:
        """某个分支位置上仍生效的设定（at_act_id=None = 空线，尚无定稿的幕）。

        世界层：无论出生在哪条线都生效（它是世界的事实，也是模组的内容）；
        channel 层：只有出生于祖先链内的才生效。两者都要排除祖先链内的终止记录。
        draft_act_id：把尚未定稿的草稿幕也算进祖先链（草稿里采纳的设定 / 终止对本线立即可见）。
        这是 hydration 与事前关联提醒（§9.3）读设定的入口。
        """
        ...

    def find_conflicts(self, candidate: Fact) -> list[Fact]:
        """返回与候选设定完全同文的既有条目。语义矛盾由总结 agent 标出，同样抛给人裁决。"""
        ...

    def terminate(self, fact_id: str, at_act_id: str, caused_by_event_id: str | None = None) -> FactTermination:
        """记录一条终止：由某幕中的 event 触发（守卫被杀 → 「守卫在门口」失效）。

        追加记录，不修改出生记录本身；只在包含该幕的分支上生效。
        """
        ...

    def terminations_at(self, act_id: str) -> list[FactTermination]:
        """某一幕里记下的终止。"""
        ...

    def discard_born_in(self, act_id: str) -> None:
        """弃掉草稿幕时，连带删除出生在该幕的设定与该幕记下的终止。已定稿的幕不可变，调用方负责保证。"""
        ...

    def revise(self, fact_id: str, *, statement: str | None = None, secret: bool | None = None) -> Fact:
        """修订幕外写下的设定（世界导入 / 驱动席手写）。幕内出生的设定不可改陈述（它是那一幕的记录），
        只能改可见性；修订取最新值（待决 #12 的倾向）。"""
        ...

    def remove(self, fact_id: str) -> None:
        """删除幕外写下的设定。幕内出生的设定随幕存亡，不单独删。"""
        ...

    def promote(self, fact_id: str) -> Fact:
        """上提到世界层：channel 层 fact 升为世界层，从而进入模组导出（§7.4.2）。

        这是抽取判错时的救济，也是"这次跑出来的设定挺好，收进世界"的落点。
        只改归属层，陈述与出生幕（出处）保持不变；上提后在所有平行线上生效。
        """
        ...


class WorldRepository(Protocol):
    """世界与角色档案的持久化。"""

    def save_world(self, world: World) -> None: ...
    def get_world(self, world_id: str) -> World | None: ...
    def list_worlds(self) -> list[World]: ...
    def save_character(self, character: CharacterProfile) -> None: ...
    def get_character(self, character_id: str) -> CharacterProfile | None: ...
    def list_characters(self, world_id: str) -> list[CharacterProfile]: ...
    def delete_character(self, character_id: str) -> None: ...
