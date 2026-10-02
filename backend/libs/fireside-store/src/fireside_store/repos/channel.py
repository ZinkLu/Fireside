"""channel 仓储：channels / seats / sub_channels / sub_channel_members / events / event_audience。"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Sequence

from fireside_channel.domain.model import (
    Author,
    Channel,
    ChannelSettings,
    Content,
    Event,
    Occupant,
    Seat,
    SubChannel,
)
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_kernel.clock import iso, parse_iso
from fireside_kernel.errors import NotFound
from fireside_kernel.triple import Triple
from fireside_world.domain.graph import StructuredEventRef

from fireside_store.codec import from_jsonable, to_jsonable
from fireside_store.repos.base import SqliteRepo, jdump, jload, placeholders

logger = logging.getLogger(__name__)

_LINEAGE_ORDER = "CASE e.act_id {cases} END"


class SqliteChannelRepository(SqliteRepo):
    def _row(self, r: sqlite3.Row) -> Channel:
        return Channel(
            id=r["id"],
            world_id=r["world_id"],
            title=r["title"],
            status=r["status"],
            permissions=from_jsonable(PermissionMatrix, jload(r["permissions_json"])),
            settings=from_jsonable(ChannelSettings, jload(r["settings_json"], {})),
            created_at=parse_iso(r["created_at"]),
            updated_at=parse_iso(r["updated_at"]),  # type: ignore[arg-type]
        )

    def get(self, channel_id: str) -> Channel | None:
        r = self.one("SELECT * FROM channels WHERE id=?", (channel_id,))
        return self._row(r) if r else None

    def add(self, c: Channel) -> None:
        self.exec(
            "INSERT INTO channels(id, world_id, title, status, permissions_json, settings_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                c.id,
                c.world_id,
                c.title,
                c.status,
                jdump(to_jsonable(c.permissions)),
                jdump(to_jsonable(c.settings)),
                iso(c.created_at),
                iso(c.updated_at),
            ),
        )

    def save(self, c: Channel) -> None:
        self.exec(
            "UPDATE channels SET title=?, status=?, permissions_json=?, settings_json=?, updated_at=? WHERE id=?",
            (
                c.title,
                c.status,
                jdump(to_jsonable(c.permissions)),
                jdump(to_jsonable(c.settings)),
                iso(c.updated_at),
                c.id,
            ),
        )

    def list(self, *, world_id: str | None = None, include_archived: bool = False) -> list[Channel]:
        sql = "SELECT * FROM channels WHERE 1=1"
        params: list[object] = []
        if world_id:
            sql += " AND world_id=?"
            params.append(world_id)
        if not include_archived:
            sql += " AND status != 'archived'"
        return [self._row(r) for r in self.all(sql + " ORDER BY updated_at DESC, id DESC", params)]

    def has_channels(self, world_id: str) -> bool:
        return self.one("SELECT 1 FROM channels WHERE world_id=? LIMIT 1", (world_id,)) is not None


def _seat(r: sqlite3.Row) -> Seat:
    occ = from_jsonable(Occupant, {**jload(r["occupant_json"], {}), "kind": r["occupant_kind"]})
    return Seat(
        id=r["id"],
        channel_id=r["channel_id"],
        role=r["role"],
        entity_id=r["entity_id"],
        occupant=occ,
        sort_order=r["sort_order"],
        created_at=parse_iso(r["created_at"]),  # type: ignore[arg-type]
    )


class SqliteSeatRepository(SqliteRepo):
    def get(self, seat_id: str) -> Seat | None:
        r = self.one("SELECT * FROM seats WHERE id=?", (seat_id,))
        return _seat(r) if r else None

    def add(self, s: Seat) -> None:
        self.exec(
            "INSERT INTO seats(id, channel_id, entity_id, role, occupant_kind, occupant_json, sort_order, created_at,"
            " updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                s.id,
                s.channel_id,
                s.entity_id,
                s.role,
                s.occupant.kind,
                jdump(to_jsonable(s.occupant)),
                s.sort_order,
                iso(s.created_at),
                self.now(),
            ),
        )

    def save(self, s: Seat) -> None:
        self.exec(
            "UPDATE seats SET occupant_kind=?, occupant_json=?, sort_order=?, updated_at=? WHERE id=?",
            (s.occupant.kind, jdump(to_jsonable(s.occupant)), s.sort_order, self.now(), s.id),
        )

    def delete(self, seat_id: str) -> None:
        self.exec("DELETE FROM seats WHERE id=?", (seat_id,))

    def by_channel(self, channel_id: str) -> list[Seat]:
        return [
            _seat(r) for r in self.all("SELECT * FROM seats WHERE channel_id=? ORDER BY sort_order, id", (channel_id,))
        ]

    def by_ids(self, seat_ids: Iterable[str]) -> list[Seat]:
        ids = list(dict.fromkeys(seat_ids))
        if not ids:
            return []
        return [_seat(r) for r in self.all(f"SELECT * FROM seats WHERE id IN ({placeholders(len(ids))})", ids)]  # noqa: S608

    def driver_seat(self, channel_id: str) -> Seat:
        r = self.one("SELECT * FROM seats WHERE channel_id=? AND role='driver'", (channel_id,))
        if r is None:
            raise NotFound("seat", f"driver of {channel_id}")
        return _seat(r)

    def by_entity(self, channel_id: str, entity_id: str) -> Seat | None:
        r = self.one("SELECT * FROM seats WHERE channel_id=? AND entity_id=?", (channel_id, entity_id))
        return _seat(r) if r else None

    def usage_count(self, seat_id: str) -> int:
        r = self.one(
            "SELECT (SELECT COUNT(*) FROM events WHERE author_seat_id=?) + (SELECT COUNT(*) FROM event_audience WHERE seat_id=?)",
            (seat_id, seat_id),
        )
        return int(r[0]) if r else 0


class SqliteSubChannelRepository(SqliteRepo):
    def _rows(self, rows: list[sqlite3.Row]) -> list[SubChannel]:
        out = []
        for r in rows:
            members = tuple(
                x[0]
                for x in self.all(
                    "SELECT seat_id FROM sub_channel_members WHERE sub_channel_id=? ORDER BY seat_id", (r["id"],)
                )
            )
            out.append(
                SubChannel(
                    id=r["id"],
                    channel_id=r["channel_id"],
                    act_id=r["act_id"],
                    kind=r["kind"],
                    member_seat_ids=members,
                    status=r["status"],
                    opened_by=r["opened_by"],
                    cue_level=r["cue_level"],
                    place_hint=r["place_hint"],
                    summary_event_id=r["summary_event_id"],
                    run_id=r["run_id"],
                    created_at=parse_iso(r["created_at"]),
                    closed_at=parse_iso(r["closed_at"]),  # type: ignore[arg-type]
                )
            )
        return out

    def get(self, sub_id: str) -> SubChannel | None:
        out = self._rows(self.all("SELECT * FROM sub_channels WHERE id=?", (sub_id,)))
        return out[0] if out else None

    def add(self, s: SubChannel) -> None:
        self.exec(
            "INSERT INTO sub_channels(id, channel_id, act_id, kind, status, opened_by, cue_level, place_hint,"
            " summary_event_id, run_id, created_at, closed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                s.id,
                s.channel_id,
                s.act_id,
                s.kind,
                s.status,
                s.opened_by,
                s.cue_level,
                s.place_hint,
                s.summary_event_id,
                s.run_id,
                iso(s.created_at),
                iso(s.closed_at),
            ),
        )
        for m in s.member_seat_ids:
            self.exec("INSERT INTO sub_channel_members(sub_channel_id, seat_id) VALUES (?,?)", (s.id, m))

    def save(self, s: SubChannel) -> None:
        self.exec(
            "UPDATE sub_channels SET status=?, summary_event_id=?, closed_at=? WHERE id=?",
            (s.status, s.summary_event_id, iso(s.closed_at), s.id),
        )

    def by_act(self, act_id: str, *, status: str | None = None) -> list[SubChannel]:
        sql = "SELECT * FROM sub_channels WHERE act_id=?"
        params: list[object] = [act_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        return self._rows(self.all(sql + " ORDER BY created_at, id", params))

    def by_acts(self, act_ids: Sequence[str]) -> list[SubChannel]:
        if not act_ids:
            return []
        return self._rows(
            self.all(f"SELECT * FROM sub_channels WHERE act_id IN ({placeholders(len(act_ids))})", list(act_ids))  # noqa: S608
        )

    def delete_by_act(self, act_id: str) -> None:
        self.exec("DELETE FROM sub_channels WHERE act_id=?", (act_id,))

    def delete_empty_for_run(self, act_id: str, run_id: str) -> int:
        cur = self.exec(
            "DELETE FROM sub_channels WHERE act_id=? AND run_id=?"
            " AND NOT EXISTS (SELECT 1 FROM events e WHERE e.sub_channel_id = sub_channels.id)",
            (act_id, run_id),
        )
        return cur.rowcount


_EVENT_SELECT = "SELECT e.*, s.kind AS sub_kind FROM events e LEFT JOIN sub_channels s ON s.id = e.sub_channel_id"


def _event(r: sqlite3.Row) -> Event:
    author = Author(kind=r["author_kind"], seat_id=r["author_seat_id"])
    structured = Triple.from_dict(jload(r["structured_json"]))
    return Event(
        id=r["id"],
        channel_id=r["channel_id"],
        sub_channel_id=r["sub_channel_id"],
        act_id=r["act_id"],
        seq=r["seq"],
        kind=r["kind"],
        author=author,
        content=Content(text=r["text"], structured=structured),
        audience_seat_ids=tuple(jload(r["audience_json"], [])),
        run_id=r["run_id"],
        created_at=parse_iso(r["created_at"]),
        sub_channel_kind=r["sub_kind"],  # type: ignore[arg-type]
    )


def _order_case(act_ids: Sequence[str]) -> tuple[str, list[str]]:
    cases = " ".join("WHEN ? THEN %d" % i for i in range(len(act_ids)))  # noqa: UP031
    return f"CASE e.act_id {cases} ELSE {len(act_ids)} END", list(act_ids)


class SqliteEventRepository(SqliteRepo):
    def next_seq(self, act_id: str) -> int:
        r = self.one("SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE act_id=?", (act_id,))
        return int(r[0])

    def max_seq(self, act_id: str) -> int:
        r = self.one("SELECT COALESCE(MAX(seq), 0) FROM events WHERE act_id=?", (act_id,))
        return int(r[0])

    def add(self, e: Event) -> None:
        self.exec(
            "INSERT INTO events(id, channel_id, sub_channel_id, act_id, seq, kind, author_kind, author_seat_id, text,"
            " structured_json, audience_json, run_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                e.id,
                e.channel_id,
                e.sub_channel_id,
                e.act_id,
                e.seq,
                e.kind,
                e.author.kind,
                e.author.seat_id if e.author.kind == "seat" else None,
                e.content.text,
                jdump(e.content.structured.to_dict()) if e.content.structured else None,
                jdump(list(e.audience_seat_ids)),
                e.run_id,
                iso(e.created_at),
            ),
        )

    def get(self, event_id: str) -> Event | None:
        r = self.one(_EVENT_SELECT + " WHERE e.id=?", (event_id,))
        return _event(r) if r else None

    def get_many(self, event_ids: Iterable[str]) -> list[Event]:
        ids = list(dict.fromkeys(event_ids))
        if not ids:
            return []
        rows = self.all(_EVENT_SELECT + f" WHERE e.id IN ({placeholders(len(ids))}) ORDER BY e.seq", ids)  # noqa: S608
        return [_event(r) for r in rows]

    def by_acts(self, act_ids: Sequence[str]) -> list[Event]:
        if not act_ids:
            return []
        order, params = _order_case(act_ids)
        rows = self.all(
            _EVENT_SELECT + f" WHERE e.act_id IN ({placeholders(len(act_ids))}) ORDER BY {order}, e.seq",  # noqa: S608
            [*act_ids, *params],
        )
        return [_event(r) for r in rows]

    def visible(self, seat_id: str, act_ids: Sequence[str], upto: tuple[str, int] | None) -> list[Event]:
        if not act_ids:
            return []
        order, params = _order_case(act_ids)
        sql = (
            _EVENT_SELECT + " JOIN event_audience ea ON ea.event_id = e.id AND ea.seat_id = ?"
            f" WHERE e.act_id IN ({placeholders(len(act_ids))})"
        )
        p: list[object] = [seat_id, *act_ids]
        if upto is not None:
            sql += " AND (e.act_id <> ? OR e.seq <= ?)"
            p += [upto[0], upto[1]]
        sql += f" ORDER BY {order}, e.seq"
        return [_event(r) for r in self.all(sql, [*p, *params])]

    def by_sub_channel(self, sub_id: str) -> list[Event]:
        return [_event(r) for r in self.all(_EVENT_SELECT + " WHERE e.sub_channel_id=? ORDER BY e.seq", (sub_id,))]

    def by_run(self, run_id: str) -> list[Event]:
        return [_event(r) for r in self.all(_EVENT_SELECT + " WHERE e.run_id=? ORDER BY e.seq", (run_id,))]

    def delete_from_seq(self, act_id: str, from_seq: int) -> list[str]:
        ids = [r[0] for r in self.all("SELECT id FROM events WHERE act_id=? AND seq>=?", (act_id, from_seq))]
        self.exec("DELETE FROM events WHERE act_id=? AND seq>=?", (act_id, from_seq))
        return ids

    def delete_seq_range(self, act_id: str, first_seq: int, last_seq: int) -> int:
        cur = self.exec("DELETE FROM events WHERE act_id=? AND seq BETWEEN ? AND ?", (act_id, first_seq, last_seq))
        return cur.rowcount

    def delete_by_run(self, act_id: str, run_id: str) -> list[str]:
        ids = [r[0] for r in self.all("SELECT id FROM events WHERE act_id=? AND run_id=?", (act_id, run_id))]
        self.exec("DELETE FROM events WHERE act_id=? AND run_id=?", (act_id, run_id))
        return ids

    def delete_by_act(self, act_id: str) -> None:
        self.exec("DELETE FROM events WHERE act_id=?", (act_id,))

    def requests(self, act_id: str) -> list[Event]:
        return [
            _event(r)
            for r in self.all(_EVENT_SELECT + " WHERE e.act_id=? AND e.kind='request' ORDER BY e.seq", (act_id,))
        ]

    def count_for_act(self, act_id: str) -> int:
        r = self.one("SELECT COUNT(*) FROM events WHERE act_id=?", (act_id,))
        return int(r[0]) if r else 0

    def structured_events(self, act_ids: Sequence[str], as_seat: str | None = None) -> list[StructuredEventRef]:
        events = self.visible(as_seat, act_ids, None) if as_seat else self.by_acts(act_ids)
        return [
            StructuredEventRef(event_id=e.id, act_id=e.act_id, seq=e.seq, triple=e.content.structured)
            for e in events
            if e.content.structured is not None
        ]

    def search(self, act_ids: Sequence[str], q: str, limit: int = 50) -> list[Event]:
        if not act_ids or not q.strip():
            return []
        rows = self.all(
            _EVENT_SELECT + f" WHERE e.act_id IN ({placeholders(len(act_ids))}) AND e.text LIKE ? LIMIT ?",  # noqa: S608
            [*act_ids, f"%{q.strip()}%", limit],
        )
        return [_event(r) for r in rows]
