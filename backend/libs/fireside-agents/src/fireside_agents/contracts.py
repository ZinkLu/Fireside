"""调用实例时传入的值对象（原 ``rehearsal.domain.ports`` 中的同名类型移到这里；rehearsal 原样再导出）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fireside_agents.ports import SeatLens


@dataclass(frozen=True, kw_only=True)
class SeatInfo:
    seat_id: str
    entity_id: str | None
    name: str
    persona: str = ""
    occupant_kind: str = "agent"


@dataclass(frozen=True, kw_only=True)
class StateDigest:
    """驱动席侧的全知摘要（作者视图，不受 INV-1 约束；零模型调用）。"""

    effective_facts: list[str] = field(default_factory=list)
    recent_summaries: list[dict[str, Any]] = field(default_factory=list)  # 总结的 JSON 载荷（开放）
    current_act_events: list[str] = field(default_factory=list)
    cast: list[SeatInfo] = field(default_factory=list)
    scene: str = ""
    entity_index: list[str] = field(default_factory=list)  # "名字(ent_id)"

    def as_text(self) -> str:
        parts = []
        if self.scene:
            parts.append("场次：" + self.scene)
        if self.cast:
            parts.append("在场：" + "、".join(f"{c.name}（{c.persona}）" if c.persona else c.name for c in self.cast))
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
        return "\n\n".join(parts)


@dataclass(frozen=True, kw_only=True)
class TurnHints:
    is_key_act: bool = False
    persona_kind: str = "character"
    player_persona: dict[str, Any] | None = None  # 玩家画像 JSON（开放）
    after_check_result: bool = False
    scope_label: str = "公开场合"
    allow_check: bool = False
    allow_private_request: bool = False
    present: list[SeatInfo] = field(default_factory=list)
    entity_index: list[str] = field(default_factory=list)
    lens: SeatLens | None = None  # 本席位的只读镜头（工具用）；None = 不提供需要读数据的工具
    dry_run: bool = False  # 试调用（20-agents.md §6）：只写 trace，不落事件


__all__ = ["SeatInfo", "StateDigest", "TurnHints"]
