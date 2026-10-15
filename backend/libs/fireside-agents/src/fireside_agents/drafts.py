"""模型边写边显示的草稿（D-070）：引擎或网关的累计输出 → 已经写出的那部分文字。

只供界面实时显示：不落库、不进任何角色的上下文；结果以完整验证后的输出为准。
重试时新的模型响应从头累计，草稿会变短再长回来。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from fireside_agents.contracts import TurnDraft
from fireside_agents.outputs import TurnDraftOut, parse_partial


class _PartialText(BaseModel):
    text: str | None = None


class _PartialInstruction(BaseModel):
    instruction: str | None = None


def text_projector(
    on_text: Callable[[str], None], *, field: Literal["text", "instruction"] = "text"
) -> Callable[[str], None]:
    """单字段输出（旁白、念头的 ``text``，幕前指令的 ``instruction``）→ 这个字段已经写出的部分；变了才回调。"""
    last = ""

    def project(raw: str) -> None:
        nonlocal last
        if field == "instruction":
            instruction = parse_partial(raw, _PartialInstruction)
            text = instruction.instruction if instruction is not None else None
        else:
            plain = parse_partial(raw, _PartialText)
            text = plain.text if plain is not None else None
        if text and text != last:
            last = text
            on_text(text)

    return project


class TurnDrafter:
    """一个演员回合的草稿：念头（可以有几段）、台词、动作，任何一处变了就回调整份快照（累计全文）。

    念头来自内心独白（每回合先想一次，或回合中经工具想）；台词与动作来自演员这一回合的结构化输出。
    """

    def __init__(self, on_draft: Callable[[TurnDraft], None]) -> None:
        self.on_draft = on_draft
        self._thoughts: list[str] = []  # 已经想完的念头
        self._thinking = ""  # 正在写的念头
        self._speech = ""
        self._action = ""
        self._last = TurnDraft()
        self._thought = text_projector(self._think)

    def output(self, raw: str) -> None:
        """演员 loop 的累计输出（``TurnOutput`` 的 JSON）。"""
        partial = parse_partial(raw, TurnDraftOut)
        if partial is None:
            return
        self._speech, self._action = partial.speech or "", partial.action or ""
        self._emit()

    def thought(self, raw: str) -> None:
        """内心独白调用的累计输出（``InnerMonologueOut`` 的 JSON）。"""
        self._thought(raw)

    def thought_done(self, text: str) -> None:
        self._thoughts.append(text)
        self._thinking = ""
        self._thought = text_projector(self._think)
        self._emit()

    def _think(self, text: str) -> None:
        self._thinking = text
        self._emit()

    def _emit(self) -> None:
        inner = (*self._thoughts, self._thinking) if self._thinking else tuple(self._thoughts)
        draft = TurnDraft(inner=tuple(t for t in inner if t.strip()), speech=self._speech, action=self._action)
        if draft == self._last or not (draft.inner or draft.speech or draft.action):
            return
        self._last = draft
        self.on_draft(draft)


__all__ = ["TurnDrafter", "text_projector"]
