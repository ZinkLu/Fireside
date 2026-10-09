"""用途与缺省模型槽位（02-llm.md §2 / §4.3，D-057）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Final


class Purpose(StrEnum):
    authoring_chat = "authoring_chat"
    authoring_generate = "authoring_generate"
    actor_turn = "actor_turn"
    director_instruct = "director_instruct"
    narrator = "narrator"
    summary = "summary"
    distill = "distill"
    monologue = "monologue"
    inner_monologue = "inner_monologue"  # 角色实例回合中的内心独白（20-agents.md §4.2），不是 memory 的段独白
    classify_action = "classify_action"
    classify_ooc = "classify_ooc"
    conflict_semantic = "conflict_semantic"
    direction_suggest = "direction_suggest"
    driver_autopilot = "driver_autopilot"
    render_prose = "render_prose"
    embed = "embed"
    rulebook_extract = "rulebook_extract"
    script_import = "script_import"
    script_split = "script_split"
    script_extract = "script_extract"
    fold_rewrite = "fold_rewrite"
    media_prompt = "media_prompt"
    continuity_extract = "continuity_extract"  # bench 物理连续性守卫：提取最后有据状态
    continuity_judge = "continuity_judge"  # bench 物理连续性守卫：判定候选是否与历史矛盾
    image_generate = "image_generate"  # 仅 mediagen 写账本使用；Gateway.call 不接受
    audio_generate = "audio_generate"  # 同上


class Tier(StrEnum):
    """模型目录里对模型的分档（只用于"缺省槽位没配时自动挑一个"，不再参与路由）。"""

    strong = "strong"
    standard = "standard"
    cheap = "cheap"
    local = "local"


MEDIA_PURPOSES: Final[frozenset[Purpose]] = frozenset({Purpose.image_generate, Purpose.audio_generate})


class ModelSlot(StrEnum):
    """没有 Agent 指定模型时，一次调用落到哪个缺省模型（设置页的三个槽位）。"""

    default = "default"
    cheap = "cheap"
    embed = "embed"


#: 轻活走便宜模型；其余走缺省模型。Agent 档案里选了模型的调用不看这张表（D-057）。
CHEAP_PURPOSES: Final[frozenset[Purpose]] = frozenset(
    {
        Purpose.distill,
        Purpose.monologue,
        Purpose.inner_monologue,
        Purpose.classify_action,
        Purpose.classify_ooc,
        Purpose.script_split,
        Purpose.media_prompt,
        Purpose.continuity_extract,
        Purpose.continuity_judge,
    }
)


def slot_for(purpose: Purpose) -> ModelSlot:
    if purpose == Purpose.embed:
        return ModelSlot.embed
    return ModelSlot.cheap if purpose in CHEAP_PURPOSES else ModelSlot.default


def as_purpose(value: Purpose | str) -> Purpose:
    """字符串 → Purpose；未知用途抛 E_VALIDATION。"""
    if isinstance(value, Purpose):
        return value
    try:
        return Purpose(value)
    except ValueError as exc:
        from fireside_kernel.errors import ValidationError

        raise ValidationError(f"未知的模型用途：{value}", {"reason": "unknown_purpose", "purpose": value}) from exc
