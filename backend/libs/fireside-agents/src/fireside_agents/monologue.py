"""内心独白（20-agents.md §4.2，D-055）。

独白**不是**模型的 thinking：它另起一次模型调用，输入只有角色视角的东西（档案、世界观、hydrate 出的
角色上下文、此刻局面与"想什么"），不含本回合实例的消息历史、不含任何 thinking。产出是角色的声音。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from fireside_llm import CallContext, Message

from fireside_agents.config import AgentsConfig
from fireside_agents.model import AgentProfile
from fireside_agents.outputs import InnerMonologueOut

logger = logging.getLogger(__name__)

PURPOSE = "inner_monologue"


@dataclass(frozen=True, kw_only=True)
class InnerContext:
    """独白看得见的全部东西（都已经过 INV-1 的过滤）。"""

    name: str
    persona: str = ""
    context_text: str = ""  # hydrate 出的角色上下文（与本回合实例拿到的相同）
    moment: str = ""  # 此刻局面：在场者、场合、上一句是谁说了什么
    recent_inner: tuple[str, ...] = ()  # 这条线上最近想过的


class InnerVoice:
    def __init__(self, gateway: Any, config: AgentsConfig | None = None) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()

    def _messages(self, profile: AgentProfile, ic: InnerContext, about: str) -> list[Message]:
        system = "\n".join(
            line
            for line in (
                f"你是{ic.name}。下面写的是你此刻心里的念头——只有你自己听得见，不是说出口的话。",
                "用第一人称，口语，短句；可以犹豫、矛盾、带情绪。不要解释你在做什么，不要提'扮演''角色''模型'。",
                "你只知道下面'你知道的'和'你记得的'；你不知道的事，你就是不知道。",
                f"你的性格：{ic.persona}" if ic.persona else "",
                f"你看世界的方式：{profile.worldview}" if profile.worldview else "",
                f"你的口吻：{profile.style}" if profile.style else "",
                f"不超过 {profile.monologue.max_chars} 个字。",
            )
            if line
        )
        recent = "\n".join(f"- {t}" for t in ic.recent_inner)
        user = "\n\n".join(
            part
            for part in (
                ic.context_text,
                f"你之前心里想过：\n{recent}" if recent else "",
                f"此刻：{ic.moment}" if ic.moment else "",
                f"想一想：{about.strip() or '此刻'}",
            )
            if part
        )
        return [Message("system", system), Message("user", user)]

    async def aspeak(self, profile: AgentProfile, ic: InnerContext, about: str, ctx: CallContext) -> str:
        out, _ = await self.gateway.acall(
            PURPOSE,
            self._messages(profile, ic, about),
            ctx=ctx,
            output_schema=InnerMonologueOut,
            temperature=self.config.monologue_temperature,
        )
        text = " ".join((out.text or "").split())[: profile.monologue.max_chars]
        if not text:
            text = "……"
        logger.info("inner monologue seat=%s about=%r chars=%d", ctx.seat_id, about[:40], len(text))
        return text


__all__ = ["PURPOSE", "InnerContext", "InnerVoice"]
