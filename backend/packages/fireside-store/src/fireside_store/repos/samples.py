"""Sample installation records."""

from __future__ import annotations

from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_models.ids import ModuleId, ModuleVersionId
from fireside_models.samples import SampleInstall
from fireside_store.entities.samples import SampleInstallEntity
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock


class SampleInstallRepository(BaseEntityRepository[SampleInstallEntity]):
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


__all__ = ["SampleInstallRepository"]
