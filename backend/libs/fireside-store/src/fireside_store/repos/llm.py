"""llm 账本与嵌入缓存仓储：llm_usage / embedding_cache（02-llm.md §3.1，18-mediagen.md §4.6）。"""

from __future__ import annotations

import logging
import sqlite3
import struct
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from fireside_kernel.clock import iso, parse_iso
from fireside_llm.types import ModalityAggregate, PurposeAggregate, UsageAggregate, UsageRecord

from fireside_store.repos.base import SqliteRepo

logger = logging.getLogger(__name__)

_EQ_FILTERS = (
    "channel_id",
    "branch_id",
    "act_id",
    "run_id",
    "world_id",
    "job_id",
    "modality",
    "purpose",
    "outcome",
    "seat_id",
)


def _where(filters: dict[str, Any]) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for key, value in filters.items():
        if value is None:
            continue
        if key in _EQ_FILTERS:
            clauses.append(f"{key} = ?")
            params.append(str(value))
        elif key == "since":
            clauses.append("ts >= ?")
            params.append(iso(value) if isinstance(value, datetime) else str(value))
        elif key == "until":
            clauses.append("ts < ?")
            params.append(iso(value) if isinstance(value, datetime) else str(value))
        else:
            raise ValueError(f"unknown usage filter: {key}")
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def _record(r: sqlite3.Row) -> UsageRecord:
    return UsageRecord(
        id=r["id"],
        ts=parse_iso(r["ts"]),
        purpose=r["purpose"],
        provider=r["provider"],  # type: ignore[arg-type]
        model=r["model"],
        modality=r["modality"],
        tokens_in=r["tokens_in"],
        tokens_out=r["tokens_out"],
        units=r["units"],
        unit_kind=r["unit_kind"],
        cost_usd_micros=r["cost_usd_micros"],
        cost_unknown=bool(r["cost_unknown"]),
        outcome=r["outcome"],
        latency_ms=r["latency_ms"],
        world_id=r["world_id"],
        channel_id=r["channel_id"],
        branch_id=r["branch_id"],
        act_id=r["act_id"],
        run_id=r["run_id"],
        seat_id=r["seat_id"],
        job_id=r["job_id"],
        trace_id=r["trace_id"],
    )


class SqliteUsageRepository(SqliteRepo):
    def add(self, rec: UsageRecord) -> None:
        self.exec(
            "INSERT INTO llm_usage(id, ts, purpose, provider, model, modality, tokens_in, tokens_out, units, unit_kind,"
            " cost_usd_micros, cost_unknown, outcome, latency_ms, world_id, channel_id, branch_id, act_id, run_id,"
            " seat_id, job_id, trace_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                rec.id,
                iso(rec.ts),
                str(rec.purpose),
                rec.provider,
                rec.model,
                rec.modality,
                rec.tokens_in,
                rec.tokens_out,
                rec.units,
                rec.unit_kind,
                rec.cost_usd_micros,
                int(rec.cost_unknown),
                rec.outcome,
                rec.latency_ms,
                rec.world_id,
                rec.channel_id,
                rec.branch_id,
                rec.act_id,
                rec.run_id,
                rec.seat_id,
                rec.job_id,
                rec.trace_id,
            ),
        )
        logger.debug("usage %s inserted (purpose=%s outcome=%s)", rec.id, rec.purpose, rec.outcome)

    def aggregate(self, **filters: Any) -> UsageAggregate:
        where, params = _where(filters)
        tot = self.one(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(tokens_in),0) AS tin, COALESCE(SUM(tokens_out),0) AS tout,"
            f" COALESCE(SUM(cost_usd_micros),0) AS cost, COALESCE(MAX(cost_unknown),0) AS unk FROM llm_usage{where}",  # noqa: S608
            params,
        )
        by_purpose = tuple(
            PurposeAggregate(
                purpose=r["purpose"],
                calls=r["calls"],
                tokens_in=r["tin"],
                tokens_out=r["tout"],
                cost_usd_micros=r["cost"],
            )
            for r in self.all(
                "SELECT purpose, COUNT(*) AS calls, SUM(tokens_in) AS tin, SUM(tokens_out) AS tout,"
                f" SUM(cost_usd_micros) AS cost FROM llm_usage{where} GROUP BY purpose ORDER BY purpose",  # noqa: S608
                params,
            )
        )
        by_modality = tuple(
            ModalityAggregate(modality=r["modality"], calls=r["calls"], units=r["units"], cost_usd_micros=r["cost"])
            for r in self.all(
                "SELECT modality, COUNT(*) AS calls, SUM(units) AS units, SUM(cost_usd_micros) AS cost"
                f" FROM llm_usage{where} GROUP BY modality ORDER BY modality",  # noqa: S608
                params,
            )
        )
        return UsageAggregate(
            calls=tot["calls"],
            tokens_in=tot["tin"],
            tokens_out=tot["tout"],
            cost_usd_micros=tot["cost"],
            cost_unknown=bool(tot["unk"]),
            by_purpose=by_purpose,
            by_modality=by_modality,
        )

    def sum_by_run(self, run_id: str) -> UsageAggregate:
        return self.aggregate(run_id=run_id)

    def recent_by_purpose(self, purpose: str, channel_id: str | None, limit: int) -> list[UsageRecord]:
        if channel_id is None:
            rows = self.all(
                "SELECT * FROM llm_usage WHERE purpose=? ORDER BY ts DESC, id DESC LIMIT ?", (str(purpose), limit)
            )
        else:
            rows = self.all(
                "SELECT * FROM llm_usage WHERE purpose=? AND channel_id=? ORDER BY ts DESC, id DESC LIMIT ?",
                (str(purpose), channel_id, limit),
            )
        return [_record(r) for r in rows]

    def list(self, *, limit: int = 100, **filters: Any) -> list[UsageRecord]:
        where, params = _where(filters)
        rows = self.all(
            f"SELECT * FROM llm_usage{where} ORDER BY ts DESC, id DESC LIMIT ?",  # noqa: S608
            [*params, limit],
        )
        return [_record(r) for r in rows]

    def get(self, usage_id: str) -> UsageRecord | None:
        r = self.one("SELECT * FROM llm_usage WHERE id=?", (usage_id,))
        return _record(r) if r else None


def pack_vector(vec: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes, dim: int) -> list[float]:
    return list(struct.unpack(f"<{dim}f", blob))


class SqliteEmbeddingCacheRepository(SqliteRepo):
    def get_many(self, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], list[float]]:
        out: dict[tuple[str, str], list[float]] = {}
        for text_hash, model in keys:
            r = self.one("SELECT dim, vector FROM embedding_cache WHERE text_hash=? AND model=?", (text_hash, model))
            if r is not None:
                out[(text_hash, model)] = unpack_vector(r["vector"], r["dim"])
        logger.debug("embedding cache lookup: %d/%d hit(s)", len(out), len(keys))
        return out

    def put_many(self, items: Sequence[tuple[str, str, list[float]]]) -> None:
        now = self.now()
        self.conn.executemany(
            "INSERT OR REPLACE INTO embedding_cache(text_hash, model, dim, vector, created_at) VALUES (?,?,?,?,?)",
            [(h, m, len(v), pack_vector(v), now) for h, m, v in items],
        )
        logger.debug("embedding cache stored %d vector(s)", len(items))
