"""内心独白（20-agents.md §4.2，D-055）。

独白**不是**模型的 thinking：它另起一次模型调用，输入只有角色视角的东西（档案、世界观、hydrate 出的
角色上下文、此刻局面与"想什么"），不含本回合实例的消息历史、不含任何 thinking。产出是角色的声音。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from fireside_llm import CallContext, Gateway, Message
from pydantic import ConfigDict, field_validator

from fireside_agents.config import AgentsConfig
from fireside_agents.model import AgentProfile
from fireside_agents.outputs import InnerMonologueOut

logger = logging.getLogger(__name__)

PURPOSE = "inner_monologue"


def _length_instruction(max_chars: int) -> str:
    return (
        f"全文最多 {max_chars} 个字符，汉字、其他文字、标点和空格都计数。"
        f"先按约 {max_chars * 3 // 4} 个字符规划，只写此刻最相关的一两个念头，"
        "保留关键条件和不确定性；不必复述全部经过。在上限内说完，不要留下残句。"
    )


def _bounded_inner_output(max_chars: int) -> type[InnerMonologueOut]:
    """本次调用独占长度约束；超长结果交给网关现有的输出修复，不截断念头。"""

    class BoundedInnerMonologueOut(InnerMonologueOut):
        model_config = ConfigDict(title="InnerMonologueOut")

        @field_validator("text")
        @classmethod
        def complete_within_limit(cls, text: str) -> str:
            normalized = " ".join(text.split())
            if len(normalized) > max_chars:
                raise ValueError(
                    f"独白超过 {max_chars} 字符上限（当前 {len(normalized)} 字符）。"
                    f"{_length_instruction(max_chars)}请重写完整念头，不要接续残句或截掉结尾。"
                )
            return normalized

    return BoundedInnerMonologueOut


@dataclass(frozen=True, kw_only=True)
class InnerContext:
    """独白看得见的全部东西（都已经过 INV-1 的过滤）。"""

    name: str
    persona: str = ""
    context_text: str = ""  # hydrate 出的角色上下文（与本回合实例拿到的相同）
    moment: str = ""  # 此刻局面：在场者、场合、上一句是谁说了什么
    recent_inner: tuple[str, ...] = ()  # 这条线上最近想过的


class InnerVoice:
    def __init__(self, gateway: Gateway, config: AgentsConfig | None = None) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()

    def _messages(self, profile: AgentProfile, ic: InnerContext, about: str) -> list[Message]:
        system = "\n".join(
            line
            for line in (
                f"你是{ic.name}。下面写的是你此刻心里的念头——只有你自己听得见，不是说出口的话。",
                "用第一人称，口语，短句；可以犹豫、矛盾、带情绪。不要解释你在做什么，不要提'扮演''角色'这类出戏的词。",
                "你只知道下面'你知道的'和'你记得的'；你不知道的事，你就是不知道。",
                "可见事件中标为动作的内容是已经发生的经过，按顺序承接；台词只是说话人的说法或承诺。",
                "导演指令、思考话题和既有独白不代表新事件已经发生，也不能据此重置人物位置或物件状态。",
                "可以猜测、误解或用心理比喻表达感受，保留自己的信念与看法；"
                "没有可见事件支持时，不要把它们写成已核实的经过。",
                f"你的性格：{ic.persona}" if ic.persona else "",
                f"你看世界的方式：{profile.worldview}" if profile.worldview else "",
                f"你的口吻：{profile.style}" if profile.style else "",
                _length_instruction(profile.monologue.max_chars),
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
                f"思考话题（不作为新增事件证据）：{about.strip() or '此刻'}",
            )
            if part
        )
        return [Message("system", system), Message("user", user)]

    async def aspeak(
        self,
        profile: AgentProfile,
        ic: InnerContext,
        about: str,
        ctx: CallContext,
        *,
        on_output: Callable[[str], None] | None = None,
    ) -> str:
        """想一次。``on_output`` 收到这次调用的累计输出（``InnerMonologueOut`` 的 JSON），供回合草稿显示。"""
        out, _ = await self.gateway.call(
            PURPOSE,
            self._messages(profile, ic, about),
            ctx=ctx,
            output_schema=_bounded_inner_output(profile.monologue.max_chars),
            temperature=self.config.monologue_temperature,
            on_output=on_output,
        )
        text = out.text or "……"
        logger.info("inner monologue seat=%s about=%r chars=%d", ctx.seat_id, about[:40], len(text))
        return text


__all__ = ["PURPOSE", "InnerContext", "InnerVoice"]
