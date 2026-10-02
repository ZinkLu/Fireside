"""access 仓储：principals / sessions / invites（核心表完整列）。"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime

from fireside_access.domain.model import Invite, Principal, Session
from fireside_kernel.clock import iso, parse_iso

from fireside_store.repos.base import SqliteRepo

logger = logging.getLogger(__name__)


def _principal(r: sqlite3.Row) -> Principal:
    return Principal(
        id=r["id"],
        kind=r["kind"],
        display_name=r["display_name"],
        avatar_ref=r["avatar_ref"],
        created_at=parse_iso(r["created_at"]),
    )  # type: ignore[arg-type]


def _session(r: sqlite3.Row) -> Session:
    return Session(
        token_hash=r["token_hash"],
        principal_id=r["principal_id"],
        bound_seat_id=r["bound_seat_id"],
        expires_at=parse_iso(r["expires_at"]),
        created_at=parse_iso(r["created_at"]),
    )  # type: ignore[arg-type]


def _invite(r: sqlite3.Row) -> Invite:
    return Invite(
        id=r["id"],
        channel_id=r["channel_id"],
        seat_id=r["seat_id"],
        token_hash=r["token_hash"],
        expires_at=parse_iso(r["expires_at"]),
        claimed_by=r["claimed_by"],  # type: ignore[arg-type]
        claimed_at=parse_iso(r["claimed_at"]),
        created_at=parse_iso(r["created_at"]),
    )  # type: ignore[arg-type]


class SqlitePrincipalRepository(SqliteRepo):
    def get_owner(self) -> Principal | None:
        r = self.one("SELECT * FROM principals WHERE kind='owner' LIMIT 1")
        return _principal(r) if r else None

    def get(self, principal_id: str) -> Principal | None:
        r = self.one("SELECT * FROM principals WHERE id=?", (principal_id,))
        return _principal(r) if r else None

    def add(self, p: Principal) -> None:
        self.exec(
            "INSERT INTO principals(id, kind, display_name, avatar_ref, created_at) VALUES (?,?,?,?,?)",
            (p.id, p.kind, p.display_name, p.avatar_ref, iso(p.created_at)),
        )

    def save(self, p: Principal) -> None:
        self.exec("UPDATE principals SET display_name=?, avatar_ref=? WHERE id=?", (p.display_name, p.avatar_ref, p.id))


class SqliteSessionRepository(SqliteRepo):
    def get_by_token_hash(self, h: str) -> Session | None:
        r = self.one("SELECT * FROM sessions WHERE token_hash=?", (h,))
        return _session(r) if r else None

    def add(self, s: Session) -> None:
        self.exec(
            "INSERT INTO sessions(token_hash, principal_id, bound_seat_id, expires_at, created_at) VALUES (?,?,?,?,?)",
            (s.token_hash, s.principal_id, s.bound_seat_id, iso(s.expires_at), iso(s.created_at)),
        )

    def delete(self, token_hash: str) -> None:
        self.exec("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def delete_expired(self, now: datetime) -> int:
        cur = self.exec("DELETE FROM sessions WHERE expires_at <= ?", (iso(now),))
        if cur.rowcount:
            logger.info("deleted %d expired session(s)", cur.rowcount)
        return cur.rowcount

    def latest_for_principal(self, principal_id: str) -> Session | None:
        r = self.one("SELECT * FROM sessions WHERE principal_id=? ORDER BY created_at DESC LIMIT 1", (principal_id,))
        return _session(r) if r else None


class SqliteInviteRepository(SqliteRepo):
    def add(self, inv: Invite) -> None:
        self.exec(
            "INSERT INTO invites(id, channel_id, seat_id, token_hash, expires_at, claimed_by, claimed_at, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                inv.id,
                inv.channel_id,
                inv.seat_id,
                inv.token_hash,
                iso(inv.expires_at),
                inv.claimed_by,
                iso(inv.claimed_at),
                iso(inv.created_at),
            ),
        )

    def get(self, invite_id: str) -> Invite | None:
        r = self.one("SELECT * FROM invites WHERE id=?", (invite_id,))
        return _invite(r) if r else None

    def get_by_token_hash(self, h: str) -> Invite | None:
        r = self.one("SELECT * FROM invites WHERE token_hash=?", (h,))
        return _invite(r) if r else None

    def mark_claimed(self, invite_id: str, by: str, at: datetime) -> bool:
        cur = self.exec(
            "UPDATE invites SET claimed_by=?, claimed_at=? WHERE id=? AND claimed_by IS NULL", (by, iso(at), invite_id)
        )
        return cur.rowcount == 1

    def delete(self, invite_id: str) -> bool:
        cur = self.exec("DELETE FROM invites WHERE id=?", (invite_id,))
        return cur.rowcount == 1

    def list_for_channel(self, channel_id: str) -> list[Invite]:
        return [
            _invite(r)
            for r in self.all("SELECT * FROM invites WHERE channel_id=? ORDER BY created_at, id", (channel_id,))
        ]
