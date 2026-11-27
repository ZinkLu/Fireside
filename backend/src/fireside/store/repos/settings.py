"""Workspace settings and sample installation records."""

from __future__ import annotations

import logging
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside.store.entities.settings import SampleInstallEntity, SettingEntity
from fireside.store.orm.repository import BaseEntityRepository
from fireside.store.orm.session import get_clock
from fireside_models.ids import ModuleId, ModuleVersionId
from fireside_models.samples import SampleInstall

logger = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModel)


class SqlSettingsRepository(BaseEntityRepository[SettingEntity]):
    """Read and write typed settings."""

    async def get(self, key: str, default: dict[str, Any] | None = None) -> dict[str, Any] | None:
        rows = await self._execute(select(SettingEntity.value).where(SettingEntity.key == key))
        found = rows.scalar_one_or_none()
        logger.debug("setting %s read (%s)", key, "hit" if found is not None else "miss")
        return found if found is not None else default

    async def put(self, key: str, value: dict[str, Any]) -> None:
        values = self._columns(SettingEntity, key=key, value=value, updated_at=get_clock().now())
        stmt = sqlite_insert(SettingEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["key"],
                set_={"value_json": stmt.excluded.value_json, "updated_at": stmt.excluded.updated_at},
            )
        )
        logger.info("setting %s updated", key)

    async def get_model(self, key: str, model: type[M]) -> M | None:
        """Decode the current value using its declared model."""
        raw = await self.get(key)
        if raw is None:
            return None
        try:
            return model.model_validate(raw)
        except ValueError:
            logger.warning("setting %s does not match %s; ignored", key, model.__name__, exc_info=True)
            return None

    async def put_model(self, key: str, value: BaseModel) -> None:
        await self.put(key, value.model_dump(mode="json"))

    async def delete(self, key: str) -> bool:
        res = await self._execute(delete(SettingEntity).where(SettingEntity.key == key))
        removed = bool(getattr(res, "rowcount", 0))
        logger.info("setting %s deleted (%s)", key, "removed" if removed else "absent")
        return removed


class SqlSampleInstallRepository(BaseEntityRepository[SampleInstallEntity]):
    """Track installed samples by name."""

    async def find(self, name: str) -> SampleInstall | None:
        entity = await self._get_entity(name)
        return entity.to_domain() if entity else None

    async def add(self, *, name: str, version: str, module_id: ModuleId, module_version_id: ModuleVersionId) -> None:
        values = self._columns(
            SampleInstallEntity,
            name=name,
            version=version,
            module_id=module_id,
            module_version_id=module_version_id,
            installed_at=get_clock().now(),
        )
        stmt = sqlite_insert(SampleInstallEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["name"], set_={key: value for key, value in values.items() if key != "name"}
            )
        )


__all__ = ["SqlSampleInstallRepository", "SqlSettingsRepository"]
