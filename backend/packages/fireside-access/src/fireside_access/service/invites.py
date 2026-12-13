"""Issue single-use invitations. Store only credential digests."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError

from fireside_access.config import AccessConfig
from fireside_access.tokens import constant_time_eq, hash_token, new_token
from fireside_media.variants import image_view
from fireside_models.access import ClaimedSession, Invite, InvitePreview, Principal, Session
from fireside_models.ids import GameId, InviteId, MediaAssetId, PrincipalId, SeatId, new_invite_id, new_principal_id
from fireside_models.media import ImageView
from fireside_models.play import Occupant, OccupantKind
from fireside_store.repos.access import InviteRepository, PrincipalRepository, SessionRepository
from fireside_store.repos.games import GameRepository, SeatRepository
from fireside_store.repos.media import MediaAssetRepository

if TYPE_CHECKING:
    from fireside_play.service.games import GameService
    from fireside_play.service.table import TableService

logger = logging.getLogger(__name__)
_ZERO_DIGEST = "0" * 64


class InviteService(BaseService):
    """Manage invitations and guest sessions."""

    config: AccessConfig
    clock: Clock
    invites: InviteRepository
    principals: PrincipalRepository
    sessions: SessionRepository
    games: GameRepository
    seats: SeatRepository
    media_assets: MediaAssetRepository
    game_service: GameService
    table_service: TableService

    async def _lookup(self, token: str) -> Invite | None:
        h = hash_token(token or "")
        inv = await self.invites.get_by_token_hash(h)
        # Always perform constant-time comparison over equal-length 64-char hex digests.
        matched = constant_time_eq(inv.token_hash if inv is not None else _ZERO_DIGEST, h)
        return inv if inv is not None and matched else None

    async def preview(self, token: str) -> InvitePreview:
        """Return a read-only, spoiler-free preview of an invitation without consuming it."""
        inv = await self._lookup(token)
        if inv is None:
            raise NotFound("invite", None, "This invitation is unavailable")
        now = self.clock.now()
        if inv.claimed_by is not None:
            return InvitePreview(status="claimed", expires_at=inv.expires_at)
        if inv.expires_at <= now:
            return InvitePreview(status="expired", expires_at=inv.expires_at)
        game = await self.games.get(inv.game_id)
        if game is None:
            raise NotFound("invite", None, "This invitation is unavailable")
        seats = await self.seats.for_game(inv.game_id)
        seat = next((s for s in seats if s.id == inv.seat_id), None)
        if seat is None:
            raise NotFound("invite", None, "This invitation is unavailable")
        if seat.occupant.kind == "human" and seat.occupant.principal_id is not None:
            return InvitePreview(status="seat_occupied", expires_at=inv.expires_at)
        version = await self.game_service.version(game)
        entity = version.content.entity(seat.entity_id) if seat.entity_id is not None else None
        portrait: ImageView | None = None
        if entity is not None and entity.avatar_ref:
            asset = await self.media_assets.get(MediaAssetId(entity.avatar_ref))
            portrait = image_view(asset) if asset is not None else None
        gm = next((s for s in seats if s.role == "gm"), None)
        hosting_mode: OccupantKind = gm.occupant.kind if gm is not None else "ai"
        seated_count = sum(1 for s in seats if s.occupant.kind == "human" and s.occupant.principal_id is not None)
        return InvitePreview(
            status="valid",
            expires_at=inv.expires_at,
            game_title=game.title,
            module_title=version.content.title,
            seat_name=seat.name,
            seat_summary=seat.summary.strip(),
            seat_portrait=portrait,
            hosting_mode=hosting_mode,
            seated_count=seated_count,
        )

    async def create(
        self, game_id: GameId, seat_id: SeatId, expires_in: timedelta | None = None, *, base_url: str | None = None
    ) -> tuple[Invite, str]:
        """Return an invitation and its single-use URL. The expiry cannot exceed invite_max_days."""
        ttl = expires_in if expires_in is not None else timedelta(days=self.config.invite_default_days)
        if ttl <= timedelta(0) or ttl > timedelta(days=self.config.invite_max_days):
            raise ValidationError(
                f"Invitation lifetime must be at most {self.config.invite_max_days} days",
                {"expires_in_s": ttl.total_seconds()},
            )
        await self.game_service.seat(game_id, seat_id)
        # Invalidate unclaimed links when a seat receives a new invitation.
        await self.invites.delete_unclaimed_for_seat(game_id, seat_id)
        token = new_token()
        now = self.clock.now()
        inv = Invite(
            id=new_invite_id(),
            game_id=game_id,
            seat_id=seat_id,
            token_hash=hash_token(token),
            expires_at=now + ttl,
            created_at=now,
        )
        await self.invites.add(inv)
        url = f"{(base_url or self.config.public_base_url).rstrip('/')}/join/{token}"
        logger.info("invite created id=%s game=%s seat=%s expires=%s", inv.id, game_id, seat_id, inv.expires_at)
        return inv, url

    async def claim(self, token: str, display_name: str) -> ClaimedSession:
        """Claim an invitation once. Invalid, expired and consumed invitations share the same response."""
        inv = await self._lookup(token)
        now = self.clock.now()
        if inv is None or inv.claimed_by or inv.expires_at <= now:
            logger.info("invite claim rejected (missing/expired/claimed)")
            raise NotFound("invite", None, "This invitation is unavailable")
        seat = await self.game_service.seat(inv.game_id, inv.seat_id)
        if seat.occupant.kind == "human" and seat.occupant.principal_id is not None:
            # A previously issued invite cannot displace the current controller.
            logger.info("invite claim rejected (seat in use) invite=%s seat=%s", inv.id, inv.seat_id)
            raise PreconditionFailed(ErrorCode.E_SEAT_IN_USE, "This seat is already occupied")
        name = ((display_name or "").strip() or "Guest")[:40]
        p = Principal(id=new_principal_id(), kind="guest", display_name=name, created_at=now)
        await self.principals.add(p)
        if not await self.invites.mark_claimed(inv.id, p.id, now):
            logger.info("invite %s lost the claim race", inv.id)
            raise NotFound("invite", None, "This invitation is unavailable")
        occupant = Occupant(kind="human", principal_id=p.id, display_name=name)
        await self.table_service.assign(inv.game_id, inv.seat_id, occupant)
        plain = new_token()
        s = Session(
            token_hash=hash_token(plain),
            principal_id=p.id,
            game_id=inv.game_id,
            expires_at=now + timedelta(days=self.config.session_days),
            created_at=now,
        )
        await self.sessions.add(s)
        logger.info("invite claimed id=%s principal=%s seat=%s", inv.id, p.id, inv.seat_id)
        return ClaimedSession(session=s, principal=p, game_id=inv.game_id, seat_id=inv.seat_id, token=plain)

    async def revoke(self, invite_id: InviteId) -> None:
        """Revoke an unused invitation. Existing sessions retain their own lifetime."""
        if not await self.invites.delete(invite_id):
            raise NotFound("invite", invite_id)
        logger.info("invite revoked id=%s", invite_id)

    async def for_game(self, game_id: GameId) -> tuple[Invite, ...]:
        """List the game's invitations without exposing their credentials."""
        return tuple(await self.invites.for_game(game_id))

    async def revoke_sessions(self, principal_id: PrincipalId) -> int:
        """Invalidate this guest's sessions when control of the seat is withdrawn."""
        return await self.sessions.delete_for_principal(principal_id)

    async def purge_expired_sessions(self) -> int:
        n = await self.sessions.delete_expired(self.clock.now())
        logger.info("expired sessions purged n=%d", n)
        return n
