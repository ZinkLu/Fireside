"""各角色实例的受限输出 schema（D-029；07-rehearsal.md §2.4）。领域对象的改写在 ``rehearsal``。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PREDICATE_HINT = (
    "可用的关系词：located_in(位于) status_is(状态是) owns(拥有) related_to(关系是) knows(知道) believes(以为) "
    "wants(想要) hostile_to(敌对于) allied_with(结盟) member_of(属于) has_trait(特质) owes(欠) holds(持有)。"
    "status_is 只写会持续的状态，并在 qualifier 里写是哪方面的状态（如 账号、健康、债务）；一时的动作不要写成状态。"
)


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


class InnerMonologueOut(BaseModel):
    text: str = Field(description="第一人称的内心独白：只有你自己听得见的念头，不是说出口的话")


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


def triple_dict(t: TripleOut | None) -> dict[str, Any] | None:  # Triple.from_dict 的 JSON 形状
    """``TripleOut`` → ``Triple.from_dict`` 接受的字典；宾语缺失时返回 None。"""
    if t is None:
        return None
    obj: str | dict[str, str] | None = (
        t.object if t.object else ({"literal": t.object_literal} if t.object_literal else None)
    )
    if obj is None:
        return None
    return {"subject": t.subject, "predicate": t.predicate, "object": obj, "qualifier": t.qualifier}


__all__ = [
    "PREDICATE_HINT",
    "AchievementOut",
    "CandidateOut",
    "CheckRequestOut",
    "DeviationOut",
    "DirectionOut",
    "InnerMonologueOut",
    "InstructionOut",
    "ModifierOut",
    "NarrationOut",
    "PickOut",
    "SubChannelRequestOut",
    "SuggestionOut",
    "SuggestionsOut",
    "SummaryOut",
    "TripleOut",
    "TurnOutput",
    "triple_dict",
]
