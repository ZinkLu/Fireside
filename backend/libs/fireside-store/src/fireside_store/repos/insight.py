"""insight 仓储：reminders（09-insight.md §3.1 ReminderRepository）。

``upsert_by_key``：同幕同 ``dedup_key`` 只保留一条；已存在者**保留原状态与 id**（dismissed / used 不被重算覆盖），
只刷新文本与引用。
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence

from fireside_insight.domain.reminder import Reminder

from fireside_store.repos.base import SqliteRepo, iso, jdump, jload, parse_iso, placeholders

logger = logging.getLogger(__name__)


def _row(r: sqlite3.Row) -> Reminder:
    d = jload(r["data_json"], {})
    return Reminder(
        id=r["id"],
        channel_id=r["channel_id"],
        act_id=r["act_id"],
        timing=r["timing"],
        kind=r["kind"],
        text=d.get("text", ""),
        fact_ids=tuple(d.get("fact_ids", ())),
        entity_ids=tuple(d.get("entity_ids", ())),
        annotation_id=d.get("annotation_id"),
        status=r["status"],
        created_at=parse_iso(r["created_at"]),  # type: ignore[arg-type]
    )


def _data(r: Reminder) -> str:
    return jdump(
        {
            "text": r.text,
            "fact_ids": list(r.fact_ids),
            "entity_ids": list(r.entity_ids),
            "annotation_id": r.annotation_id,
        }
    )


class SqliteReminderRepository(SqliteRepo):
    def get(self, reminder_id: str) -> Reminder | None:
        r = self.one("SELECT * FROM reminders WHERE id=?", (reminder_id,))
        return _row(r) if r else None

    def list_for_act(self, act_id: str, timing: str | None = None) -> list[Reminder]:
        if timing:
            rows = self.all(
                "SELECT * FROM reminders WHERE act_id=? AND timing=? ORDER BY created_at, id", (act_id, timing)
            )
        else:
            rows = self.all("SELECT * FROM reminders WHERE act_id=? ORDER BY timing DESC, created_at, id", (act_id,))
        return [_row(r) for r in rows]

    def upsert_by_key(self, items: Sequence[Reminder]) -> list[Reminder]:
        out: list[Reminder] = []
        for it in items:
            key = it.dedup_key
            r = self.one("SELECT * FROM reminders WHERE act_id=? AND dedup_key=?", (it.act_id, key))
            if r is None:
                self.exec(
                    "INSERT INTO reminders(id, channel_id, act_id, timing, kind, dedup_key, status, data_json,"
                    " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        it.id,
                        it.channel_id,
                        it.act_id,
                        it.timing,
                        it.kind,
                        key,
                        it.status,
                        _data(it),
                        iso(it.created_at),
                    ),
                )
                out.append(it)
            else:
                existing = _row(r)
                self.exec("UPDATE reminders SET data_json=? WHERE id=?", (_data(it), existing.id))
                out.append(
                    Reminder(
                        id=existing.id,
                        channel_id=existing.channel_id,
                        act_id=existing.act_id,
                        timing=existing.timing,
                        kind=existing.kind,
                        text=it.text,
                        fact_ids=it.fact_ids,
                        entity_ids=it.entity_ids,
                        annotation_id=it.annotation_id,
                        status=existing.status,
                        created_at=existing.created_at,
                    )
                )
        logger.debug("reminders upserted: %d", len(out))
        return out

    def save(self, item: Reminder) -> None:
        self.exec(
            "UPDATE reminders SET status=?, data_json=? WHERE id=?",
            (item.status, _data(item), item.id),
        )

    def delete_unshown_not_in(self, act_id: str, timing: str, keys: Sequence[str]) -> None:
        sql = "DELETE FROM reminders WHERE act_id=? AND timing=? AND status='shown'"
        params: list[object] = [act_id, timing]
        if keys:
            sql += f" AND dedup_key NOT IN ({placeholders(len(keys))})"
            params += list(keys)
        n = self.exec(sql, params).rowcount
        if n:
            logger.debug("reminders pruned act=%s timing=%s removed=%d", act_id, timing, n)

    def delete_for_act(self, act_id: str) -> None:
        self.exec("DELETE FROM reminders WHERE act_id=?", (act_id,))
