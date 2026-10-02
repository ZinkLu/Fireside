"""用途与档位（02-llm.md §2 / §4.3）。"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Final


class Purpose(StrEnum):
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
    image_generate = "image_generate"  # 仅 mediagen 写账本使用；Gateway.call 不接受
    audio_generate = "audio_generate"  # 同上


class Tier(StrEnum):
    strong = "strong"
    standard = "standard"
    cheap = "cheap"
    local = "local"


MEDIA_PURPOSES: Final[frozenset[Purpose]] = frozenset({Purpose.image_generate, Purpose.audio_generate})

DEFAULT_PURPOSE_TIER: Final[Mapping[Purpose, Tier]] = {
    Purpose.actor_turn: Tier.standard,
    Purpose.director_instruct: Tier.standard,
    Purpose.narrator: Tier.standard,
    Purpose.summary: Tier.strong,
    Purpose.distill: Tier.cheap,
    Purpose.monologue: Tier.cheap,
    Purpose.inner_monologue: Tier.cheap,
    Purpose.classify_action: Tier.cheap,
    Purpose.classify_ooc: Tier.cheap,
    Purpose.conflict_semantic: Tier.standard,
    Purpose.direction_suggest: Tier.strong,
    Purpose.driver_autopilot: Tier.standard,
    Purpose.render_prose: Tier.standard,
    Purpose.fold_rewrite: Tier.standard,
    Purpose.embed: Tier.cheap,
    Purpose.rulebook_extract: Tier.standard,
    Purpose.script_import: Tier.standard,
    Purpose.script_split: Tier.cheap,
    Purpose.script_extract: Tier.standard,
    Purpose.media_prompt: Tier.cheap,
}

DEFAULT_KEY_ACT_UPGRADE: Final[frozenset[Purpose]] = frozenset(
    {Purpose.actor_turn, Purpose.director_instruct, Purpose.narrator, Purpose.summary}
)


def as_purpose(value: Purpose | str) -> Purpose:
    """字符串 → Purpose；未知用途抛 E_VALIDATION。"""
    if isinstance(value, Purpose):
        return value
    try:
        return Purpose(value)
    except ValueError as exc:
        from fireside_kernel.errors import ValidationError

        raise ValidationError(f"未知的模型用途：{value}", {"reason": "unknown_purpose", "purpose": value}) from exc
