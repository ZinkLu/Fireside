"""Persistent access control records."""

from __future__ import annotations

import logging
from datetime import datetime

from fireside_access.domain.model import Invite, Principal, Session
from fireside_kernel.ids import GameId, InviteId, PrincipalId, SeatId
from sqlalchemy import delete, select, update

from fireside_store.entities.access import InviteEntity, PrincipalEntity, SessionEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


class SqlPrincipalRepository(BaseEntityRepository[PrincipalEntity]):
    async def get_owner(self) -> Principal | None:
        rows = await self._execute(select(PrincipalEntity).where(PrincipalEntity.kind == "owner").limit(1))
        e = rows.scalars().first()
        return e.to_domain() if e else None

    async def get(self, principal_id: PrincipalId) -> Principal | None:
        e = await self._get_entity(principal_id)
        return e.to_domain() if e else None

    async def add(self, p: Principal) -> None:
        await self._add_entity(PrincipalEntity.from_domain(p))
        logger.debug("principal added id=%s kind=%s", p.id, p.kind)

    async def save(self, p: Principal) -> None:
        await self._execute(
            update(PrincipalEntity)
            .where(PrincipalEntity.id == p.id)
            .values(display_name=p.display_name, avatar_ref=p.avatar_ref)
        )


class SqlSessionRepository(BaseEntityRepository[SessionEntity]):
    async def get_by_token_hash(self, h: str) -> Session | None:
        e = await self._get_entity(h)
        return e.to_domain() if e else None

    async def add(self, s: Session) -> None:
        await self._add_entity(SessionEntity.from_domain(s))
        logger.debug("session added principal=%s game=%s", s.principal_id, s.game_id)

    async def delete(self, token_hash: str) -> None:
        await self._delete_by_id(token_hash)

    async def delete_expired(self, now: datetime) -> int:
        n = _rowcount(await self._execute(delete(SessionEntity).where(SessionEntity.expires_at <= now)))
        if n:
            logger.info("deleted %d expired session(s)", n)
        return n

    async def delete_for_principal(self, principal_id: PrincipalId) -> int:
        n = _rowcount(await self._execute(delete(SessionEntity).where(SessionEntity.principal_id == principal_id)))
        if n:
            logger.info("revoked %d session(s) for principal=%s", n, principal_id)
        return n


class SqlInviteRepository(BaseEntityRepository[InviteEntity]):
    async def add(self, inv: Invite) -> None:
        await self._add_entity(InviteEntity.from_domain(inv))
        logger.debug("invite added id=%s game=%s seat=%s", inv.id, inv.game_id, inv.seat_id)

    async def get(self, invite_id: InviteId) -> Invite | None:
        e = await self._get_entity(invite_id)
        return e.to_domain() if e else None

    async def get_by_token_hash(self, h: str) -> Invite | None:
        rows = await self._execute(select(InviteEntity).where(InviteEntity.token_hash == h))
        e = rows.scalars().first()
        return e.to_domain() if e else None

    async def mark_claimed(self, invite_id: InviteId, by: PrincipalId, at: datetime) -> bool:
        """Consume an invitation only if it is still unclaimed."""
        result = await self._execute(
            update(InviteEntity)
            .where(InviteEntity.id == invite_id, InviteEntity.claimed_by.is_(None))
            .values(claimed_by=by, claimed_at=at)
        )
        ok = _rowcount(result) == 1
        logger.debug("invite mark_claimed id=%s by=%s ok=%s", invite_id, by, ok)
        return ok

    async def delete(self, invite_id: InviteId) -> bool:
        return await self._delete_by_id(invite_id) == 1

    async def for_game(self, game_id: GameId) -> list[Invite]:
        rows = await self._execute(
            select(InviteEntity).where(InviteEntity.game_id == game_id).order_by(InviteEntity.created_at)
        )
        return [e.to_domain() for e in rows.scalars()]

    async def delete_unclaimed_for_seat(self, game_id: GameId, seat_id: SeatId) -> int:
        """Revoke outstanding invitations for the specified seat."""
        result = await self._execute(
            delete(InviteEntity).where(
                InviteEntity.game_id == game_id,
                InviteEntity.seat_id == seat_id,
                InviteEntity.claimed_by.is_(None),
            )
        )
        return _rowcount(result)


__all__ = ["SqlInviteRepository", "SqlPrincipalRepository", "SqlSessionRepository"]
