"""Agent 端口的 LLM 实现（07-rehearsal.md §3.2，D-029 受限输出）。

只 import ``fireside_llm`` 的网关；提示词是实施细节，这里只保证设计要求写进提示词的约束：
- 导演"给梗概不给台词"、不泄露其他席位的指令（PRD §8.2 规则一）；
- 旁白在编剧写法下绝不含方向原文（D-010）；
- 总结：闸一（约束未来吗）、报告偏离不复述剧情、偏离两类定义、facts_invoked 含义（PRD §7.1 / §8.4）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, Literal

from fireside_kernel.triple import Triple
from fireside_llm import CallContext, Gateway, Message
from pydantic import BaseModel, Field

from fireside_rehearsal.domain.model import (
    Achievement,
    CandidateSketch,
    Deviation,
    Direction,
    Summary,
    Usage,
)
from fireside_rehearsal.domain.ports import SeatInfo, StateDigest, TurnHints, TurnResult

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ 受限输出 schema
class TripleOut(BaseModel):
    subject: str = Field(description="主语实体 id（ent_…）")
    predicate: str = Field(description="受控谓词之一")
    object: str | None = Field(default=None, description="宾语实体 id（ent_…）")
    object_literal: str | None = Field(default=None, description="字面量宾语（当宾语不是实体时）")
    qualifier: str | None = None


class SubChannelRequestOut(BaseModel):
    kind: Literal["private", "ooc"] = "private"
    with_seat_ids: list[str] = Field(default_factory=list)


class ModifierOut(BaseModel):
    label: str
    value: int = 0


class CheckRequestOut(BaseModel):
    skill: str
    intent: str = ""
    difficulty: int | None = None
    modifiers: list[ModifierOut] = Field(default_factory=list)


class TurnOutput(BaseModel):
    speech: str | None = Field(default=None, max_length=1200, description="角色说出口的话（不含引号）")
    action: str | None = Field(default=None, max_length=600, description="角色的动作")
    structured: TripleOut | None = None
    request_sub_channel: SubChannelRequestOut | None = None
    check_request: CheckRequestOut | None = None


class InstructionOut(BaseModel):
    instruction: str = Field(description="给这个席位的幕前指令：梗概与意图，不写台词")


class PickOut(BaseModel):
    seat_id: str


class NarrationOut(BaseModel):
    text: str


class AchievementOut(BaseModel):
    goal: str
    status: Literal["achieved", "partial", "missed"] = "partial"
    evidence_event_ids: list[str] = Field(default_factory=list)


class DeviationOut(BaseModel):
    kind: Literal["within_direction", "outside_direction"] = "within_direction"
    text: str
    evidence_event_ids: list[str] = Field(default_factory=list)


class CandidateOut(BaseModel):
    statement: str
    structured: TripleOut | None = None
    gate1_reason: str = ""
    source_event_ids: list[str] = Field(default_factory=list)


class SummaryOut(BaseModel):
    achievement: list[AchievementOut] = Field(default_factory=list)
    deviations: list[DeviationOut] = Field(default_factory=list)
    candidates: list[CandidateOut] = Field(default_factory=list)
    facts_invoked: list[str] = Field(default_factory=list)


class SuggestionOut(BaseModel):
    axis_value: str
    text: str


class SuggestionsOut(BaseModel):
    suggestions: list[SuggestionOut] = Field(default_factory=list)


class DirectionOut(BaseModel):
    text: str
    granularity: Literal["intent", "scene"] = "intent"


def triple_dict(t: TripleOut | None) -> dict[str, Any] | None:
    if t is None:
        return None
    obj: Any = t.object if t.object else ({"literal": t.object_literal} if t.object_literal else None)
    if obj is None:
        return None
    return {"subject": t.subject, "predicate": t.predicate, "object": obj, "qualifier": t.qualifier}


def _ctx(attribution: Any) -> CallContext:
    return attribution if isinstance(attribution, CallContext) else CallContext()


PREDICATE_HINT = (
    "可用的关系词：located_in(位于) status_is(状态是) owns(拥有) related_to(关系是) knows(知道) believes(以为) "
    "wants(想要) hostile_to(敌对于) allied_with(结盟) member_of(属于) has_trait(特质) owes(欠) holds(持有)。"
)


# ------------------------------------------------------------------ 实现
class LlmActorAgent:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def take_turn(self, ctx: Any, seat: SeatInfo, hints: TurnHints, attribution: Any) -> TurnResult:
        persona_line = (
            f"你在扮演一位玩家，玩家风格：{hints.player_persona}。你操纵的角色是{seat.name}。"
            if hints.persona_kind == "player"
            else f"你是{seat.name}。"
        )
        system = "\n".join(
            [
                persona_line,
                "只根据下面'你知道的'和'你记得的'行动；你不知道的事，你就是不知道。不要替别人说话或行动。",
                f"你此刻身处：{hints.scope_label}。",
                "输出你这一回合说的话（speech）和 / 或做的事（action）。",
                "如果你的言行确立了一件会约束之后剧情的事，可以在 structured 里用实体 id 写成三元组。" + PREDICATE_HINT,
                (
                    "如果你想与某些在场的人私下说话，可以在 request_sub_channel 里申请（只能申请，不能自己开）。"
                    if hints.allow_private_request
                    else "不要申请私下说话。"
                ),
                (
                    "当你的行动成败不确定时，可以在 check_request 里请求检定（skill / intent）。"
                    if hints.allow_check
                    else "不要请求检定。"
                ),
                ("上一条是检定的结果，请承接它做出反应。" if hints.after_check_result else ""),
            ]
        )
        present = "、".join(f"{p.name}（席位 {p.seat_id}）" for p in hints.present)
        user = "\n\n".join(
            [
                ctx.as_text() if hasattr(ctx, "as_text") else str(ctx),
                f"在场的人：{present}",
                "实体：" + "；".join(hints.entity_index) if hints.entity_index else "",
                "轮到你了。",
            ]
        )
        out, _ = self.gateway.call(
            "actor_turn",
            [Message(role="system", content=system), Message(role="user", content=user)],
            ctx=_ctx(attribution),
            output_schema=TurnOutput,
        )
        speech = (out.speech or "").strip() or None
        action = (out.action or "").strip() or None
        if speech is None and action is None:
            logger.info("actor %s produced neither speech nor action; recording silence", seat.seat_id)
            action = "沉默了片刻。"
        return TurnResult(
            speech=speech,
            action=action,
            structured=triple_dict(out.structured),
            request_sub_channel=out.request_sub_channel.model_dump() if out.request_sub_channel else None,
            check_request=out.check_request.model_dump() if out.check_request else None,
        )


class LlmDirectorAgent:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def instruct(self, direction: Direction, digest: StateDigest, seat: SeatInfo, attribution: Any) -> str:
        system = (
            "你是导演。根据本幕方向，给指定的一位演员写一段幕前指令：只写梗概与意图（他想要什么、可以怎么做），"
            "绝不写台词；不要透露给其他演员的指令；占位符（如'必须有人背叛'）缺省不指派给具体的人。"
        )
        placeholders = "；".join(p.function for p in direction.placeholders)
        user = (
            f"本幕方向：{direction.text}\n占位：{placeholders or '无'}\n\n{digest.as_text()}\n\n"
            f"这段指令给：{seat.name}（{seat.persona}）"
        )
        out, _ = self.gateway.call(
            "director_instruct",
            [Message(role="system", content=system), Message(role="user", content=user)],
            ctx=_ctx(attribution),
            output_schema=InstructionOut,
        )
        return out.instruction.strip() or f"这一幕里，{seat.name}按自己的想法行动。"

    def pick_next(self, digest: StateDigest, candidates: Sequence[SeatInfo], attribution: Any) -> str:
        if len(candidates) == 1:
            return candidates[0].seat_id
        user = digest.as_text() + "\n\n下一个由谁行动？候选：" + "、".join(f"{c.name}={c.seat_id}" for c in candidates)
        try:
            out, _ = self.gateway.call(
                "director_instruct", [Message(role="user", content=user)], ctx=_ctx(attribution), output_schema=PickOut
            )
            ids = {c.seat_id for c in candidates}
            if out.seat_id in ids:
                return out.seat_id
        except Exception:  # noqa: BLE001 - 选人失败退回轮流
            logger.warning("director pick_next failed; falling back to first candidate", exc_info=True)
        return candidates[0].seat_id


class LlmNarratorAgent:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def narrate(self, kind: str, source_text: str, digest: StateDigest, attribution: Any) -> str:
        system = {
            "scene_opening": "你是旁白。用两三句话交代场景：时间、地点、气氛、谁在场。不要替角色做决定，不要预告剧情走向。",
            "obstacle": "你是主持人。把下面这道障碍以公开的方式呈现给在场所有角色，描述局面，不要替角色做决定。",
            "interlude": "你是旁白。用一两句话承接刚才发生的事。",
        }.get(kind, "你是旁白。")
        user = f"{source_text}\n\n{digest.as_text()}"
        out, _ = self.gateway.call(
            "narrator",
            [Message(role="system", content=system), Message(role="user", content=user)],
            ctx=_ctx(attribution),
            output_schema=NarrationOut,
        )
        return out.text.strip() or "（夜色渐深。）"


class LlmSummaryAgent:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def summarize(
        self,
        direction: Direction | None,
        events: Sequence[Any],
        facts: Sequence[Any],
        digest: StateDigest,
        attribution: Any,
    ) -> Summary:
        system = "\n".join(
            [
                "你在给一幕推演做总结，只输出三项：",
                "1. achievement：方向里的每个目标达成了吗（achieved/partial/missed），给出证据事件 id；",
                "2. deviations：报告偏离，不复述剧情。within_direction = 在方向允许范围内的意外；"
                "outside_direction = 越出了方向；",
                "3. candidates：值得记成设定的新事实。闸一：只收'会约束未来'的事（例：'守卫被杀'约束未来；"
                "'他咳嗽了一声'不约束）。每条给出 gate1_reason 与证据事件 id，可选三元组。" + PREDICATE_HINT,
                "另外列出 facts_invoked：本幕里哪些既有设定实际起了作用（用设定 id）。",
                "不要输出归属层与知晓者——那由系统根据出处计算。",
            ]
        )
        ev_lines = [f"[{e.id}] {getattr(e, 'speaker', '') or ''}{e.kind}: {e.content.text}" for e in events]
        fact_lines = [f"[{f.id}] {f.statement}" for f in facts]
        user = "\n\n".join(
            [
                f"本幕方向：{direction.text if direction else '（无）'}",
                "本幕发生的事：\n" + "\n".join(ev_lines),
                "既有设定：\n" + "\n".join(fact_lines),
                "实体：" + "；".join(digest.entity_index),
            ]
        )
        out, usage = self.gateway.call(
            "summary",
            [Message(role="system", content=system), Message(role="user", content=user)],
            ctx=_ctx(attribution),
            output_schema=SummaryOut,
        )
        return Summary(
            achievement=tuple(
                Achievement(goal=a.goal, status=a.status, evidence_event_ids=tuple(a.evidence_event_ids))
                for a in out.achievement
            ),
            deviations=tuple(
                Deviation(kind=d.kind, text=d.text, evidence_event_ids=tuple(d.evidence_event_ids))
                for d in out.deviations
            ),
            candidates=tuple(
                CandidateSketch(
                    statement=c.statement,
                    structured=Triple.from_dict(triple_dict(c.structured)),
                    gate1_reason=c.gate1_reason,
                    source_event_ids=tuple(c.source_event_ids),
                )
                for c in out.candidates
            ),
            facts_invoked=tuple(out.facts_invoked),
            model=getattr(usage, "model", None),
            usage=Usage(
                calls=1,
                tokens_in=getattr(usage, "tokens_in", 0),
                tokens_out=getattr(usage, "tokens_out", 0),
                cost_usd_micros=getattr(usage, "cost_usd_micros", 0),
            ),
        )


class LlmDirectionAssistant:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def suggest(self, axis: str, values: Sequence[str], digest: StateDigest, attribution: Any) -> list[dict[str, str]]:
        system = (
            "你在帮作者想下一幕的方向。沿着指定的分歧方向，为每个允许的取值各写一条方向："
            "给意图不给台词；每条一两句。axis_value 必须原样取自允许的取值。"
        )
        user = f"分歧方向：{axis}\n允许的取值：{'、'.join(values)}\n\n{digest.as_text()}"
        out, _ = self.gateway.call(
            "direction_suggest",
            [Message(role="system", content=system), Message(role="user", content=user)],
            ctx=_ctx(attribution),
            output_schema=SuggestionsOut,
        )
        return [{"axis_value": s.axis_value, "text": s.text} for s in out.suggestions]


class LlmDriverAgent:
    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def propose_direction(self, kind: str, digest: StateDigest, attribution: Any) -> Direction:
        system = "你坐在驱动席上，为下一幕写方向。" + (
            "写成目的地：这一幕要走到哪里，给意图不给台词。"
            if kind == "destination"
            else "写成障碍：这一幕角色们要面对什么局面，不规定他们怎么应对。"
        )
        out, _ = self.gateway.call(
            "driver_autopilot",
            [Message(role="system", content=system), Message(role="user", content=digest.as_text())],
            ctx=_ctx(attribution),
            output_schema=DirectionOut,
        )
        text = out.text.strip() or "让局面向前推进一步。"
        return Direction(text=text, granularity=out.granularity, kind=kind)  # type: ignore[arg-type]
