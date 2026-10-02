"""agents 仓储（20-agents.md §6）：agent_profiles（结构与元数据）/ agent_traces（缓存与支撑，可清空）。"""

from __future__ import annotations

import logging
import sqlite3

from fireside_agents.model import AgentProfile, AgentTrace, MonologuePolicy, ToolCallRecord
from fireside_kernel.clock import iso, parse_iso

from fireside_store.repos.base import SqliteRepo, jdump, jload

logger = logging.getLogger(__name__)


def _profile(r: sqlite3.Row) -> AgentProfile:
    return AgentProfile(
        id=r["id"],
        channel_id=r["channel_id"],
        role=r["role"],
        seat_id=r["seat_id"],
        worldview=r["worldview"],
        style=r["style"],
        instructions=r["instructions"],
        tools=tuple(jload(r["tools_json"]) or ()),
        monologue=MonologuePolicy.from_dict(jload(r["monologue_json"])),
        max_tool_calls=r["max_tool_calls"],
        version=r["version"],
        created_at=parse_iso(r["created_at"]),
        updated_at=parse_iso(r["updated_at"]),
        persisted=True,
    )


class SqliteAgentProfileRepository(SqliteRepo):
    def get(self, profile_id: str) -> AgentProfile | None:
        r = self.one("SELECT * FROM agent_profiles WHERE id = ?", (profile_id,))
        return _profile(r) if r else None

    def find(self, channel_id: str, role: str, seat_id: str | None = None) -> AgentProfile | None:
        if seat_id is None:
            r = self.one(
                "SELECT * FROM agent_profiles WHERE channel_id = ? AND role = ? AND seat_id IS NULL", (channel_id, role)
            )
        else:
            r = self.one(
                "SELECT * FROM agent_profiles WHERE channel_id = ? AND role = ? AND seat_id = ?",
                (channel_id, role, seat_id),
            )
        return _profile(r) if r else None

    def by_channel(self, channel_id: str) -> list[AgentProfile]:
        rows = self.all("SELECT * FROM agent_profiles WHERE channel_id = ? ORDER BY role, seat_id", (channel_id,))
        return [_profile(r) for r in rows]

    def upsert(self, p: AgentProfile) -> AgentProfile:
        self.exec(
            "INSERT INTO agent_profiles(id, channel_id, role, seat_id, worldview, style, instructions, tools_json,"
            " monologue_json, max_tool_calls, version, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET worldview=excluded.worldview, style=excluded.style,"
            " instructions=excluded.instructions, tools_json=excluded.tools_json,"
            " monologue_json=excluded.monologue_json, max_tool_calls=excluded.max_tool_calls,"
            " version=excluded.version, updated_at=excluded.updated_at",
            (
                p.id,
                p.channel_id,
                p.role,
                p.seat_id,
                p.worldview,
                p.style,
                p.instructions,
                jdump(list(p.tools)),
                jdump(p.monologue.to_dict()),
                p.max_tool_calls,
                p.version,
                iso(p.created_at),
                iso(p.updated_at),
            ),
        )
        saved = self.get(p.id)
        assert saved is not None
        return saved

    def delete(self, profile_id: str) -> bool:
        return self.exec("DELETE FROM agent_profiles WHERE id = ?", (profile_id,)).rowcount == 1


def _trace(r: sqlite3.Row) -> AgentTrace:
    return AgentTrace(
        id=r["id"],
        profile_id=r["profile_id"],
        profile_version=r["profile_version"],
        channel_id=r["channel_id"],
        role=r["role"],
        seat_id=r["seat_id"],
        run_id=r["run_id"],
        act_id=r["act_id"],
        purpose=r["purpose"],
        outcome=r["outcome"],
        dry_run=bool(r["dry_run"]),
        tool_calls=tuple(ToolCallRecord.from_dict(d) for d in jload(r["tool_calls_json"]) or ()),
        inner_monologues=tuple(jload(r["inner_monologues_json"]) or ()),
        output=jload(r["output_json"]),
        messages_json=r["messages_json"],
        requests=r["requests"],
        tokens_in=r["tokens_in"],
        tokens_out=r["tokens_out"],
        cost_usd_micros=r["cost_usd_micros"],
        error=r["error"],
        started_at=parse_iso(r["started_at"]),  # type: ignore[arg-type]
        ended_at=parse_iso(r["ended_at"]),  # type: ignore[arg-type]
    )


class SqliteAgentTraceRepository(SqliteRepo):
    def add(self, t: AgentTrace) -> None:
        self.exec(
            "INSERT INTO agent_traces(id, profile_id, profile_version, channel_id, role, seat_id, run_id, act_id,"
            " purpose, outcome, dry_run, tool_calls_json, inner_monologues_json, output_json, messages_json, requests,"
            " tokens_in, tokens_out, cost_usd_micros, error, started_at, ended_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                t.id,
                t.profile_id,
                t.profile_version,
                t.channel_id,
                t.role,
                t.seat_id,
                t.run_id,
                t.act_id,
                t.purpose,
                t.outcome,
                1 if t.dry_run else 0,
                jdump([c.to_dict() for c in t.tool_calls]),
                jdump(list(t.inner_monologues)),
                jdump(t.output) if t.output is not None else None,
                t.messages_json,
                t.requests,
                t.tokens_in,
                t.tokens_out,
                t.cost_usd_micros,
                t.error,
                iso(t.started_at),
                iso(t.ended_at),
            ),
        )

    def get(self, trace_id: str) -> AgentTrace | None:
        r = self.one("SELECT * FROM agent_traces WHERE id = ?", (trace_id,))
        return _trace(r) if r else None

    def list(
        self,
        *,
        channel_id: str | None = None,
        run_id: str | None = None,
        act_id: str | None = None,
        seat_id: str | None = None,
        limit: int = 50,
    ) -> list[AgentTrace]:
        where: list[str] = []
        params: list[object] = []
        for col, value in (("channel_id", channel_id), ("run_id", run_id), ("act_id", act_id), ("seat_id", seat_id)):
            if value:
                where.append(f"{col} = ?")
                params.append(value)
        sql = "SELECT * FROM agent_traces"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY started_at DESC, id DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        return [_trace(r) for r in self.all(sql, params)]

    def prune(self, before_iso: str) -> int:
        return self.exec("DELETE FROM agent_traces WHERE started_at < ?", (before_iso,)).rowcount
