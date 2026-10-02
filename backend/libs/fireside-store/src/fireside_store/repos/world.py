"""world 上下文仓储：worlds / entities / character_profiles / facts / fact_knowledge / fact_terminations / fact_references。"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Mapping, Sequence

from fireside_kernel.clock import iso, parse_iso
from fireside_kernel.errors import NotFound
from fireside_kernel.text import statement_hash
from fireside_kernel.triple import Triple
from fireside_world.domain.model import (
    CharacterProfile,
    Entity,
    Fact,
    FactTermination,
    Knowledge,
    Origin,
    Provenance,
    World,
)

from fireside_store.repos.base import SqliteRepo, jdump, jload, placeholders

logger = logging.getLogger(__name__)


class SqliteWorldRepository(SqliteRepo):
    def _row(self, r: sqlite3.Row) -> World:
        return World(
            id=r["id"],
            name=r["name"],
            description=r["description"],
            origin=Origin(kind=r["origin_kind"], source_ref=r["origin_source_ref"]),
            license_note=r["license_note"],
            created_at=parse_iso(r["created_at"]),
            updated_at=parse_iso(r["updated_at"]),  # type: ignore[arg-type]
        )

    def get(self, world_id: str) -> World | None:
        r = self.one("SELECT * FROM worlds WHERE id = ?", (world_id,))
        return self._row(r) if r else None

    def add(self, w: World) -> None:
        self.exec(
            "INSERT INTO worlds(id, name, description, origin_kind, origin_source_ref, license_note, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                w.id,
                w.name,
                w.description,
                w.origin.kind,
                w.origin.source_ref,
                w.license_note,
                iso(w.created_at),
                iso(w.updated_at),
            ),
        )

    def save(self, w: World) -> None:
        self.exec(
            "UPDATE worlds SET name=?, description=?, license_note=?, updated_at=? WHERE id=?",
            (w.name, w.description, w.license_note, iso(w.updated_at), w.id),
        )

    def list(self) -> list[World]:
        return [self._row(r) for r in self.all("SELECT * FROM worlds ORDER BY created_at DESC, id DESC")]

    def stats(self, world_id: str) -> dict[str, int]:
        r = self.one(
            """SELECT
                 (SELECT COUNT(*) FROM entities WHERE world_id=? AND kind='character' AND status='active') AS characters,
                 (SELECT COUNT(*) FROM entities WHERE world_id=? AND status='active') AS entities,
                 (SELECT COUNT(*) FROM facts WHERE world_id=? AND layer='world') AS facts,
                 (SELECT COUNT(*) FROM channels WHERE world_id=? AND status!='archived') AS channels""",
            (world_id, world_id, world_id, world_id),
        )
        return dict(r) if r else {}

    def delete(self, world_id: str) -> None:
        """级联删除世界与其设定（放行不可变触发器：登记 _purge_worlds）。"""
        self.exec("INSERT OR IGNORE INTO _purge_worlds(world_id) VALUES (?)", (world_id,))
        try:
            fact_ids = [r[0] for r in self.all("SELECT id FROM facts WHERE world_id=?", (world_id,))]
            if fact_ids:
                ph = placeholders(len(fact_ids))
                self.exec(f"DELETE FROM fact_references WHERE fact_id IN ({ph})", fact_ids)  # noqa: S608
                self.exec(f"DELETE FROM fact_terminations WHERE fact_id IN ({ph})", fact_ids)  # noqa: S608
            self.exec("DELETE FROM facts WHERE world_id=?", (world_id,))
            self.exec("DELETE FROM sample_installs WHERE world_id=?", (world_id,))
            self.exec("DELETE FROM worlds WHERE id=?", (world_id,))
        finally:
            self.exec("DELETE FROM _purge_worlds WHERE world_id=?", (world_id,))
        logger.info("world %s purged (%d facts)", world_id, len(fact_ids))


class SqliteEntityRepository(SqliteRepo):
    _SELECT = (
        "SELECT e.*, p.entity_id AS p_id, p.persona, p.voice, p.motivation, p.initial_beliefs_json, p.play_notes,"
        " p.sheet_json FROM entities e LEFT JOIN character_profiles p ON p.entity_id = e.id"
    )

    def _row(self, r: sqlite3.Row) -> Entity:
        profile = None
        if r["p_id"]:
            profile = CharacterProfile(
                entity_id=r["id"],
                persona=r["persona"],
                voice=r["voice"],
                motivation=r["motivation"],
                initial_beliefs=tuple(jload(r["initial_beliefs_json"], [])),
                play_notes=r["play_notes"],
                sheet=jload(r["sheet_json"]),
            )
        return Entity(
            id=r["id"],
            world_id=r["world_id"],
            kind=r["kind"],
            name=r["name"],
            aliases=tuple(jload(r["aliases_json"], [])),
            summary=r["summary"],
            attributes=jload(r["attributes_json"], {}),
            avatar_ref=r["avatar_ref"],
            status=r["status"],
            profile=profile,
            created_at=parse_iso(r["created_at"]),
            updated_at=parse_iso(r["updated_at"]),  # type: ignore[arg-type]
        )

    def get(self, entity_id: str) -> Entity | None:
        r = self.one(self._SELECT + " WHERE e.id = ?", (entity_id,))
        return self._row(r) if r else None

    def get_profile(self, entity_id: str) -> CharacterProfile | None:
        e = self.get(entity_id)
        return e.profile if e else None

    def by_ids(self, ids: Iterable[str]) -> list[Entity]:
        ids = list(dict.fromkeys(ids))
        if not ids:
            return []
        rows = self.all(self._SELECT + f" WHERE e.id IN ({placeholders(len(ids))})", ids)  # noqa: S608
        return [self._row(r) for r in rows]

    def add(self, e: Entity) -> None:
        self.exec(
            "INSERT INTO entities(id, world_id, kind, name, aliases_json, summary, attributes_json, avatar_ref, status,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                e.id,
                e.world_id,
                e.kind,
                e.name,
                jdump(list(e.aliases)),
                e.summary,
                jdump(e.attributes),
                e.avatar_ref,
                e.status,
                iso(e.created_at),
                iso(e.updated_at),
            ),
        )
        if e.profile is not None:
            self._upsert_profile(e)

    def _upsert_profile(self, e: Entity) -> None:
        p = e.profile
        assert p is not None
        self.exec(
            "INSERT INTO character_profiles(entity_id, persona, voice, motivation, initial_beliefs_json, play_notes,"
            " sheet_json, updated_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(entity_id) DO UPDATE SET"
            " persona=excluded.persona, voice=excluded.voice, motivation=excluded.motivation,"
            " initial_beliefs_json=excluded.initial_beliefs_json, play_notes=excluded.play_notes,"
            " sheet_json=excluded.sheet_json, updated_at=excluded.updated_at",
            (
                e.id,
                p.persona,
                p.voice,
                p.motivation,
                jdump(list(p.initial_beliefs)),
                p.play_notes,
                jdump(p.sheet) if p.sheet is not None else None,
                iso(e.updated_at),
            ),
        )

    def save(self, e: Entity) -> None:
        self.exec(
            "UPDATE entities SET name=?, aliases_json=?, summary=?, attributes_json=?, avatar_ref=?, status=?,"
            " updated_at=? WHERE id=?",
            (
                e.name,
                jdump(list(e.aliases)),
                e.summary,
                jdump(e.attributes),
                e.avatar_ref,
                e.status,
                iso(e.updated_at),
                e.id,
            ),
        )
        if e.profile is not None:
            self._upsert_profile(e)

    def list(self, world_id: str, *, kind: str | None = None, include_archived: bool = False) -> list[Entity]:
        sql = self._SELECT + " WHERE e.world_id = ?"
        params: list[object] = [world_id]
        if kind:
            sql += " AND e.kind = ?"
            params.append(kind)
        if not include_archived:
            sql += " AND e.status = 'active'"
        sql += " ORDER BY e.created_at, e.id"
        return [self._row(r) for r in self.all(sql, params)]


def _fact_from_row(r: sqlite3.Row, known_by: Sequence[str]) -> Fact:
    structured = Triple.from_dict(jload(r["structured_json"]))
    return Fact(
        id=r["id"],
        world_id=r["world_id"],
        layer=r["layer"],
        channel_id=r["channel_id"],
        born_act_id=r["born_act_id"],
        statement=r["statement"],
        structured=structured,
        knowledge=Knowledge(scope=r["knowledge_scope"], known_by=tuple(sorted(known_by))),
        presentation=r["presentation"],
        provenance=Provenance(
            kind=r["prov_kind"],
            author_role=r["prov_author_role"],
            source_event_ids=tuple(jload(r["prov_source_event_ids_json"], [])),
            source_fact_id=r["prov_source_fact_id"],
            source_candidate_id=r["prov_source_candidate_id"],
            import_job_id=r["prov_import_job_id"],
            import_source_id=r["prov_import_source_id"],
        ),
        revision_of=r["revision_of"],
        tags=tuple(jload(r["tags_json"], [])),
        created_at=parse_iso(r["created_at"]),  # type: ignore[arg-type]
    )


class SqliteFactRepository(SqliteRepo):
    def _hydrate(self, rows: list[sqlite3.Row]) -> list[Fact]:
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        known: dict[str, list[str]] = {i: [] for i in ids}
        for chunk in _chunks(ids, 500):
            for k in self.all(
                f"SELECT fact_id, entity_id FROM fact_knowledge WHERE fact_id IN ({placeholders(len(chunk))})",  # noqa: S608
                chunk,
            ):
                known[k["fact_id"]].append(k["entity_id"])
        return [_fact_from_row(r, known[r["id"]]) for r in rows]

    def get(self, fact_id: str) -> Fact | None:
        rows = self.all("SELECT * FROM facts WHERE id = ?", (fact_id,))
        out = self._hydrate(rows)
        return out[0] if out else None

    def add(self, f: Fact) -> None:
        p = f.provenance
        self.exec(
            "INSERT INTO facts(id, world_id, layer, channel_id, born_act_id, statement, statement_hash, structured_json,"
            " knowledge_scope, presentation, prov_kind, prov_author_role, prov_source_event_ids_json,"
            " prov_source_fact_id, prov_source_candidate_id, prov_import_job_id, prov_import_source_id, revision_of,"
            " tags_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f.id,
                f.world_id,
                f.layer,
                f.channel_id,
                f.born_act_id,
                f.statement,
                statement_hash(f.statement),
                jdump(f.structured.to_dict()) if f.structured else None,
                f.knowledge.scope,
                f.presentation,
                p.kind,
                p.author_role,
                jdump(list(p.source_event_ids)),
                p.source_fact_id,
                p.source_candidate_id,
                p.import_job_id,
                p.import_source_id,
                f.revision_of,
                jdump(list(f.tags)),
                iso(f.created_at),
            ),
        )
        for eid in f.knowledge.known_by:
            self.exec("INSERT OR IGNORE INTO fact_knowledge(fact_id, entity_id) VALUES (?,?)", (f.id, eid))

    def patch_metadata(self, fact_id: str, *, knowledge=None, presentation=None, tags=None) -> Fact:  # type: ignore[no-untyped-def]
        if knowledge is not None:
            self.exec("UPDATE facts SET knowledge_scope=? WHERE id=?", (knowledge.scope, fact_id))
            self.exec("DELETE FROM fact_knowledge WHERE fact_id=?", (fact_id,))
            for eid in knowledge.known_by:
                self.exec("INSERT OR IGNORE INTO fact_knowledge(fact_id, entity_id) VALUES (?,?)", (fact_id, eid))
        if presentation is not None:
            self.exec("UPDATE facts SET presentation=? WHERE id=?", (presentation, fact_id))
        if tags is not None:
            self.exec("UPDATE facts SET tags_json=? WHERE id=?", (jdump(list(tags)), fact_id))
        f = self.get(fact_id)
        if f is None:
            raise NotFound("fact", fact_id)
        return f

    def by_world(self, world_id: str, *, layer: str | None = None, channel_id: str | None = None) -> list[Fact]:
        sql = "SELECT * FROM facts WHERE world_id = ?"
        params: list[object] = [world_id]
        if layer:
            sql += " AND layer = ?"
            params.append(layer)
        if channel_id:
            sql += " AND channel_id = ?"
            params.append(channel_id)
        sql += " ORDER BY created_at, id"
        return self._hydrate(self.all(sql, params))

    def by_ids(self, ids: Iterable[str]) -> list[Fact]:
        ids = list(dict.fromkeys(ids))
        rows: list[sqlite3.Row] = []
        for chunk in _chunks(ids, 500):
            rows += self.all(f"SELECT * FROM facts WHERE id IN ({placeholders(len(chunk))})", chunk)  # noqa: S608
        return self._hydrate(rows)

    def revision_chain(self, fact_id: str) -> list[Fact]:
        """沿 revision_of 双向展开，按时间排序。"""
        seen: dict[str, Fact] = {}
        frontier = [fact_id]
        while frontier:
            fid = frontier.pop()
            if fid in seen:
                continue
            f = self.get(fid)
            if f is None:
                continue
            seen[fid] = f
            if f.revision_of:
                frontier.append(f.revision_of)
            frontier += [r[0] for r in self.all("SELECT id FROM facts WHERE revision_of = ?", (fid,))]
        return sorted(seen.values(), key=lambda f: (f.created_at, f.id))

    def search(self, world_id: str, q: str, *, limit: int = 50) -> list[Fact]:
        q = q.strip()
        if not q:
            return []
        if len(q) >= 3:
            rows = self.all(
                "SELECT f.* FROM facts_fts JOIN facts f ON f.rowid = facts_fts.rowid"
                " WHERE facts_fts MATCH ? AND f.world_id = ? LIMIT ?",
                ('"' + q.replace('"', '""') + '"', world_id, limit),
            )
        else:  # trigram 至少三个字符；短查询退化为 LIKE
            rows = self.all(
                "SELECT * FROM facts WHERE world_id = ? AND statement LIKE ? LIMIT ?", (world_id, f"%{q}%", limit)
            )
        return self._hydrate(rows)

    def by_import_source_id(self, world_id: str, source_id: str) -> Fact | None:
        rows = self.all(
            "SELECT * FROM facts WHERE world_id=? AND prov_import_source_id=? LIMIT 1", (world_id, source_id)
        )
        out = self._hydrate(rows)
        return out[0] if out else None

    def by_statement_hash(self, world_id: str, h: str) -> Fact | None:
        rows = self.all("SELECT * FROM facts WHERE world_id=? AND statement_hash=? LIMIT 1", (world_id, h))
        out = self._hydrate(rows)
        return out[0] if out else None

    def born_in(self, act_ids: Sequence[str]) -> list[Fact]:
        if not act_ids:
            return []
        rows = self.all(f"SELECT * FROM facts WHERE born_act_id IN ({placeholders(len(act_ids))})", list(act_ids))  # noqa: S608
        return self._hydrate(rows)

    def delete_born_in_draft(self, act_id: str) -> list[str]:
        ids = [r[0] for r in self.all("SELECT id FROM facts WHERE born_act_id = ?", (act_id,))]
        for fid in ids:
            self.exec("DELETE FROM fact_references WHERE fact_id=?", (fid,))
            self.exec("DELETE FROM fact_terminations WHERE fact_id=?", (fid,))
        self.exec("DELETE FROM facts WHERE born_act_id = ?", (act_id,))
        if ids:
            logger.info("deleted %d fact(s) born in draft %s", len(ids), act_id)
        return ids


class SqliteTerminationRepository(SqliteRepo):
    def _row(self, r: sqlite3.Row) -> FactTermination:
        return FactTermination(
            id=r["id"],
            fact_id=r["fact_id"],
            act_id=r["act_id"],
            cause=r["cause"],
            cause_ref=r["cause_ref"],
            note=r["note"],
            created_at=parse_iso(r["created_at"]),  # type: ignore[arg-type]
        )

    def add(self, t: FactTermination) -> None:
        self.exec(
            "INSERT INTO fact_terminations(id, fact_id, act_id, cause, cause_ref, note, created_at) VALUES (?,?,?,?,?,?,?)",
            (t.id, t.fact_id, t.act_id, t.cause, t.cause_ref, t.note, iso(t.created_at)),
        )

    def for_facts(self, fact_ids: Iterable[str]) -> list[FactTermination]:
        ids = list(dict.fromkeys(fact_ids))
        out: list[FactTermination] = []
        for chunk in _chunks(ids, 500):
            rows = self.all(
                f"SELECT * FROM fact_terminations WHERE fact_id IN ({placeholders(len(chunk))}) ORDER BY id",  # noqa: S608
                chunk,
            )
            out += [self._row(r) for r in rows]
        return out

    def for_world(self, world_id: str) -> list[FactTermination]:
        rows = self.all(
            "SELECT t.* FROM fact_terminations t JOIN facts f ON f.id = t.fact_id WHERE f.world_id = ? ORDER BY t.id",
            (world_id,),
        )
        return [self._row(r) for r in rows]

    def at_act(self, act_id: str) -> list[FactTermination]:
        return [self._row(r) for r in self.all("SELECT * FROM fact_terminations WHERE act_id=?", (act_id,))]

    def delete_for_draft(self, act_id: str) -> None:
        self.exec("DELETE FROM fact_terminations WHERE act_id = ?", (act_id,))


class SqliteFactReferenceRepository(SqliteRepo):
    def add(self, fact_id: str, act_id: str, source: str, event_id: str | None = None) -> None:
        self.exec(
            "INSERT OR IGNORE INTO fact_references(fact_id, act_id, source, event_id) VALUES (?,?,?,?)",
            (fact_id, act_id, source, event_id),
        )

    def invoked_in(self, act_ids: Sequence[str]) -> Mapping[str, frozenset[str]]:
        out: dict[str, set[str]] = {a: set() for a in act_ids}
        for chunk in _chunks(list(act_ids), 500):
            for r in self.all(
                f"SELECT fact_id, act_id FROM fact_references WHERE act_id IN ({placeholders(len(chunk))})",  # noqa: S608
                chunk,
            ):
                out.setdefault(r["act_id"], set()).add(r["fact_id"])
        return {k: frozenset(v) for k, v in out.items()}

    def delete_for_act(self, act_id: str) -> None:
        self.exec("DELETE FROM fact_references WHERE act_id = ?", (act_id,))


def _chunks(items: list[str], n: int) -> Iterable[list[str]]:
    for i in range(0, len(items), n):
        yield items[i : i + n]
