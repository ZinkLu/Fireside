"""curation 仓储：fact_candidates / conflicts / annotations（索引列 + data_json）。"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence

from fireside_curation.domain.annotation import Annotation
from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict
from fireside_kernel.clock import iso

from fireside_store.codec import dumps, loads
from fireside_store.repos.base import SqliteRepo, placeholders

logger = logging.getLogger(__name__)


def _cand(r: sqlite3.Row) -> FactCandidate:
    return loads(FactCandidate, r["data_json"])  # type: ignore[return-value]


def _conf(r: sqlite3.Row) -> Conflict:
    return loads(Conflict, r["data_json"])  # type: ignore[return-value]


def _ann(r: sqlite3.Row) -> Annotation:
    return loads(Annotation, r["data_json"])  # type: ignore[return-value]


class SqliteCandidateRepository(SqliteRepo):
    def _vals(self, c: FactCandidate) -> tuple[object, ...]:
        return (
            c.act_id,
            c.channel_id,
            c.status,
            c.materialize_in_act_id,
            c.materialized_fact_id,
            dumps(c),
            iso(c.created_at),
            iso(c.decided_at),
        )

    def add_many(self, items: Sequence[FactCandidate]) -> None:
        for c in items:
            self.exec(
                "INSERT INTO fact_candidates(act_id, channel_id, status, materialize_in_act_id, materialized_fact_id,"
                " data_json, created_at, decided_at, id) VALUES (?,?,?,?,?,?,?,?,?)",
                (*self._vals(c), c.id),
            )
        logger.debug("candidates added n=%d", len(items))

    def get(self, candidate_id: str) -> FactCandidate | None:
        r = self.one("SELECT data_json FROM fact_candidates WHERE id=?", (candidate_id,))
        return _cand(r) if r else None

    def save(self, c: FactCandidate) -> None:
        self.exec(
            "UPDATE fact_candidates SET act_id=?, channel_id=?, status=?, materialize_in_act_id=?,"
            " materialized_fact_id=?, data_json=?, created_at=?, decided_at=? WHERE id=?",
            (*self._vals(c), c.id),
        )

    def list_for_act(self, act_id: str) -> list[FactCandidate]:
        return [
            _cand(r)
            for r in self.all("SELECT data_json FROM fact_candidates WHERE act_id=? ORDER BY created_at, id", (act_id,))
        ]

    def list_for_channel(self, channel_id: str, *, status: str | None = None) -> list[FactCandidate]:
        sql = "SELECT data_json FROM fact_candidates WHERE channel_id=?"
        params: list[object] = [channel_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        return [_cand(r) for r in self.all(sql + " ORDER BY created_at, id", params)]

    def list_to_materialize(self, act_id: str) -> list[FactCandidate]:
        return [
            _cand(r)
            for r in self.all(
                "SELECT data_json FROM fact_candidates WHERE status='adopted' AND materialize_in_act_id=?"
                " AND materialized_fact_id IS NULL ORDER BY created_at, id",
                (act_id,),
            )
        ]

    def list_by_materialize_target(self, act_id: str) -> list[FactCandidate]:
        return [
            _cand(r)
            for r in self.all(
                "SELECT data_json FROM fact_candidates WHERE materialize_in_act_id=? AND act_id<>?"
                " ORDER BY created_at, id",
                (act_id, act_id),
            )
        ]

    def delete_for_act(self, act_id: str) -> int:
        cur = self.exec("DELETE FROM fact_candidates WHERE act_id=?", (act_id,))
        return cur.rowcount


class SqliteConflictRepository(SqliteRepo):
    def _vals(self, k: Conflict) -> tuple[object, ...]:
        return (
            k.channel_id,
            k.act_id,
            k.candidate_id,
            k.existing_fact_id,
            k.kind,
            k.status,
            k.materialize_in_act_id,
            k.materialized_termination_id,
            dumps(k),
            iso(k.created_at),
            iso(k.resolution.resolved_at) if k.resolution else None,
        )

    def add_many(self, items: Sequence[Conflict]) -> None:
        for k in items:
            self.exec(
                "INSERT INTO conflicts(channel_id, act_id, candidate_id, existing_fact_id, kind, status,"
                " materialize_in_act_id, materialized_termination_id, data_json, created_at, resolved_at, id)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (*self._vals(k), k.id),
            )
        logger.debug("conflicts added n=%d", len(items))

    def get(self, conflict_id: str) -> Conflict | None:
        r = self.one("SELECT data_json FROM conflicts WHERE id=?", (conflict_id,))
        return _conf(r) if r else None

    def save(self, k: Conflict) -> None:
        self.exec(
            "UPDATE conflicts SET channel_id=?, act_id=?, candidate_id=?, existing_fact_id=?, kind=?, status=?,"
            " materialize_in_act_id=?, materialized_termination_id=?, data_json=?, created_at=?, resolved_at=?"
            " WHERE id=?",
            (*self._vals(k), k.id),
        )

    def list_open(self, channel_id: str) -> list[Conflict]:
        return self.list_for_channel(channel_id, status="open")

    def list_for_channel(self, channel_id: str, *, status: str | None = None) -> list[Conflict]:
        sql = "SELECT data_json FROM conflicts WHERE channel_id=?"
        params: list[object] = [channel_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        return [_conf(r) for r in self.all(sql + " ORDER BY created_at, id", params)]

    def list_for_candidate(self, candidate_id: str) -> list[Conflict]:
        return [
            _conf(r)
            for r in self.all(
                "SELECT data_json FROM conflicts WHERE candidate_id=? ORDER BY created_at, id", (candidate_id,)
            )
        ]

    def list_for_act(self, act_id: str) -> list[Conflict]:
        return [
            _conf(r)
            for r in self.all("SELECT data_json FROM conflicts WHERE act_id=? ORDER BY created_at, id", (act_id,))
        ]

    def list_to_materialize(self, act_id: str) -> list[Conflict]:
        rows = self.all(
            "SELECT data_json FROM conflicts WHERE status='resolved' AND materialize_in_act_id=?"
            " AND materialized_termination_id IS NULL ORDER BY created_at, id",
            (act_id,),
        )
        return [k for k in map(_conf, rows) if k.resolution is not None and k.resolution.choice == "take_new"]

    def list_by_materialize_target(self, act_id: str) -> list[Conflict]:
        return [
            _conf(r)
            for r in self.all(
                "SELECT data_json FROM conflicts WHERE materialize_in_act_id=? AND act_id<>? ORDER BY created_at, id",
                (act_id, act_id),
            )
        ]

    def open_for_lineage(self, channel_id: str, act_ids: Sequence[str]) -> list[str]:
        if not act_ids:
            return []
        rows = self.all(
            f"SELECT id FROM conflicts WHERE channel_id=? AND status='open'"  # noqa: S608
            f" AND act_id IN ({placeholders(len(act_ids))}) ORDER BY created_at, id",
            [channel_id, *act_ids],
        )
        return [r[0] for r in rows]

    def delete_for_act(self, act_id: str) -> int:
        cur = self.exec("DELETE FROM conflicts WHERE act_id=?", (act_id,))
        return cur.rowcount


class SqliteAnnotationRepository(SqliteRepo):
    def _vals(self, a: Annotation) -> tuple[object, ...]:
        return (a.channel_id, a.act_id, a.kind, a.status, dumps(a), iso(a.created_at), iso(a.updated_at))

    def add(self, a: Annotation) -> None:
        self.exec(
            "INSERT INTO annotations(channel_id, act_id, kind, status, data_json, created_at, updated_at, id)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (*self._vals(a), a.id),
        )

    def get(self, annotation_id: str) -> Annotation | None:
        r = self.one("SELECT data_json FROM annotations WHERE id=?", (annotation_id,))
        return _ann(r) if r else None

    def save(self, a: Annotation) -> None:
        self.exec(
            "UPDATE annotations SET channel_id=?, act_id=?, kind=?, status=?, data_json=?, created_at=?,"
            " updated_at=? WHERE id=?",
            (*self._vals(a), a.id),
        )

    def list_for_channel(self, channel_id: str, status: str | None = None) -> list[Annotation]:
        sql = "SELECT data_json FROM annotations WHERE channel_id=?"
        params: list[object] = [channel_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        return [_ann(r) for r in self.all(sql + " ORDER BY created_at, id", params)]

    def open_threads(self, channel_id: str) -> list[Annotation]:
        return [
            _ann(r)
            for r in self.all(
                "SELECT data_json FROM annotations WHERE channel_id=? AND kind='thread' AND status='open'"
                " ORDER BY created_at, id",
                (channel_id,),
            )
        ]

    def for_acts(self, channel_id: str, act_ids: Sequence[str]) -> list[Annotation]:
        if not act_ids:
            return []
        rows = self.all(
            f"SELECT data_json FROM annotations WHERE channel_id=?"  # noqa: S608
            f" AND act_id IN ({placeholders(len(act_ids))}) ORDER BY created_at, id",
            [channel_id, *act_ids],
        )
        return [_ann(r) for r in rows]

    def delete_for_act(self, act_id: str) -> int:
        cur = self.exec("DELETE FROM annotations WHERE act_id=?", (act_id,))
        return cur.rowcount
