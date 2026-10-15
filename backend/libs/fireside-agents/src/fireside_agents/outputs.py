"""各角色实例的受限输出 schema（D-029；07-rehearsal.md §2.4）。领域对象的改写在 ``rehearsal``。"""

from __future__ import annotations

import re
from typing import Any, Literal, Self

from fireside_kernel.ids import EventId, SeatId
from pydantic import BaseModel, Field, TypeAdapter, model_validator
from pydantic import ValidationError as PydanticValidationError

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
    qualifier: str | None = Field(
        default=None, description="限定语：状态的方面；承诺/打算/待办/自述等未决或条件状态必须写在这里"
    )


class SubChannelRequestOut(BaseModel):
    kind: Literal["private", "ooc"] = "private"
    with_seat_ids: list[SeatId] = Field(default_factory=list)


class ModifierOut(BaseModel):
    label: str
    value: int = 0


class CheckRequestOut(BaseModel):
    skill: str
    intent: str = ""
    difficulty: int | None = None
    modifiers: list[ModifierOut] = Field(default_factory=list)


# Only the observed cross-field spill is rejected; this is not a markup sanitizer.
_ACTION_PARAMETER_SPILL = re.compile(r'</speech>\s*<parameter\s+name\s*=\s*(["\'])action\1\s*>')
_LITERAL_TEXT = tuple(
    re.compile(pattern)
    for pattern in (
        r"(?<!`)(?P<fence>`{3,})(?!`)[\s\S]*?(?<!`)(?P=fence)`*(?!`)",
        r"(?<!~)(?P<tildes>~{3,})(?!~)[\s\S]*?(?<!~)(?P=tildes)~*(?!~)",
        r"(?<!`)(?P<ticks>`{1,2})(?!`)[\s\S]*?(?<!`)(?P=ticks)(?!`)",
        r"“[^”]*”",
        r"「[^」]*」",
        r"『[^』]*』",
        r"‘[^’]*’",
        r'"(?:\\.|[^"\\])*"',
        r"'(?:\\.|[^'\\])*'",
    )
)


def _action_parameter_spill(speech: str, action: str | None) -> bool:
    if action and action.strip():
        return False
    # Scan independently: an apostrophe in prose must not consume a later code opener.
    literals = [literal for pattern in _LITERAL_TEXT for literal in pattern.finditer(speech)]
    for match in _ACTION_PARAMETER_SPILL.finditer(speech):
        # Explicit code and quoted story text must survive unchanged.
        if any(literal.start() <= match.start() and match.end() <= literal.end() for literal in literals):
            continue
        tail = speech[match.end() :].strip()
        if tail and "</parameter>" not in tail:
            return True
    return False


class TurnOutput(BaseModel):
    speech: str | None = Field(default=None, max_length=1200, description="角色说出口的话（不含引号）")
    action: str | None = Field(default=None, max_length=600, description="角色的动作")
    structured: TripleOut | None = Field(
        default=None,
        description="本回合确立的最重要一条事实三元组，至多一条（不是列表）；"
        "多条事实只留最重要的一条，其余写进 speech/action 或留到后续回合",
    )
    request_sub_channel: SubChannelRequestOut | None = None
    check_request: CheckRequestOut | None = None

    @model_validator(mode="after")
    def actor_text_has_no_parameter_spill(self) -> Self:
        if _action_parameter_spill(self.speech or "", self.action):
            raise ValueError(
                "speech 含未闭合的 action 参数协议标记；请保留原有叙事内容，"
                "把角色台词写入 speech、动作写入 action，再提交完整输出。"
                "若这些标记本身就是故事内容，请用明确引文或代码引用表示。"
            )
        return self


class InnerMonologueOut(BaseModel):
    text: str = Field(description="第一人称的内心独白：只有你自己听得见的念头，不是说出口的话")


