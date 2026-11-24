"""Module workspaces and immutable versions."""

from collections.abc import Sequence

from fireside_kernel.ids import ModuleId, ModuleVersionId, WorldId
from fireside_world.domain.modules import Module, ModuleVersion, ModuleVersionSummary
from sqlalchemy import select, update
from sqlalchemy.orm import load_only

from fireside_store.entities.modules import ModuleEntity, ModuleVersionEntity
from fireside_store.orm.repository import BaseEntityRepository


class SqlModuleRepository(BaseEntityRepository[ModuleEntity]):
    async def get(self, module_id: ModuleId) -> Module | None:
        row = (
            await self._execute(
                select(ModuleEntity).where(ModuleEntity.id == module_id).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def by_world(self, world_id: WorldId) -> Module | None:
        row = (
            await self._execute(
                select(ModuleEntity).where(ModuleEntity.world_id == world_id).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def list(self) -> Sequence[Module]:
        rows = await self._execute(
            select(ModuleEntity)
            .order_by(ModuleEntity.updated_at.desc(), ModuleEntity.id.desc())
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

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
                cast=module.cast,
                sources=module.sources,
                source_world_id=module.source_world_id,
                revision=module.revision,
                updated_at=module.updated_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def delete(self, module_id: ModuleId) -> None:
        await self._delete_by_id(module_id)


class SqlModuleVersionRepository(BaseEntityRepository[ModuleVersionEntity]):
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


__all__ = ["SqlModuleRepository", "SqlModuleVersionRepository"]
