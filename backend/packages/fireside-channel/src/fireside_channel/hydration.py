"""Hydration：实例 context = f(分支历史, channel 成员资格, 角色档案)（PRD §7.3）。

可见性在这一步由构造保证：非成员 channel 的内容根本不出现在投影里，
不依赖模型"假装没看见"。隔离必须发生在写入分流，不能发生在蒸馏之后。

版本语义（ADR-0001）：分支历史 = at_act_id 的祖先链（timeline 域的 lineage）。
换分支 = 换自变量重新推导，Agent 没有需要回滚的会话状态；
分岔点之前的投影可按 act_id 缓存，act 不可变故缓存永不失效、跨分支共享。
"""

from typing import Protocol

from fireside_channel.channel import Channel
from fireside_channel.screen import Message


class Hydrator(Protocol):
    def visible_channel_ids(self, character_id: str, channel: Channel) -> set[str]:
        """该角色能看见的 channel：主公屏 + 其具有成员资格的子 channel。
        裁定子 channel 没有角色成员，任何角色都看不见它的过程（结果另行公开）。"""
        ...

    def hydrate(
        self,
        character_id: str,
        channel: Channel,
        at_act_id: str | None,
        draft_act_id: str | None = None,
    ) -> list[Message]:
        """返回该角色在某个分支位置上"应知"的消息投影。

        投影 = lineage(at_act_id)（再加上正在进行的草稿幕）上每幕的消息，
        过滤到 visible_channel_ids，按（幕深度, seq）拼接。
        压缩 / 蒸馏是正交问题，发生在这条已过滤的流内部，不在此接口。
        """
        ...
