"""设置键值表与示例安装记录。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_store.repos.base import SqliteRepo, jdump, jload

logger = logging.getLogger(__name__)


class SqliteSettingsRepository(SqliteRepo):
    def get(self, key: str, default: Any = None) -> Any:
        r = self.one("SELECT value_json FROM settings WHERE key=?", (key,))
        return jload(r[0], default) if r else default

    def put(self, key: str, value: Any) -> None:
        self.exec(
            "INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (key, jdump(value), self.now()),
        )
        logger.info("setting %s updated", key)

    def all_keys(self) -> list[str]:
        return [r[0] for r in self.all("SELECT key FROM settings ORDER BY key")]


class SqliteSampleInstallRepository(SqliteRepo):
    def find(self, name: str) -> dict[str, Any] | None:
        r = self.one(
            "SELECT si.* FROM sample_installs si JOIN worlds w ON w.id = si.world_id WHERE si.name=?"
            " ORDER BY si.installed_at LIMIT 1",
            (name,),
        )
        return dict(r) if r else None

    def add(
        self,
        *,
        name: str,
        version: str,
        world_id: str,
        channel_id: str | None,
        branch_id: str | None,
        act_id: str | None,
    ) -> None:
        self.exec(
            "INSERT OR REPLACE INTO sample_installs(name, version, world_id, channel_id, branch_id, act_id, installed_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (name, version, world_id, channel_id, branch_id, act_id, self.now()),
        )

    def installed_names(self) -> set[str]:
        return {r[0] for r in self.all("SELECT si.name FROM sample_installs si JOIN worlds w ON w.id = si.world_id")}