class InstructionOut(BaseModel):
    instruction: str = Field(description="给这个席位的幕前指令：梗概与意图，不写台词")


class PickOut(BaseModel):
    seat_id: SeatId


class NarrationOut(BaseModel):
    text: str


class AchievementOut(BaseModel):
    goal: str
    status: Literal["achieved", "partial", "missed"] = "partial"
    evidence_event_ids: list[EventId] = Field(default_factory=list)


class DeviationOut(BaseModel):
    kind: Literal["within_direction", "outside_direction"] = "within_direction"
    text: str
    evidence_event_ids: list[EventId] = Field(default_factory=list)


class CandidateOut(BaseModel):
    statement: str = Field(
        description="新事实的陈述；条件句、意愿、待验与未决事项必须保留其条件与未决状态，不得写成既成事实"
    )
    structured: TripleOut | None = None
    gate1_reason: str = ""
    source_event_ids: list[EventId] = Field(
        default_factory=list, description="支持该陈述的事件 id；导演指令与内心独白不能作为证据"
    )


class SummaryOut(BaseModel):
    achievement: list[AchievementOut] = Field(default_factory=list)
    deviations: list[DeviationOut] = Field(default_factory=list)
    candidates: list[CandidateOut] = Field(default_factory=list)
    facts_invoked: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def summary_has_no_candidate_field_placeholders(self) -> Self:
        # Only the observed pair of whole-field placeholders is rejected.
        # Quoted text, code, ordinary parentheses, and surrounding prose survive.
        if any(
            candidate.statement.strip() == "（candidates）" and candidate.gate1_reason.strip() == "（gate1_reason）"
            for candidate in self.candidates
        ):
            raise ValueError(
                "candidates 中有陈述和闸一理由同时为字段名占位的项目；"
                "请依据本幕证据填写具体陈述和约束未来的理由，保留其余有效内容。"
                "没有符合条件的候选时返回空列表，不要补造事实；提交完整总结。"
            )
        return self


class SuggestionOut(BaseModel):
    axis_value: str
    text: str


class SuggestionsOut(BaseModel):
    suggestions: list[SuggestionOut] = Field(default_factory=list)


class DirectionOut(BaseModel):
    text: str
    granularity: Literal["intent", "scene"] = "intent"


class TurnDraftOut(BaseModel):
    """演员回合写到一半的输出：只投影台词与动作（实时显示用），其余字段等完整输出验证后再用。"""

    speech: str | None = None
    action: str | None = None


# 停在转义中间的结尾（单个反斜杠，或 \u 后不足四位）：只暂缓那个未完整的字符。
_DANGLING_ESCAPE = re.compile(r"(?<!\\)(?:\\\\)*\\(?:u[0-9a-fA-F]{0,3})?$")
_PARTIAL_ADAPTERS: dict[type[BaseModel], TypeAdapter[Any]] = {}


def parse_partial[M: BaseModel](text: str, model: type[M]) -> M | None:
    """模型还没写完的结构化输出（累计文本）→ 已经写出的那部分；还不成形时返回 None。

    部分提供方先包一层 ```json 围栏；也有的用 \\uXXXX 返回中文，一段累计文本可能停在转义中间。
    只读字符串字段的前缀，不做业务校验：结果只能用于显示。
    """
    if text.lstrip().startswith("```"):
        text = text[text.find("{") :]
    match = _DANGLING_ESCAPE.search(text)
    if match is not None:
        text = text[: text.rfind("\\")]
    adapter = _PARTIAL_ADAPTERS.get(model)
    if adapter is None:
        adapter = _PARTIAL_ADAPTERS[model] = TypeAdapter(model)
    try:
        parsed = adapter.validate_json(text, experimental_allow_partial="trailing-strings")
    except PydanticValidationError:
        return None
    return parsed if isinstance(parsed, model) else None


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
    "TurnDraftOut",
    "TurnOutput",
    "parse_partial",
    "triple_dict",
]
