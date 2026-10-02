"""派生物缓存（14-store.md；INV-7）：distill_cache / monologue_cache / derived_cache。

两种用法：
- UoW 仓储（``uow.distill_cache`` / ``uow.monologue_cache`` / ``uow.derived_cache``）：随所在事务读写；
- ``SqliteCacheStore(uow_factory, table=...)``：实现 ``fireside_memory.CacheStore``，每次读写自己开**短事务**，
  因此 hydrate 可在只读 UoW 中调用（缓存写入不占用调用方事务）。

值统一是字符串。derived_cache 的 ``payload_json`` 列要求合法 JSON，故值以 JSON 字符串字面量存放、读出时解码，
两种用法看到的语义一致。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fireside_store.repos.base import SqliteRepo

logger = logging.getLogger(__name__)

_TEXT_TABLES = ("distill_cache", "monologue_cache")
TABLES = (*_TEXT_TABLES, "derived_cache")


def _derived_kind(key: str) -> str:
    parts = key.split(":")
    if len(parts) >= 2 and parts[0] == "insight":
        return parts[1]
    return parts[0].split("|")[0] or "other"


class _TextCacheRepo(SqliteRepo):
    table = "distill_cache"

    def get(self, key: str) -> str | None:
        r = self.one(f"SELECT text FROM {self.table} WHERE cache_key=?", (key,))  # noqa: S608 - 表名为类常量
        return r[0] if r else None

    def put(self, key: str, value: str, act_id: str | None = None) -> None:
        self.exec(
            f"INSERT OR REPLACE INTO {self.table}(cache_key, act_id, text, created_at) VALUES (?,?,?,?)",  # noqa: S608
            (key, act_id, value, self.now()),
        )

    def delete_for_act(self, act_id: str) -> int:
        return self.exec(f"DELETE FROM {self.table} WHERE act_id=?", (act_id,)).rowcount  # noqa: S608

    def count(self) -> int:
        r = self.one(f"SELECT COUNT(*) FROM {self.table}")  # noqa: S608
        return int(r[0]) if r else 0


class SqliteDistillCacheRepository(_TextCacheRepo):
    table = "distill_cache"


class SqliteMonologueCacheRepository(_TextCacheRepo):
    table = "monologue_cache"


class SqliteDerivedCacheRepository(SqliteRepo):
    def get(self, key: str) -> str | None:
        r = self.one("SELECT payload_json FROM derived_cache WHERE cache_key=?", (key,))
        if not r:
            return None
        try:
            v = json.loads(r[0])
        except ValueError:
            return None
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)

    def put(self, key: str, value: str, act_id: str | None = None, *, kind: str | None = None) -> None:
        self.exec(
            "INSERT OR REPLACE INTO derived_cache(cache_key, kind, tip_act_id, payload_json, created_at)"
            " VALUES (?,?,?,?,?)",
            (key, kind or _derived_kind(key), act_id, json.dumps(value, ensure_ascii=False), self.now()),
        )

    def delete_kind(self, kind: str) -> int:
        return self.exec("DELETE FROM derived_cache WHERE kind=?", (kind,)).rowcount

    def count(self, kind: str | None = None) -> int:
        if kind:
            r = self.one("SELECT COUNT(*) FROM derived_cache WHERE kind=?", (kind,))
        else:
            r = self.one("SELECT COUNT(*) FROM derived_cache")
        return int(r[0]) if r else 0


_REPO_ATTR = {"distill_cache": "distill_cache", "monologue_cache": "monologue_cache", "derived_cache": "derived_cache"}


class SqliteCacheStore:
    """``CacheStore`` 的独立短事务实现。

    ``table="auto"``（缺省）：``monologue|…`` 键进 monologue_cache，``insight:…`` 键进 derived_cache，
    其余进 distill_cache。
    读失败返回 ``None``；写失败只记日志（缓存是可重算的派生物）。
    """

    def __init__(self, uow_factory: Any, table: str = "auto") -> None:
        if table != "auto" and table not in TABLES:
            raise ValueError(f"unknown cache table {table!r}")
        self._factory = uow_factory
        self._table = table

    def _attr(self, key: str) -> str:
        if self._table != "auto":
            return _REPO_ATTR[self._table]
        if key.startswith("monologue|"):
            return "monologue_cache"
        if key.startswith("insight:"):
            return "derived_cache"
        return "distill_cache"

    def get(self, key: str) -> str | None:
        attr = self._attr(key)
        try:
            with self._factory(readonly=True) as u:
                value = getattr(u, attr).get(key)
        except Exception:  # noqa: BLE001
            logger.warning("cache read failed table=%s key=%s", attr, key, exc_info=True)
            return None
        logger.debug("cache %s table=%s key=%s", "hit" if value is not None else "miss", attr, key)
        return value

    def put(self, key: str, value: str, act_id: str | None = None) -> None:
        attr = self._attr(key)
        try:
            with self._factory() as u:
                getattr(u, attr).put(key, value, act_id)
                u.commit()
        except Exception:  # noqa: BLE001
            logger.warning("cache write failed table=%s key=%s", attr, key, exc_info=True)
            return
        logger.debug("cache stored table=%s key=%s act=%s", attr, key, act_id)
