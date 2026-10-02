"""rehearsal 仓储：act_records / runs / advance_tasks。"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from typing import Any

from fireside_kernel.clock import iso, parse_iso
from fireside_rehearsal.domain.model import (
    ActPlan,
    ActRecord,
    AdvanceTask,
    Awaiting,
    Direction,
    Run,
    RunCursor,
    RunError,
    Summary,
    Usage,
)

from fireside_store.codec import dumps, from_jsonable, loads, to_jsonable
from fireside_store.repos.base import SqliteRepo, jdump, jload, placeholders

logger = logging.getLogger(__name__)


def _record(r: sqlite3.Row) -> ActRecord:
    return ActRecord(
        act_id=r["act_id"],
        kind=r["kind"],
        direction=loads(Direction, r["direction_json"]),
        present_seat_ids=tuple(jload(r["present_seat_ids_json"], [])),
        plan=loads(ActPlan, r["plan_json"]),
        summary=loads(Summary, r["summary_json"]),
        usage=from_jsonable(Usage, jload(r["usage_json"], {})),
        is_key_act=bool(r["is_key_act"]),
    )


class SqliteActRecordRepository(SqliteRepo):
    def get(self, act_id: str) -> ActRecord | None:
        r = self.one("SELECT * FROM act_records WHERE act_id=?", (act_id,))
        return _record(r) if r else None

    def by_ids(self, act_ids: Sequence[str]) -> dict[str, ActRecord]:
        if not act_ids:
            return {}
        rows = self.all(f"SELECT * FROM act_records WHERE act_id IN ({placeholders(len(act_ids))})", list(act_ids))  # noqa: S608
        return {r["act_id"]: _record(r) for r in rows}

    def save(self, rec: ActRecord) -> None:
        """插入或更新（定稿后只有 is_key_act 可改；触发器兜底）。"""
        existing = self.one("SELECT act_id FROM act_records WHERE act_id=?", (rec.act_id,))
        vals = (
            rec.kind,
            dumps(rec.direction),
            jdump(list(rec.present_seat_ids)),
            dumps(rec.plan),
            dumps(rec.summary),
            jdump(to_jsonable(rec.usage)),
            int(rec.is_key_act),
            self.now(),
        )
        if existing:
            self.exec(
                "UPDATE act_records SET kind=?, direction_json=?, present_seat_ids_json=?, plan_json=?, summary_json=?,"
                " usage_json=?, is_key_act=?, updated_at=? WHERE act_id=?",
                (*vals, rec.act_id),
            )
        else:
            self.exec(
                "INSERT INTO act_records(kind, direction_json, present_seat_ids_json, plan_json, summary_json,"
                " usage_json, is_key_act, updated_at, act_id) VALUES (?,?,?,?,?,?,?,?,?)",
                (*vals, rec.act_id),
            )

    def set_key_act(self, act_id: str, value: bool) -> None:
        self.exec("UPDATE act_records SET is_key_act=?, updated_at=? WHERE act_id=?", (int(value), self.now(), act_id))

    def present_seat_ids(self, act_id: str) -> list[str] | None:
        r = self.one("SELECT present_seat_ids_json FROM act_records WHERE act_id=?", (act_id,))
        return list(jload(r[0], [])) if r else None

    def direction_text(self, act_id: str) -> str | None:
        r = self.one("SELECT direction_json FROM act_records WHERE act_id=?", (act_id,))
        if not r or not r[0]:
            return None
        d = jload(r[0], {})
        return d.get("text") if isinstance(d, dict) else None

    def export_view(self, act_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for act_id, rec in self.by_ids(act_ids).items():
            out[act_id] = {
                "direction": to_jsonable(rec.direction) if rec.direction else None,
                "present_seat_ids": list(rec.present_seat_ids),
                "summary": to_jsonable(rec.summary) if rec.summary else None,
                "usage": to_jsonable(rec.usage),
                "is_key_act": rec.is_key_act,
                "kind": rec.kind,
            }
        return out

    def delete(self, act_id: str) -> None:
        self.exec("DELETE FROM act_records WHERE act_id=?", (act_id,))


def _run(r: sqlite3.Row) -> Run:
    return Run(
        id=r["id"],
        act_id=r["act_id"],
        channel_id=r["channel_id"],
        branch_id=r["branch_id"],
        status=r["status"],
        plan=from_jsonable(ActPlan, jload(r["plan_json"], {})),
        cursor=loads(RunCursor, r["cursor_json"]),
        awaiting=loads(Awaiting, r["awaiting_json"]),
        first_seq=r["first_seq"],
        last_seq=r["last_seq"],
        usage=from_jsonable(Usage, jload(r["usage_json"], {})),
        error=loads(RunError, r["error_json"]),
        started_at=parse_iso(r["started_at"]),
        ended_at=parse_iso(r["ended_at"]),
        created_at=parse_iso(r["created_at"]),  # type: ignore[arg-type]
    )


class SqliteRunRepository(SqliteRepo):
    def get(self, run_id: str) -> Run | None:
        r = self.one("SELECT * FROM runs WHERE id=?", (run_id,))
        return _run(r) if r else None

    def add(self, run: Run) -> None:
        self.exec(
            "INSERT INTO runs(id, act_id, channel_id, branch_id, status, plan_json, cursor_json, awaiting_json, first_seq,"
            " last_seq, usage_json, error_json, started_at, ended_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                run.id,
                run.act_id,
                run.channel_id,
                run.branch_id,
                run.status,
                dumps(run.plan),
                dumps(run.cursor),
                dumps(run.awaiting),
                run.first_seq,
                run.last_seq,
                jdump(to_jsonable(run.usage)),
                dumps(run.error),
                iso(run.started_at),
                iso(run.ended_at),
                iso(run.created_at),
            ),
        )

    def save(self, run: Run) -> None:
        self.exec(
            "UPDATE runs SET status=?, plan_json=?, cursor_json=?, awaiting_json=?, first_seq=?, last_seq=?, usage_json=?,"
            " error_json=?, started_at=?, ended_at=? WHERE id=?",
            (
                run.status,
                dumps(run.plan),
                dumps(run.cursor),
                dumps(run.awaiting),
                run.first_seq,
                run.last_seq,
                jdump(to_jsonable(run.usage)),
                dumps(run.error),
                iso(run.started_at),
                iso(run.ended_at),
                run.id,
            ),
        )

    def for_act(self, act_id: str) -> list[Run]:
        return [_run(r) for r in self.all("SELECT * FROM runs WHERE act_id=? ORDER BY created_at, id", (act_id,))]

    def active_for_branch(self, branch_id: str) -> Run | None:
        r = self.one(
            "SELECT * FROM runs WHERE branch_id=? AND status IN ('queued','running','awaiting_human') LIMIT 1",
            (branch_id,),
        )
        return _run(r) if r else None

    def active_for_act(self, act_id: str) -> Run | None:
        r = self.one(
            "SELECT * FROM runs WHERE act_id=? AND status IN ('queued','running','awaiting_human') LIMIT 1", (act_id,)
        )
        return _run(r) if r else None

    def all_active(self) -> list[Run]:
        return [_run(r) for r in self.all("SELECT * FROM runs WHERE status IN ('queued','running','awaiting_human')")]


class SqliteAdvanceTaskRepository(SqliteRepo):
    def get(self, task_id: str) -> AdvanceTask | None:
        r = self.one("SELECT data_json FROM advance_tasks WHERE id=?", (task_id,))
        return from_jsonable(AdvanceTask, jload(r[0])) if r else None

    def add(self, t: AdvanceTask) -> None:
        self.exec(
            "INSERT INTO advance_tasks(id, branch_id, channel_id, status, data_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (t.id, t.branch_id, t.channel_id, t.status, jdump(to_jsonable(t)), iso(t.created_at), iso(t.updated_at)),
        )

    def save(self, t: AdvanceTask) -> None:
        self.exec(
            "UPDATE advance_tasks SET status=?, data_json=?, updated_at=? WHERE id=?",
            (t.status, jdump(to_jsonable(t)), iso(t.updated_at), t.id),
        )

    def active(self) -> list[AdvanceTask]:
        rows = self.all("SELECT data_json FROM advance_tasks WHERE status IN ('queued','running')")
        return [from_jsonable(AdvanceTask, jload(r[0])) for r in rows]
