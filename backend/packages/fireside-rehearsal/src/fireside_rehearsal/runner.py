"""推演循环（PRD §8.1）：

驱动席给出方向 → 角色实例在方向指引下推演 → 总结三项 → 驱动席给下一幕方向
"""

from typing import Protocol

from fireside_rehearsal.act import Act


class ActRunner(Protocol):
    async def run_act(self, branch_id: str, direction: str) -> Act:
        """在某条分支的 tip 上开新幕（parent = 当前 tip）并跑完它：
        按席位顺序驱动各角色实例演出，写公屏，产出总结三项。

        direction 是意图而非台词、目的地而非路径（PRD §8.2 规则一 / 二）。
        返回的 Act 带 summary，尚未定稿——定稿是驱动席的显式动作（timeline.commit）。
        """
        ...
