"""timeline 仓储：timelines / acts / branches；血统用递归 CTE（14-store.md §4.10）。"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from datetime import datetime

from fireside_kernel.clock import iso, parse_iso
from fireside_kernel.errors import NotFound
from fireside_timeline.domain.model import Act, Branch, Scene, Timeline

from fireside_store.repos.base import SqliteRepo, jdump, jload, placeholders

logger = logging.getLogger(__name__)

_LINEAGE_CTE = """
WITH RECURSIVE lineage(id, parent_act_id, depth) AS (
  SELECT id, parent_act_id, depth FROM acts WHERE id = ?
  UNION ALL
  SELECT a.id, a.parent_act_id, a.depth FROM acts a JOIN lineage l ON a.id = l.parent_act_id
)
"""


class SqliteTimelineRepository(SqliteRepo):
    def get(self, channel_id: str) -> Timeline | None:
        r = self.one("SELECT * FROM timelines WHERE channel_id = ?", (channel_id,))
        if not r:
            return None
        return Timeline(channel_id=r["channel_id"], canon_branch_id=r["canon_branch_id"], root_act_id=r["root_act_id"])

    def add(self, t: Timeline) -> None:
        self.exec(
            "INSERT INTO timelines(channel_id, canon_branch_id, root_act_id) VALUES (?,?,?)",
            (t.channel_id, t.canon_branch_id, t.root_act_id),
        )

    def save(self, t: Timeline) -> None:
        self.exec(
            "UPDATE timelines SET canon_branch_id=?, root_act_id=? WHERE channel_id=?",
            (t.canon_branch_id, t.root_act_id, t.channel_id),
        )


def _act(r: sqlite3.Row) -> Act:
    scene = jload(r["scene_json"])
    return Act(
        id=r["id"],
        channel_id=r["channel_id"],
        parent_act_id=r["parent_act_id"],
        depth=r["depth"],
        branch_id=r["branch_id"],
        status=r["status"],
        title=r["title"],
        scene=Scene(**scene) if scene else None,
        created_at=parse_iso(r["created_at"]),
        committed_at=parse_iso(r["committed_at"]),  # type: ignore[arg-type]
    )


def _scene_json(s: Scene | None) -> str | None:
    if s is None:
        return None
    return jdump({"time": s.time, "place": s.place, "setting": s.setting})


class SqliteActRepository(SqliteRepo):
    def get(self, act_id: str) -> Act | None:
        r = self.one("SELECT * FROM acts WHERE id = ?", (act_id,))
        return _act(r) if r else None

    def by_ids(self, act_ids: Iterable[str]) -> list[Act]:
        ids = list(dict.fromkeys(act_ids))
        if not ids:
            return []
        return [_act(r) for r in self.all(f"SELECT * FROM acts WHERE id IN ({placeholders(len(ids))})", ids)]  # noqa: S608

    def add(self, act: Act) -> None:
        self.exec(
            "INSERT INTO acts(id, channel_id, parent_act_id, depth, branch_id, status, title, scene_json, created_at,"
            " committed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                act.id,
                act.channel_id,
                act.parent_act_id,
                act.depth,
                act.branch_id,
                act.status,
                act.title,
                _scene_json(act.scene),
                iso(act.created_at),
                iso(act.committed_at),
            ),
        )

    def update_draft_meta(self, act_id: str, *, title: str | None, scene: Scene | None) -> Act:
        self.exec(
            "UPDATE acts SET title=?, scene_json=? WHERE id=? AND status='draft'", (title, _scene_json(scene), act_id)
        )
        a = self.get(act_id)
        if a is None:
            raise NotFound("act", act_id)
        return a

    def mark_committed(self, act_id: str, at: datetime) -> bool:
        cur = self.exec(
            "UPDATE acts SET status='committed', committed_at=? WHERE id=? AND status='draft'", (iso(at), act_id)
        )
        return cur.rowcount == 1

    def mark_discarded(self, act_id: str) -> bool:
        cur = self.exec("UPDATE acts SET status='discarded' WHERE id=? AND status='draft'", (act_id,))
        return cur.rowcount == 1

    def lineage(self, act_id: str) -> list[Act]:
        rows = self.all(
            _LINEAGE_CTE + "SELECT a.* FROM acts a JOIN lineage l ON l.id = a.id ORDER BY a.depth", (act_id,)
        )
        return [_act(r) for r in rows]

    def lineage_ids(self, act_id: str) -> list[str]:
        if not act_id:
            return []
        return [r[0] for r in self.all(_LINEAGE_CTE + "SELECT id FROM lineage ORDER BY depth", (act_id,))]

    def depth_of(self, act_ids: Iterable[str]) -> dict[str, int]:
        ids = [a for a in dict.fromkeys(act_ids) if a]
        if not ids:
            return {}
        rows = self.all(f"SELECT id, depth FROM acts WHERE id IN ({placeholders(len(ids))})", ids)  # noqa: S608
        return {r[0]: r[1] for r in rows}

    def status_of(self, act_id: str) -> str | None:
        r = self.one("SELECT status FROM acts WHERE id=?", (act_id,))
        return r[0] if r else None

    def subtree(self, act_id: str) -> list[Act]:
        rows = self.all(
            """WITH RECURSIVE sub(id) AS (
                 SELECT id FROM acts WHERE parent_act_id = ? AND status != 'discarded'
                 UNION ALL
                 SELECT a.id FROM acts a JOIN sub s ON a.parent_act_id = s.id WHERE a.status != 'discarded')
               SELECT a.* FROM acts a JOIN sub s ON s.id = a.id ORDER BY a.depth, a.id""",
            (act_id,),
        )
        return [_act(r) for r in rows]

    def children(self, act_id: str) -> list[Act]:
        return [
            _act(r) for r in self.all("SELECT * FROM acts WHERE parent_act_id=? AND status!='discarded'", (act_id,))
        ]

    def by_channel(self, channel_id: str, *, include_discarded: bool = False) -> list[Act]:
        sql = "SELECT * FROM acts WHERE channel_id = ?"
        if not include_discarded:
            sql += " AND status != 'discarded'"
        return [_act(r) for r in self.all(sql + " ORDER BY depth, id", (channel_id,))]

    def roots(self, channel_id: str) -> list[Act]:
        rows = self.all(
            "SELECT * FROM acts WHERE channel_id=? AND parent_act_id IS NULL AND status='committed' ORDER BY id",
            (channel_id,),
        )
        return [_act(r) for r in rows]

    def drafts(self) -> list[Act]:
        return [_act(r) for r in self.all("SELECT * FROM acts WHERE status='draft'")]


def _branch(r: sqlite3.Row) -> Branch:
    return Branch(
        id=r["id"],
        channel_id=r["channel_id"],
        name=r["name"],
        tip_act_id=r["tip_act_id"],
        forked_from_act_id=r["forked_from_act_id"],
        draft_act_id=r["draft_act_id"],
        status=r["status"],
        created_at=parse_iso(r["created_at"]),
        updated_at=parse_iso(r["updated_at"]),  # type: ignore[arg-type]
    )


class SqliteBranchRepository(SqliteRepo):
    def get(self, branch_id: str) -> Branch | None:
        r = self.one("SELECT * FROM branches WHERE id = ?", (branch_id,))
        return _branch(r) if r else None

    def add(self, b: Branch) -> None:
        self.exec(
            "INSERT INTO branches(id, channel_id, name, tip_act_id, forked_from_act_id, draft_act_id, status,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                b.id,
                b.channel_id,
                b.name,
                b.tip_act_id,
                b.forked_from_act_id,
                b.draft_act_id,
                b.status,
                iso(b.created_at),
                iso(b.updated_at),
            ),
        )

    def save(self, b: Branch) -> None:
        self.exec(
            "UPDATE branches SET name=?, status=?, updated_at=? WHERE id=?", (b.name, b.status, iso(b.updated_at), b.id)
        )

    def by_channel(self, channel_id: str) -> list[Branch]:
        return [
            _branch(r)
            for r in self.all("SELECT * FROM branches WHERE channel_id=? ORDER BY created_at, id", (channel_id,))
        ]

    def count_active(self, channel_id: str) -> int:
        r = self.one("SELECT COUNT(*) FROM branches WHERE channel_id=? AND status='active'", (channel_id,))
        return int(r[0]) if r else 0

    def set_draft(self, branch_id: str, act_id: str | None, *, expected: str | None) -> bool:
        cur = self.exec(
            "UPDATE branches SET draft_act_id=?, updated_at=? WHERE id=? AND draft_act_id IS ?",
            (act_id, self.now(), branch_id, expected),
        )
        return cur.rowcount == 1

    def advance_tip(self, branch_id: str, *, expected_tip: str | None, new_tip: str, expected_draft: str) -> bool:
        cur = self.exec(
            "UPDATE branches SET tip_act_id=?, draft_act_id=NULL, updated_at=?"
            " WHERE id=? AND tip_act_id IS ? AND draft_act_id = ?",
            (new_tip, self.now(), branch_id, expected_tip, expected_draft),
        )
        return cur.rowcount == 1

    def by_draft(self, act_id: str) -> Branch | None:
        r = self.one("SELECT * FROM branches WHERE draft_act_id = ?", (act_id,))
        return _branch(r) if r else None
