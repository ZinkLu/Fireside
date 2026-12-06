"""Resolve a principal and its seat in a game."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import VisibilityDenied
from fireside_kernel.repositories import TransactionScope

from fireside.access.errors import AuthRequired
from fireside.access.tokens import constant_time_eq, hash_token, parse_bearer
from fireside.models.access import Authenticated, Principal
from fireside.models.ids import GameId, new_principal_id
from fireside.models.play import Seat
from fireside.store.repos.access import PrincipalRepository, SessionRepository

if TYPE_CHECKING:
    from fireside.play.service.games import GameService

logger = logging.getLogger(__name__)


class ViewResolverService(BaseService):
    clock: Clock
    principals: PrincipalRepository
    sessions: SessionRepository
    game_service: GameService
    transaction: TransactionScope

    async def ensure_owner(self) -> Principal:
        """Create the local owner on first access."""
        p = await self.principals.get_owner()
        if p is not None:
            return p
        async with self.transaction():
            p = await self.principals.get_owner()
            if p is not None:
                return p
            p = Principal(id=new_principal_id(), kind="owner", display_name="", created_at=self.clock.now())
            await self.principals.add(p)
            logger.info("owner principal created id=%s", p.id)
            return p

    async def update_owner_profile(self, display_name: str | None, avatar_ref: str | None) -> None:
        owner = await self.ensure_owner()
        next_name = owner.display_name if display_name is None else display_name.strip()
        await self.principals.save(owner.model_copy(update={"display_name": next_name, "avatar_ref": avatar_ref}))

    async def authenticate(
        self, *, authorization: str | None, remote_is_loopback: bool, token: str | None
    ) -> Authenticated:
        """Resolve a local owner, verify the owner credential or match a guest session digest."""
        bearer = parse_bearer(authorization)
        if bearer is None:
            if remote_is_loopback and not token:
                return Authenticated(principal=await self.ensure_owner())
            logger.info("auth required: no bearer (loopback=%s, token configured=%s)", remote_is_loopback, bool(token))
            raise AuthRequired()
        if token and constant_time_eq(bearer, token):
            return Authenticated(principal=await self.ensure_owner())
        session = await self.sessions.get_by_token_hash(hash_token(bearer))
        if session is None or session.expires_at <= self.clock.now():
            logger.info("auth required: unknown or expired session")
            raise AuthRequired()
        p = await self.principals.get(session.principal_id)
        if p is None:
            logger.warning("session %s… points to missing principal %s", session.token_hash[:8], session.principal_id)
            raise AuthRequired()
        return Authenticated(principal=p, session=session)

    async def seat_for(self, principal: Principal, game_id: GameId) -> Seat | None:
        """Find the seat controlled by this principal. An unseated owner may observe."""
        await self.game_service.game(game_id)
        seat = await self.game_service.seat_of(game_id, principal.id)
        if seat is None and not principal.is_owner:
            logger.info("guest %s denied game %s", principal.id, game_id)
            raise VisibilityDenied("You cannot view this game", {"game_id": game_id})
        return seat
