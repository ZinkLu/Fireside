"""PromptComposer：从设定组装生成描述（19-media.md §4.4）。纯函数，零模型调用。

秘密不进描述：只取 ``knowledge.scope == common`` 的 fact；作者显式勾选（``include_fact_ids``）的除外，
记进 ``draft.sources.fact_ids``（作者自负）。
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import ActId, EntityId, FactId
from fireside_world.domain.model import Entity, Fact, World

from fireside_media.domain.generation import PURPOSES, PromptDraft, PromptSources
from fireside_media.domain.style import StylePreset
from fireside_media.templates import zh_cn as tpl

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class SceneContext:
    """幕的舞台信息（作者侧）：地点 / 时间 / 环境 / 在场者 / 方向一句话。"""

    act_id: ActId
    place: str | None = None
    time: str | None = None
    setting: str | None = None
    place_entity_id: EntityId | None = None
    present_entity_ids: tuple[EntityId, ...] = ()
    present_names: tuple[str, ...] = ()
    direction_gist: str | None = None


@dataclass(frozen=True, kw_only=True)
class ComposeSource:
    world: World | None = None
    entity: Entity | None = None
    facts: tuple[Fact, ...] = ()  # 候选设定（任意 scope）；composer 自己按 common / include 过滤
    scene: SceneContext | None = None
    text: str | None = None
    include_fact_ids: tuple[FactId, ...] = ()


def _clean(s: str | None) -> str:
    return (s or "").strip().strip("。，,. ")


def appearance_attributes(attributes: Mapping[str, object]) -> list[str]:
    out: list[str] = []
    for key, value in attributes.items():
        label = tpl.APPEARANCE_KEYS.get(key.lower()) or tpl.APPEARANCE_KEYS.get(key)
        if label and value not in (None, "", [], {}):
            v = "、".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
            out.append(f"{label}：{v}")
    return out


def mood_words(*texts: str | None) -> str:
    blob = " ".join(t for t in texts if t)
    moods = [mood for keys, mood in tpl.MOOD_TABLE if any(k in blob for k in keys)]
    return "；".join(dict.fromkeys(moods)) if moods else tpl.DEFAULT_MOOD


def select_facts(
    facts: Sequence[Fact],
    *,
    include_fact_ids: Collection[FactId],
    entity_id: EntityId | None = None,
    predicates: Collection[str] | None = None,
) -> list[Fact]:
    """公共且（若给定）以该实体为主语、谓词在白名单内；或作者显式勾选。"""
    include = set(include_fact_ids)
    out: list[Fact] = []
    for f in facts:
        if f.id in include:
            out.append(f)
            continue
        if f.knowledge.scope != "common":
            continue
        if entity_id is None or predicates is None:
            continue
        s = f.structured
        if s is None or s.subject != entity_id or s.predicate not in predicates:
            continue
        out.append(f)
    return out


def _join(style: StylePreset | None, parts: Sequence[str]) -> str:
    body = tpl.SEP.join(p for p in (_clean(x) for x in parts) if p)
    pieces = [_clean(style.prompt_prefix) if style else "", body, _clean(style.prompt_suffix) if style else ""]
    text = tpl.SEP.join(p for p in pieces if p)
    return text + tpl.END if text else ""


@dataclass(kw_only=True)
class _Pieces:
    """各用途组装的中间结果：描述片段、涉及实体、引用的 fact、所属幕。"""

    parts: list[str]
    entity_ids: list[EntityId]
    used: list[Fact]
    act_id: ActId | None = None


def _portrait(source: ComposeSource) -> _Pieces:
    e = source.entity
    if e is None:
        raise ValidationError("画像需要指定一个人物", {"purpose": "portrait"})
    parts = [e.name, tpl.KIND_WORD.get(e.kind, ""), e.summary, *appearance_attributes(e.attributes)]
    used = select_facts(
        source.facts, include_fact_ids=source.include_fact_ids, entity_id=e.id, predicates=tpl.PORTRAIT_PREDICATES
    )
    return _Pieces(parts=parts, entity_ids=[e.id], used=used)


def _scene_parts(purpose: str, sc: SceneContext) -> tuple[list[str], list[EntityId]]:
    place = sc.place
    entity_ids: list[EntityId]
    if purpose == "scene":
        parts = [
            f"{tpl.SCENE_LABELS['place']}：{place}" if place else "",
            f"{tpl.SCENE_LABELS['time']}：{sc.time}" if sc.time else "",
            f"{tpl.SCENE_LABELS['setting']}：{sc.setting}" if sc.setting else "",
            f"{tpl.SCENE_LABELS['present']}：{'、'.join(sc.present_names)}" if sc.present_names else "",
            f"{tpl.SCENE_LABELS['direction']}：{sc.direction_gist}" if sc.direction_gist else "",
        ]
        entity_ids = list(sc.present_entity_ids)
    else:
        parts = [
            place or "",
            sc.time or "",
            f"情绪：{mood_words(place, sc.time, sc.setting)}",
            tpl.AUDIO_HINT[purpose],
        ]
        entity_ids = []
    if sc.place_entity_id:
        entity_ids.append(sc.place_entity_id)
    return parts, entity_ids


def _place_parts(purpose: str, e: Entity) -> list[str]:
    if purpose == "scene":
        return [e.name, e.summary, *appearance_attributes(e.attributes)]
    return [e.name, f"情绪：{mood_words(e.name, e.summary)}", tpl.AUDIO_HINT[purpose]]


def _scene_or_audio(purpose: str, source: ComposeSource) -> _Pieces:
    used = select_facts(source.facts, include_fact_ids=source.include_fact_ids)
    sc = source.scene
    if sc is not None:
        parts, entity_ids = _scene_parts(purpose, sc)
        return _Pieces(parts=parts, entity_ids=entity_ids, used=used, act_id=sc.act_id)
    e = source.entity
    if e is None:
        raise ValidationError("需要指定一幕或一个地点", {"purpose": purpose})
    return _Pieces(parts=_place_parts(purpose, e), entity_ids=[e.id], used=used)


def _cover(source: ComposeSource) -> _Pieces:
    w = source.world
    parts = [w.name, w.description] if w is not None else []
    return _Pieces(
        parts=parts, entity_ids=[], used=select_facts(source.facts, include_fact_ids=source.include_fact_ids)
    )


def _free_text(purpose: str, source: ComposeSource) -> _Pieces:
    if not (source.text or "").strip():
        raise ValidationError("请直接写下想要的声音", {"purpose": purpose})
    return _Pieces(
        parts=[source.text or ""],
        entity_ids=[],
        used=select_facts(source.facts, include_fact_ids=source.include_fact_ids),
    )


def _pieces_for(purpose: str, source: ComposeSource) -> _Pieces:
    if purpose == "portrait":
        return _portrait(source)
    if purpose in ("scene", "bgm", "ambience"):
        return _scene_or_audio(purpose, source)
    if purpose == "cover":
        return _cover(source)
    return _free_text(purpose, source)  # sfx / voice


class PromptComposer:
    """纯函数组装器；无状态，可共享。"""

    def compose(self, purpose: str, source: ComposeSource, style: StylePreset | None = None) -> PromptDraft:
        if purpose not in PURPOSES:
            raise ValidationError("生成用途不正确", {"purpose": purpose, "allowed": sorted(PURPOSES)})
        pieces = _pieces_for(purpose, source)
        used = pieces.used
        parts = [tpl.HEAD[purpose], *pieces.parts, *(f.statement for f in used)]
        text = _join(style, parts)
        draft = PromptDraft(
            text=text,
            negative=(style.negative if style else None) or None,
            sources=PromptSources(
                entity_ids=tuple(dict.fromkeys(pieces.entity_ids)),
                fact_ids=tuple(f.id for f in used),
                act_id=pieces.act_id,
            ),
            style_preset_id=style.id if style else None,
            polished=False,
            llm_calls=0,
        )
        logger.debug("composed prompt purpose=%s facts=%d len=%d", purpose, len(used), len(text))
        return draft


def compose(purpose: str, source: ComposeSource, style: StylePreset | None = None) -> PromptDraft:
    return PromptComposer().compose(purpose, source, style)


__all__ = [
    "ComposeSource",
    "PromptComposer",
    "SceneContext",
    "appearance_attributes",
    "compose",
    "mood_words",
    "select_facts",
]
