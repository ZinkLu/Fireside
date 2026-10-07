"""实体与角色档案（03-world.md §4.5）：名字在活跃实体间唯一；归档不删行。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import EntityId, WorldId, new_entity_id
from fireside_kernel.text import find_mentions, normalize_name

from fireside_world.domain.model import CharacterProfile, Entity, EntityKind, ProfilePatch
from fireside_world.domain.ports import EntityRepository, WorldRepository

logger = logging.getLogger(__name__)


def _build_profile(entity_id: EntityId, patch: ProfilePatch, base: CharacterProfile | None = None) -> CharacterProfile:
    cur = base or CharacterProfile(entity_id=entity_id)
    changes = {k: v for k, v in vars(patch).items() if v is not None}
    return replace(cur, **changes)


class NameTable:
    """``MentionIndex``：全部实体（含归档）的 name ∪ aliases → entity_id；零 LLM 最长匹配。"""

    def __init__(self, entities: list[Entity], *, min_len: int = 2) -> None:
        self.lexicon: dict[str, EntityId] = {}
        self.min_len = min_len
        for e in entities:
            for s in (e.name, *e.aliases):
                if s and len(s) >= min_len:
                    self.lexicon.setdefault(s, e.id)

    def find(self, text: str) -> set[EntityId]:
        return {m.entity_id for m in find_mentions(text, self.lexicon, min_len=self.min_len)}


class EntityService(BaseService):
    """实体与角色档案的用例。"""

    worlds: WorldRepository
    entities: EntityRepository
    clock: Clock

    async def get_entity(self, entity_id: EntityId) -> Entity:
        e = await self.entities.get(entity_id)
        if e is None:
            raise NotFound("entity", entity_id)
        return e

    async def list_entities(
        self,
        world_id: WorldId,
        *,
        kind: EntityKind | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> list[Entity]:
        items = list(await self.entities.list(world_id, kind=kind, include_archived=include_archived))
        if q:
            nq = normalize_name(q)
            items = [
                e for e in items if nq in normalize_name(e.name) or any(nq in normalize_name(a) for a in e.aliases)
            ]
        return items

    async def _check_names(self, world_id: WorldId, names: list[str], exclude: str | None) -> None:
        wanted = {normalize_name(n): n for n in names if n.strip()}
        if len(wanted) != len([n for n in names if n.strip()]):
            raise ValidationError("名字与别名不能重复", {"names": names})
        for other in await self.entities.list(world_id):
            if other.id == exclude or other.status != "active":
                continue
            for surface in (other.name, *other.aliases):
                if normalize_name(surface) in wanted:
                    raise ValidationError(
                        f"名字「{surface}」已被另一个实体使用", {"conflict_entity_id": other.id, "name": surface}
                    )

    async def create_entity(
        self,
        world_id: WorldId,
        *,
        kind: EntityKind,
        name: str,
        aliases: list[str] | tuple[str, ...] = (),
        summary: str = "",
        attributes: dict[str, Any] | None = None,
        profile: ProfilePatch | None = None,
    ) -> Entity:
        if await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id)
        if not name.strip():
            raise ValidationError("实体需要一个名字")
        aliases = tuple(a.strip() for a in aliases if a and a.strip())
        await self._check_names(world_id, [name.strip(), *aliases], exclude=None)
        eid = new_entity_id()
        prof = None
        if kind == "character":
            prof = _build_profile(eid, profile or ProfilePatch())
        elif profile is not None and not profile.is_empty():
            raise ValidationError("只有人物可以有档案", {"kind": kind})
        now = self.clock.now()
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
        await self.entities.add(e)
        logger.info("entity created id=%s world=%s kind=%s name=%r", e.id, world_id, kind, e.name)
        return e

    async def update_entity(
        self,
        entity_id: EntityId,
        *,
        name: str | None = None,
        aliases: list[str] | None = None,
        summary: str | None = None,
        attributes: dict[str, Any] | None = None,
        profile: ProfilePatch | None = None,
        avatar_ref: str | None = None,
        clear_avatar: bool = False,
    ) -> Entity:
        e = await self.get_entity(entity_id)
        new_name = name.strip() if name is not None else e.name
        new_aliases = tuple(a.strip() for a in aliases if a.strip()) if aliases is not None else e.aliases
        if name is not None or aliases is not None:
            await self._check_names(e.world_id, [new_name, *new_aliases], exclude=e.id)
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
            updated_at=self.clock.now(),
        )
        await self.entities.save(e)
        logger.info("entity updated id=%s", entity_id)
        return e

    async def archive_entity(self, entity_id: EntityId) -> Entity:
        e = await self.get_entity(entity_id)
        if e.status == "archived":
            return e
        e = replace(e, status="archived", updated_at=self.clock.now())
        await self.entities.save(e)
        logger.info("entity archived id=%s", entity_id)
        return e

    async def is_active_character(self, world_id: WorldId, entity_id: EntityId) -> bool:
        e = await self.entities.get(entity_id)
        return bool(e and e.world_id == world_id and e.kind == "character" and e.status == "active")

    async def mention_index(self, world_id: WorldId, *, min_len: int = 2) -> NameTable:
        return NameTable(list(await self.entities.list(world_id, include_archived=True)), min_len=min_len)
