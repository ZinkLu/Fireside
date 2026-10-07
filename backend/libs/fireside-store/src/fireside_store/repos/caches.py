"""派生物缓存（14-store.md；INV-7）：distill_cache / monologue_cache / derived_cache。

两种用法：
- 仓储（``repos.distill_cache`` / ``repos.monologue_cache`` / ``repos.derived_cache``）：随当前会话 / 事务读写；
- ``SqlCacheStore(transaction, table=...)``：实现 ``fireside_memory.CacheStore``（以及 insight 的观测缓存），
  读不开事务（只读路径），写自己开**短事务**（注入的 ``TransactionScope``），因此 hydrate 不占调用方事务。

值统一是字符串。derived_cache 的 ``payload_json`` 列要求合法 JSON，故值以 JSON 字符串字面量存放
（实体列 ``JsonOf(str)``），读出即原字符串，两种用法看到的语义一致。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Literal

from fireside_kernel.ids import ActId
from fireside_kernel.repositories import TransactionScope
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import InstrumentedAttribute

from fireside_store.entities.caches import DerivedCacheEntity, DistillCacheEntity, MonologueCacheEntity
from fireside_store.orm.base import Base
from fireside_store.orm.repository import BaseEntityRepository
from fireside_store.orm.session import get_clock

logger = logging.getLogger(__name__)

CacheTable = Literal["distill_cache", "monologue_cache", "derived_cache"]
TABLES: tuple[CacheTable, ...] = ("distill_cache", "monologue_cache", "derived_cache")


def derived_kind(key: str) -> str:
    """derived_cache 的 ``kind`` 列：``insight:<kind>:…`` → ``<kind>``；否则取键的第一段。"""
    parts = key.split(":")
    if len(parts) >= 2 and parts[0] == "insight":
        return parts[1]
    return parts[0].split("|")[0] or "other"


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


class SqlDistillCacheRepository(BaseEntityRepository[DistillCacheEntity]):
    async def get(self, key: str) -> str | None:
        e = DistillCacheEntity
        return (await self._execute(select(e.text).where(e.cache_key == key))).scalar_one_or_none()

    async def put(self, key: str, value: str, act_id: ActId | None = None) -> None:
        stmt = sqlite_insert(DistillCacheEntity).values(
            self._columns(DistillCacheEntity, cache_key=key, act_id=act_id, text=value, created_at=get_clock().now())
        )
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["cache_key"],
                set_={
                    "act_id": stmt.excluded.act_id,
                    "text": stmt.excluded.text,
                    "created_at": stmt.excluded.created_at,
                },
            )
        )

    async def delete_for_act(self, act_id: ActId) -> int:
        return _rowcount(await self._execute(delete(DistillCacheEntity).where(DistillCacheEntity.act_id == act_id)))

    async def count(self) -> int:
        return (await self._execute(select(func.count()).select_from(DistillCacheEntity))).scalar_one()


class SqlMonologueCacheRepository(BaseEntityRepository[MonologueCacheEntity]):
    async def get(self, key: str) -> str | None:
        e = MonologueCacheEntity
        return (await self._execute(select(e.text).where(e.cache_key == key))).scalar_one_or_none()

    async def put(self, key: str, value: str, act_id: ActId | None = None) -> None:
        stmt = sqlite_insert(MonologueCacheEntity).values(
            self._columns(MonologueCacheEntity, cache_key=key, act_id=act_id, text=value, created_at=get_clock().now())
        )
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["cache_key"],
                set_={
                    "act_id": stmt.excluded.act_id,
                    "text": stmt.excluded.text,
                    "created_at": stmt.excluded.created_at,
                },
            )
        )

    async def delete_for_act(self, act_id: ActId) -> int:
        e = MonologueCacheEntity
        return _rowcount(await self._execute(delete(e).where(e.act_id == act_id)))

    async def count(self) -> int:
        return (await self._execute(select(func.count()).select_from(MonologueCacheEntity))).scalar_one()


class SqlDerivedCacheRepository(BaseEntityRepository[DerivedCacheEntity]):
    async def get(self, key: str) -> str | None:
        e = DerivedCacheEntity
        try:
            return (await self._execute(select(e.payload).where(e.cache_key == key))).scalar_one_or_none()
        except ValueError:  # 载荷不是 JSON 字符串字面量（外部写入）：当作未命中
            logger.warning("derived cache payload is not a JSON string key=%s; treating as miss", key)
            return None

    async def put(self, key: str, value: str, act_id: ActId | None = None, *, kind: str | None = None) -> None:
        stmt = sqlite_insert(DerivedCacheEntity).values(
            self._columns(
                DerivedCacheEntity,
                cache_key=key,
                kind=kind or derived_kind(key),
                tip_act_id=act_id,
                payload=value,
                created_at=get_clock().now(),
            )
        )
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["cache_key"],
                set_={
                    "kind": stmt.excluded.kind,
                    "tip_act_id": stmt.excluded.tip_act_id,
                    "payload_json": stmt.excluded.payload_json,
                    "created_at": stmt.excluded.created_at,
                },
            )
        )

    async def delete_kind(self, kind: str) -> int:
        return _rowcount(await self._execute(delete(DerivedCacheEntity).where(DerivedCacheEntity.kind == kind)))

    async def count(self, kind: str | None = None) -> int:
        stmt = select(func.count()).select_from(DerivedCacheEntity)
        if kind:
            stmt = stmt.where(DerivedCacheEntity.kind == kind)
        return (await self._execute(stmt)).scalar_one()


_CacheRepo = SqlDistillCacheRepository | SqlMonologueCacheRepository | SqlDerivedCacheRepository


def _bulk_target(name: CacheTable) -> tuple[type[Base], InstrumentedAttribute[str], InstrumentedAttribute[str]]:
    if name == "derived_cache":
        return DerivedCacheEntity, DerivedCacheEntity.cache_key, DerivedCacheEntity.payload
    if name == "monologue_cache":
        return MonologueCacheEntity, MonologueCacheEntity.cache_key, MonologueCacheEntity.text
    return DistillCacheEntity, DistillCacheEntity.cache_key, DistillCacheEntity.text


class SqlCacheStore:
    """``CacheStore`` 的实现：读走当前会话（不开事务），写在注入的 ``TransactionScope`` 里开短事务。

    ``table="auto"``（缺省）：``monologue|…`` 键进 monologue_cache，``insight:…`` 键进 derived_cache，
    其余进 distill_cache。读失败返回 ``None``；写失败只记日志（缓存是可重算的派生物）。
    仓储无状态，这里各持一个实例即可（不缓存任何值，INV-2）。
    """

    def __init__(self, transaction: TransactionScope, *, table: CacheTable | Literal["auto"] = "auto") -> None:
        if table != "auto" and table not in TABLES:
            raise ValueError(f"unknown cache table {table!r}")
        self._transaction = transaction
        self._table: CacheTable | Literal["auto"] = table
        self._distill = SqlDistillCacheRepository()
        self._monologue = SqlMonologueCacheRepository()
        self._derived = SqlDerivedCacheRepository()

    def _table_for(self, key: str) -> CacheTable:
        if self._table != "auto":
            return self._table
        if key.startswith("monologue|"):
            return "monologue_cache"
        if key.startswith("insight:"):
            return "derived_cache"
        return "distill_cache"

    def _repo(self, table: CacheTable) -> _CacheRepo:
        if table == "monologue_cache":
            return self._monologue
        if table == "derived_cache":
            return self._derived
        return self._distill

    async def get(self, key: str) -> str | None:
        table = self._table_for(key)
        try:
            value = await self._repo(table).get(key)
        except Exception:  # noqa: BLE001 - 缓存不可用时退化为重算
            logger.warning("cache read failed table=%s key=%s", table, key, exc_info=True)
            return None
        logger.debug("cache %s table=%s key=%s", "hit" if value is not None else "miss", table, key)
        return value

    async def put(self, key: str, value: str, act_id: ActId | None = None) -> None:
        table = self._table_for(key)
        try:
            async with self._transaction():
                await self._repo(table).put(key, value, act_id)
        except Exception:  # noqa: BLE001 - 缓存写入是尽力而为
            logger.warning("cache write failed table=%s key=%s", table, key, exc_info=True)
            return
        logger.debug("cache stored table=%s key=%s act=%s", table, key, act_id)

    async def get_many(self, keys: Sequence[str]) -> Mapping[str, str]:
        out: dict[str, str] = {}
        for name in TABLES:
            selected = [key for key in dict.fromkeys(keys) if self._table_for(key) == name]
            _entity, key_column, value_column = _bulk_target(name)
            for start in range(0, len(selected), 500):
                rows = await self._repo(name)._execute(
                    select(key_column, value_column).where(key_column.in_(selected[start : start + 500]))
                )
                out.update(dict(rows.all()))
        return out

    async def put_many(self, values: Mapping[str, str], act_id: ActId | None = None) -> None:
        # 嵌入向量使用 distill_cache；批量短事务避免每个向量单独提交。
        async with self._transaction():
            for name in TABLES:
                selected = [(key, value) for key, value in values.items() if self._table_for(key) == name]
                entity, _key_column, _value_column = _bulk_target(name)
                value_name = "payload" if name == "derived_cache" else "text"
                act_name = "tip_act_id" if name == "derived_cache" else "act_id"
                for start in range(0, len(selected), 500):
                    batch = []
                    for key, value in selected[start : start + 500]:
                        attrs: dict[str, object] = {
                            "cache_key": key,
                            value_name: value,
                            act_name: act_id,
                            "created_at": get_clock().now(),
                        }
                        if name == "derived_cache":
                            attrs["kind"] = derived_kind(key)
                        batch.append(self._repo(name)._columns(entity, **attrs))
                    statement = sqlite_insert(entity).values(batch)
                    update_columns = [column.name for column in entity.__table__.columns if column.name != "cache_key"]
                    await self._repo(name)._execute(
                        statement.on_conflict_do_update(
                            index_elements=["cache_key"],
                            set_={column: getattr(statement.excluded, column) for column in update_columns},
                        )
                    )


__all__ = [
    "TABLES",
    "CacheTable",
    "SqlCacheStore",
    "SqlDerivedCacheRepository",
    "SqlDistillCacheRepository",
    "SqlMonologueCacheRepository",
    "derived_kind",
]
