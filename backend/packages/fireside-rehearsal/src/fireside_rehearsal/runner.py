"""推演循环（PRD §8.1）：

驱动席给出方向 → 角色实例在方向指引下推演 → 总结三项 → 驱动席给下一幕方向

一幕内可以串行追加多段（ADR-0002）：公屏段、私聊段、驱动席亲笔旁白。
"""

from typing import Protocol

from fireside_rehearsal.act import Act


class ActRunner(Protocol):
    async def run_act(self, branch_id: str, direction: str) -> Act:
        """在某条分支的 tip 上开新幕（parent = 当前 tip）并跑完开场段：
        导演提示（编剧模式）→ 旁白 → 各角色按席位轮流演出 → 总结三项。

        direction 是意图而非台词、目的地而非路径（PRD §8.2 规则一 / 二）；TRPG 模式下是障碍。
        返回的 Act 带 summary，尚未定稿——定稿是驱动席的显式动作（timeline.commit）。
        轮到人占的席位时停下，返回的 Act.awaiting 非空。
        """
        ...

    async def add_public_segment(self, act_id: str, rounds: int = 1) -> Act: ...

    async def add_private_segment(self, act_id: str, member_ids: list[str], rounds: int = 2) -> Act:
        """幕内开辟一段私聊（§6.4）：只有成员能看见内容；关闭时向主公屏投递降级摘要。"""
        ...

    async def submit_turn(self, act_id: str, character_id: str, action: str, dialogue: str) -> Act:
        """人占的席位写下这一轮，推演循环接着往下跑。"""
        ...
