"""设置键值表与示例安装记录（ORM）：settings / sample_installs。"""

from __future__ import annotations

import logging
from typing import Any, TypeVar

from fireside_kernel.ids import ActId, BranchId, ChannelId, WorldId
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.settings import SampleInstall, SampleInstallEntity, SettingEntity
from fireside_store.entities.world import WorldEntity
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModel)


class SqlSettingsRepository(BaseEntityRepository[SettingEntity]):
    """``settings`` 键值表：值是 JSON 对象（各 key 的形状由调用方的配置模型决定）。"""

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
        """按调用方的模型类读出有类型的值；存量值不合法 → 记 warning 并当作没有。"""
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

    async def all_keys(self) -> list[str]:
        rows = await self._execute(select(SettingEntity.key).order_by(SettingEntity.key))
        return list(rows.scalars())


class SqlSampleInstallRepository(BaseEntityRepository[SampleInstallEntity]):
    """示例安装记录；只认世界仍存在的安装（世界被删 → 视为未安装）。"""

    async def find(self, name: str) -> SampleInstall | None:
        e = SampleInstallEntity
        rows = await self._execute(
            select(e)
            .join(WorldEntity, WorldEntity.id == e.world_id)
            .where(e.name == name)
            .order_by(e.installed_at)
            .limit(1)
        )
        found = rows.scalars().first()
        return found.to_domain() if found is not None else None

    async def add(
        self,
        *,
        name: str,
        version: str,
        world_id: WorldId,
        channel_id: ChannelId | None,
        branch_id: BranchId | None,
        act_id: ActId | None,
    ) -> None:
        values = self._columns(
            SampleInstallEntity,
            name=name,
            version=version,
            world_id=world_id,
            channel_id=channel_id,
            branch_id=branch_id,
            act_id=act_id,
            installed_at=get_clock().now(),
        )
        await self._execute(sqlite_insert(SampleInstallEntity).values(values).prefix_with("OR REPLACE"))
        logger.info("sample %s@%s installed world=%s", name, version, world_id)

    async def count(self, name: str) -> int:
        """这个示例装过几份（含世界已删除的记录；给"另装一份"起名用）。"""
        rows = await self._execute(select(func.count()).where(SampleInstallEntity.name == name))
        return rows.scalar_one()

    async def installed_names(self) -> set[str]:
        e = SampleInstallEntity
        rows = await self._execute(select(e.name).join(WorldEntity, WorldEntity.id == e.world_id))
        return set(rows.scalars())


__all__ = ["SampleInstall", "SqlSampleInstallRepository", "SqlSettingsRepository"]
