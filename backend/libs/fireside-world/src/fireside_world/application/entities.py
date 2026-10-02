"""实体与角色档案（03-world.md §4.5）：名字在活跃实体间唯一；归档不删行。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import new_entity_id
from fireside_kernel.text import find_mentions, normalize_name

from fireside_world.domain.model import CharacterProfile, Entity, EntityKind
from fireside_world.domain.ports import WorldUow

logger = logging.getLogger(__name__)

_PROFILE_FIELDS = ("persona", "voice", "motivation", "initial_beliefs", "play_notes", "sheet")


def get_entity(uow: WorldUow, entity_id: str) -> Entity:
    e = uow.entities.get(entity_id)
    if e is None:
        raise NotFound("entity", entity_id)
    return e


def list_entities(
    uow: WorldUow,
    world_id: str,
    *,
    kind: EntityKind | None = None,
    q: str | None = None,
    include_archived: bool = False,
) -> list[Entity]:
    items = list(uow.entities.list(world_id, kind=kind, include_archived=include_archived))
    if q:
        nq = normalize_name(q)
        items = [e for e in items if nq in normalize_name(e.name) or any(nq in normalize_name(a) for a in e.aliases)]
    return items


def _check_names(uow: WorldUow, world_id: str, names: list[str], exclude: str | None) -> None:
    wanted = {normalize_name(n): n for n in names if n.strip()}
    if len(wanted) != len([n for n in names if n.strip()]):
        raise ValidationError("名字与别名不能重复", {"names": names})
    for other in uow.entities.list(world_id):
        if other.id == exclude or other.status != "active":
            continue
        for surface in (other.name, *other.aliases):
            if normalize_name(surface) in wanted:
                raise ValidationError(
                    f"名字「{surface}」已被另一个实体使用", {"conflict_entity_id": other.id, "name": surface}
                )


def create_entity(
    uow: WorldUow,
    world_id: str,
    *,
    kind: EntityKind,
    name: str,
    aliases: list[str] | tuple[str, ...] = (),
    summary: str = "",
    attributes: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
) -> Entity:
    if uow.worlds.get(world_id) is None:
        raise NotFound("world", world_id)
    if not name.strip():
        raise ValidationError("实体需要一个名字")
    aliases = tuple(a.strip() for a in aliases if a and a.strip())
    _check_names(uow, world_id, [name.strip(), *aliases], exclude=None)
    eid = new_entity_id()
    prof = None
    if kind == "character":
        prof = _build_profile(eid, profile or {})
    elif profile:
        raise ValidationError("只有人物可以有档案", {"kind": kind})
    now = uow.clock.now()
    e = Entity(
        id=eid,
        world_id=world_id,
        kind=kind,
        name=name.strip(),
        aliases=aliases,
        summary=summary,
        attributes=dict(attributes or {}),
        profile=prof,
        created_at=now,
        updated_at=now,
    )
    uow.entities.add(e)
    logger.info("entity created id=%s world=%s kind=%s name=%r", e.id, world_id, kind, e.name)
    return e


def _build_profile(entity_id: str, data: dict[str, Any], base: CharacterProfile | None = None) -> CharacterProfile:
    unknown = set(data) - set(_PROFILE_FIELDS)
    if unknown:
        raise ValidationError("档案字段不认识", {"fields": sorted(unknown)})
    cur = base or CharacterProfile(entity_id=entity_id)
    patch = dict(data)
    if "initial_beliefs" in patch:
        patch["initial_beliefs"] = tuple(patch["initial_beliefs"] or ())
    return replace(cur, **patch)


def update_entity(
    uow: WorldUow,
    entity_id: str,
    *,
    name: str | None = None,
    aliases: list[str] | None = None,
    summary: str | None = None,
    attributes: dict[str, Any] | None = None,
    profile: dict[str, Any] | None = None,
    avatar_ref: str | None = None,
    clear_avatar: bool = False,
) -> Entity:
    e = get_entity(uow, entity_id)
    new_name = name.strip() if name is not None else e.name
    new_aliases = tuple(a.strip() for a in aliases if a.strip()) if aliases is not None else e.aliases
    if name is not None or aliases is not None:
        _check_names(uow, e.world_id, [new_name, *new_aliases], exclude=e.id)
    prof = e.profile
    if profile is not None:
        if e.kind != "character":
            raise ValidationError("只有人物可以有档案")
        prof = _build_profile(e.id, profile, base=e.profile)
    e = replace(
        e,
        name=new_name,
        aliases=new_aliases,
        summary=summary if summary is not None else e.summary,
        attributes=dict(attributes) if attributes is not None else e.attributes,
        profile=prof,
        avatar_ref=None if clear_avatar else (avatar_ref if avatar_ref is not None else e.avatar_ref),
        updated_at=uow.clock.now(),
    )
    uow.entities.save(e)
    logger.info("entity updated id=%s", entity_id)
    return e


def archive_entity(uow: WorldUow, entity_id: str) -> Entity:
    e = get_entity(uow, entity_id)
    if e.status == "archived":
        return e
    e = replace(e, status="archived", updated_at=uow.clock.now())
    uow.entities.save(e)
    logger.info("entity archived id=%s", entity_id)
    return e


def is_active_character(uow: WorldUow, world_id: str, entity_id: str) -> bool:
    e = uow.entities.get(entity_id)
    return bool(e and e.world_id == world_id and e.kind == "character" and e.status == "active")


class NameTable:
    """``MentionIndex``：全部实体（含归档）的 name ∪ aliases → entity_id；零 LLM 最长匹配。"""

    def __init__(self, entities: list[Entity], *, min_len: int = 2) -> None:
        self.lexicon: dict[str, str] = {}
        self.min_len = min_len
        for e in entities:
            for s in (e.name, *e.aliases):
                if s and len(s) >= min_len:
                    self.lexicon.setdefault(s, e.id)

    def find(self, text: str) -> set[str]:
        return {m.entity_id for m in find_mentions(text, self.lexicon, min_len=self.min_len)}


def mention_index(uow: WorldUow, world_id: str, *, min_len: int = 2) -> NameTable:
    return NameTable(list(uow.entities.list(world_id, include_archived=True)), min_len=min_len)
