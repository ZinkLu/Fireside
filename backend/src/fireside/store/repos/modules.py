"""Module workspaces and immutable versions."""

from collections.abc import Sequence

from fireside_docs.document import markdown_excerpt
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import load_only

from fireside.models.ids import ModuleId, ModuleVersionId, WorldId
from fireside.models.module import FrontPageCard, Module, ModuleVersion, ModuleVersionSummary
from fireside.store.entities.modules import ModuleEntity, ModuleVersionEntity
from fireside.store.entities.world import EntityEntity
from fireside.store.orm.repository import BaseEntityRepository


class ModuleRepository(BaseEntityRepository[ModuleEntity]):
    _with_cover = (
        select(ModuleEntity, EntityEntity.avatar_ref)
        .join(EntityEntity, EntityEntity.id == ModuleEntity.front_page_id)
        .execution_options(populate_existing=True)
    )

    async def get(self, module_id: ModuleId) -> Module | None:
        row = (await self._execute(self._with_cover.where(ModuleEntity.id == module_id))).one_or_none()
        return row[0].to_domain(row[1]) if row else None

    async def by_world(self, world_id: WorldId) -> Module | None:
        row = (await self._execute(self._with_cover.where(ModuleEntity.world_id == world_id))).one_or_none()
        return row[0].to_domain(row[1]) if row else None

    async def list(self) -> Sequence[Module]:
        rows = await self._execute(self._with_cover.order_by(ModuleEntity.updated_at.desc(), ModuleEntity.id.desc()))
        return tuple(module.to_domain(cover) for module, cover in rows)

    async def add(self, module: Module) -> None:
        await self._add_entity(ModuleEntity.from_domain(module))

    async def save(self, module: Module) -> None:
        await self._execute(
            update(ModuleEntity)
            .where(ModuleEntity.id == module.id)
            .values(
                title=module.title,
                seed=module.seed,
                rules=module.rules,
                sources=module.sources,
                source_world_id=module.source_world_id,
                front_page_id=module.front_page_id,
                revision=module.revision,
                updated_at=module.updated_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def delete(self, module_id: ModuleId) -> None:
        await self._delete_by_id(module_id)


class ModuleVersionRepository(BaseEntityRepository[ModuleVersionEntity]):
    async def card(self, version_id: ModuleVersionId, *, legacy_catalog: str = "") -> tuple[str, FrontPageCard]:
        """Read only the frozen public card, including the previous format's public description."""
        content = ModuleVersionEntity.content
        title, card, seed, cover = (
            await self._execute(
                select(
                    func.json_extract(content, "$.title"),
                    func.json_extract(content, "$.front_page_card"),
                    case(
                        (func.json_extract(content, "$.front_page_id").is_(None), func.json_extract(content, "$.seed"))
                    ),
                    ModuleVersionEntity.cover_ref,
                ).where(ModuleVersionEntity.id == version_id)
            )
        ).one()
        return title, FrontPageCard.model_validate_json(card) if card else FrontPageCard(
            description=legacy_catalog or markdown_excerpt(seed or ""), cover_ref=cover, stage_frame=None
        )

    async def add(self, version: ModuleVersion) -> None:
        await self._add_entity(ModuleVersionEntity.from_domain(version))

    async def get(self, version_id: ModuleVersionId) -> ModuleVersion | None:
        entity = await self._get_entity(version_id)
        return entity.to_domain() if entity else None

    async def for_module(self, module_id: ModuleId) -> Sequence[ModuleVersion]:
        rows = await self._execute(
            select(ModuleVersionEntity)
            .where(ModuleVersionEntity.module_id == module_id)
            .order_by(ModuleVersionEntity.number.desc())
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def latest(self, module_id: ModuleId) -> ModuleVersion | None:
        row = (
            (
                await self._execute(
                    select(ModuleVersionEntity)
                    .where(ModuleVersionEntity.module_id == module_id)
                    .order_by(ModuleVersionEntity.number.desc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        return row.to_domain() if row else None

    #: Cards and version lists load only these columns and skip the full content JSON.
    _SUMMARY_COLUMNS = (
        ModuleVersionEntity.id,
        ModuleVersionEntity.module_id,
        ModuleVersionEntity.number,
        ModuleVersionEntity.label,
        ModuleVersionEntity.fingerprint,
        ModuleVersionEntity.created_at,
    )

    async def for_module_summaries(self, module_id: ModuleId) -> Sequence[ModuleVersionSummary]:
        rows = await self._execute(
            select(ModuleVersionEntity)
            .options(load_only(*self._SUMMARY_COLUMNS))
            .where(ModuleVersionEntity.module_id == module_id)
            .order_by(ModuleVersionEntity.number.desc())
        )
        return tuple(row.to_summary() for row in rows.scalars())

    async def latest_summary(self, module_id: ModuleId) -> ModuleVersionSummary | None:
        row = (
            (
                await self._execute(
                    select(ModuleVersionEntity)
                    .options(load_only(*self._SUMMARY_COLUMNS))
                    .where(ModuleVersionEntity.module_id == module_id)
                    .order_by(ModuleVersionEntity.number.desc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        return row.to_summary() if row else None


__all__ = ["ModuleRepository", "ModuleVersionRepository"]
