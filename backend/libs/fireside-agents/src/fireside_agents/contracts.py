"""调用实例时传入的值对象（原 ``rehearsal.domain.ports`` 中的同名类型移到这里；rehearsal 原样再导出）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fireside_kernel.ids import EntityId, SeatId

if TYPE_CHECKING:
    from fireside_agents.ports import SeatLens


def participating_cast_text(names: str) -> str:
    """幕登记名单用于识别角色，不从席位配置推断即时位置或子场受众。"""
    return (
        f"本幕参与角色（登记席位）：{names or '未提供'}。\n"
        "名单不表示人物当前同处一地，也不表示本次发言的受众。"
        "人物位置、离场及道具状态依据你可见的最近已发生动作续接；"
        "轮到下一回合不会重置已经完成的动作。"
    )


@dataclass(frozen=True, kw_only=True)
class SeatInfo:
    seat_id: SeatId
    entity_id: EntityId | None
    name: str
    persona: str = ""
    occupant_kind: str = "agent"


@dataclass(frozen=True, kw_only=True)
class StateDigest:
    """驱动席侧的全知摘要（作者视图，不受 INV-1 约束；零模型调用）。"""

    effective_facts: list[str] = field(default_factory=list)
    recent_summaries: list[dict[str, Any]] = field(default_factory=list)  # 总结的 JSON 载荷（开放）
    current_act_events: list[str] = field(default_factory=list)
    visible_history_events: tuple[str, ...] = ()
    visible_history_omitted_events: int = 0
    visible_history_suppressed: bool = False  # 连历史省略提示都容不下时，仅保留元信息，不增加请求文本。
    cast: list[SeatInfo] = field(default_factory=list)
    scene: str = ""
    entity_index: list[str] = field(default_factory=list)  # "名字(ent_id)"
    director_execution_context: str = ""  # 仅导演生成指令时使用，不属于角色可见的场景事实。

    def director_text(self) -> str:
        """导演专用输入；普通摘要不渲染运行计划的执行边界。"""
        return "\n\n".join(part for part in (self.as_text(), self.director_execution_context) if part)

    def history_text(self) -> str:
        """收令者前幕可见原始事件的有界窗口；不代替作者总结或全部已知事项。"""
        if self.visible_history_suppressed or (
            not self.visible_history_events and not self.visible_history_omitted_events
        ):
            return ""
        lines = ["前幕可见历史（有界窗口，原始事件）：", *self.visible_history_events]
        if self.visible_history_omitted_events:
            lines.append(f"〔已省略较早的{self.visible_history_omitted_events}条可见事件；未展示不代表不知道。〕")
        return "\n".join(lines)

    def as_text(self) -> str:
        parts = []
        if self.scene:
            parts.append("场次：" + self.scene)
        if self.cast:
            parts.append(
                participating_cast_text(
                    "、".join(f"{c.name}（{c.persona}）" if c.persona else c.name for c in self.cast)
                )
            )
        if self.effective_facts:
            parts.append("此刻作数的设定：\n" + "\n".join(f"- {f}" for f in self.effective_facts))
        if self.recent_summaries:
            lines = []
            for s in self.recent_summaries:
                ach = "；".join(a.get("goal", "") + "：" + a.get("status", "") for a in s.get("achievement", []))
                lines.append(f"- 第{s.get('depth')}幕：{ach}")
            parts.append("前几幕：\n" + "\n".join(lines))
        if self.current_act_events:
            parts.append("本幕到目前为止：\n" + "\n".join(self.current_act_events))
        if history := self.history_text():
            parts.append(history)
        return "\n\n".join(parts)


@dataclass(frozen=True, kw_only=True)
class TurnDraft:
    """回合进行中模型已经写出的念头、台词与动作（累计全文，不是增量）。

    只供界面实时显示：不落库、不进任何角色的上下文；回合的结果以完整验证后的输出为准。
    """

    inner: tuple[str, ...] = ()  # 这一回合的念头：已经想完的，加上正在想的那段
    speech: str = ""
    action: str = ""


@dataclass(frozen=True, kw_only=True)
class TurnHints:
    is_key_act: bool = False
    persona_kind: str = "character"
    player_persona: dict[str, Any] | None = None  # 玩家画像 JSON（开放）
    after_check_result: bool = False
    scope_label: str = "公开场合"
    allow_check: bool = False
    allow_private_request: bool = False
    present: list[SeatInfo] = field(default_factory=list)  # 本幕登记名单，非即时物理在场或当前子场受众。
    entity_index: list[str] = field(default_factory=list)
    lens: SeatLens | None = None  # 本席位的只读镜头（工具用）；None = 不提供需要读数据的工具
    dry_run: bool = False  # 试调用（20-agents.md §6）：只写 trace，不落事件
    on_draft: Callable[[TurnDraft], None] | None = None  # 回合进行中的念头、台词与动作（实时显示）；None = 不流式


__all__ = ["SeatInfo", "StateDigest", "TurnDraft", "TurnHints", "participating_cast_text"]
