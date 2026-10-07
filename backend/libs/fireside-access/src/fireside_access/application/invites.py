"""邀请与客人会话（13-access.md §4.6，P2）。token 只存 sha256；明文只出现一次。"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

from fireside_channel.domain.model import Occupant
from fireside_channel.domain.ports import SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ChannelId, InviteId, SeatId, new_invite_id, new_principal_id

from fireside_access.application.tokens import constant_time_eq, hash_token, new_token
from fireside_access.config import AccessConfig
from fireside_access.domain.model import ClaimedSession, Invite, Principal, Session
from fireside_access.domain.ports import InviteRepository, PrincipalRepository, SessionRepository

if TYPE_CHECKING:
    from fireside_channel.application.channels import ChannelService

logger = logging.getLogger(__name__)


class InviteService(BaseService):
    """邀请的创建 / 认领 / 撤销与过期会话清理。"""

    config: AccessConfig
    clock: Clock
    invites: InviteRepository
    principals: PrincipalRepository
    sessions: SessionRepository
    seats: SeatRepository
    channel_service: ChannelService

    async def create(
        self, channel_id: ChannelId, seat_id: SeatId, expires_in: timedelta | None = None
    ) -> tuple[Invite, str]:
        """返回 (邀请, 一次性链接)。席位必须是本剧本的角色席；有效期 ≤ ``invite_max_days``。"""
        ttl = expires_in if expires_in is not None else timedelta(days=self.config.invite_default_days)
        if ttl <= timedelta(0) or ttl > timedelta(days=self.config.invite_max_days):
            raise ValidationError(
                f"邀请的有效期应在 {self.config.invite_max_days} 天以内", {"expires_in_s": ttl.total_seconds()}
            )
        seat = await self.seats.get(seat_id)
        if seat is None or seat.channel_id != channel_id:
            raise NotFound("seat", seat_id)
        if seat.role != "character":
            raise ValidationError("只能邀请人来坐角色席位", {"seat_id": seat_id})
        token = new_token()
        now = self.clock.now()
        inv = Invite(
            id=new_invite_id(),
            channel_id=channel_id,
            seat_id=seat_id,
            token_hash=hash_token(token),
            expires_at=now + ttl,
            created_at=now,
        )
        await self.invites.add(inv)
        url = f"{self.config.public_base_url.rstrip('/')}/join/{token}"
        logger.info("invite created id=%s channel=%s seat=%s expires=%s", inv.id, channel_id, seat_id, inv.expires_at)
        return inv, url

    async def claim(self, token: str, display_name: str) -> ClaimedSession:
        """一个邀请只能被 claim 一次；不存在 / 过期 / 已用一律 E_NOT_FOUND（防枚举）。"""
        h = hash_token(token or "")
        inv = await self.invites.get_by_token_hash(h)
        now = self.clock.now()
        if inv is None or not constant_time_eq(inv.token_hash, h) or inv.claimed_by or inv.expires_at <= now:
            logger.info("invite claim rejected (missing/expired/claimed)")
            raise NotFound("invite", None, "这个邀请不可用")
        name = (display_name or "").strip() or "客人"
        p = Principal(id=new_principal_id(), kind="guest", display_name=name[:40], created_at=now)
        await self.principals.add(p)
        if not await self.invites.mark_claimed(inv.id, p.id, now):
            logger.info("invite %s lost the claim race", inv.id)
            raise NotFound("invite", None, "这个邀请不可用")
        await self.channel_service.change_occupant(inv.seat_id, Occupant(kind="human", principal_id=p.id))
        plain = new_token()
        s = Session(
            token_hash=hash_token(plain),
            principal_id=p.id,
            bound_seat_id=inv.seat_id,
            expires_at=now + timedelta(days=self.config.session_days),
            created_at=now,
        )
        await self.sessions.add(s)
        logger.info("invite claimed id=%s principal=%s seat=%s", inv.id, p.id, inv.seat_id)
        return ClaimedSession(session=s, principal=p, token=plain)

    async def revoke(self, invite_id: InviteId) -> None:
        """删除邀请；不影响已建立的会话（踢人 = 把席位改回 Agent）。"""
        if not await self.invites.delete(invite_id):
            raise NotFound("invite", invite_id)
        logger.info("invite revoked id=%s", invite_id)

    async def purge_expired_sessions(self) -> int:
        n = await self.sessions.delete_expired(self.clock.now())
        logger.info("expired sessions purged n=%d", n)
        return n
