"""你是谁、坐在哪个席位看（13-access.md §4.1）。"""

from __future__ import annotations

import logging

from fireside_channel.domain.ports import SeatRepository
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import NotFound, ValidationError, VisibilityDenied
from fireside_kernel.ids import ChannelId, SeatId, new_principal_id

from fireside_access.application.tokens import constant_time_eq, hash_token, parse_bearer
from fireside_access.domain.model import Authenticated, AuthRequired, Principal, Session, ViewContext, ViewKind
from fireside_access.domain.ports import PrincipalRepository, SessionRepository

logger = logging.getLogger(__name__)


class ViewResolverService(BaseService):
    """你是谁、坐在哪个席位看。"""

    clock: Clock
    principals: PrincipalRepository
    seats: SeatRepository
    sessions: SessionRepository

    async def ensure_owner(self) -> Principal:
        """单机缺省的隐含拥有者；首次调用时创建。"""
        p = await self.principals.get_owner()
        if p is not None:
            return p
        p = Principal(id=new_principal_id(), kind="owner", display_name="拥有者", created_at=self.clock.now())
        await self.principals.add(p)
        logger.info("owner principal created id=%s", p.id)
        return p

    async def authenticate(
        self, *, authorization: str | None, remote_is_loopback: bool, token: str | None
    ) -> Authenticated:
        """回环且未配置口令 → owner；Bearer == 口令（常量时间）→ owner；

        否则按会话哈希找客人；都不是 → E_AUTH_REQUIRED。
        """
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

    async def resolve_view(
        self,
        *,
        principal: Principal,
        as_seat: SeatId | None,
        channel_id: ChannelId | None,
        session: Session | None = None,
    ) -> ViewContext:
        """owner：无 as_seat → 作者视图；有 → 校验席位属于该剧本（否则 E_NOT_FOUND）、非驱动席（E_VALIDATION）。

        guest：忽略 as_seat，强制绑定席位；剧本不匹配 / 席位已不归此人 → E_VISIBILITY_DENIED。
        """
        if principal.kind == "guest":
            sess = session or await self.sessions.latest_for_principal(principal.id)
            bound = sess.bound_seat_id if sess else None
            if as_seat and as_seat != bound:
                logger.debug("guest %s requested as_seat=%s; ignored (bound=%s)", principal.id, as_seat, bound)
            if not bound:
                raise VisibilityDenied("这个身份没有可用的席位")
            seat = await self.seats.get(bound)
            if seat is None:
                raise NotFound("seat", bound)
            if channel_id and seat.channel_id != channel_id:
                raise VisibilityDenied("这部剧本不在你的视角里", {"channel_id": channel_id})
            occ = seat.occupant
            if occ.kind != "human" or occ.principal_id != principal.id:
                raise VisibilityDenied("这个席位已经不由你来坐了", {"seat_id": seat.id})
            return ViewContext(
                principal=principal,
                channel_id=seat.channel_id,
                view=ViewKind.seat,
                effective_seat_id=seat.id,
                entity_id=seat.entity_id,
                is_guest=True,
            )
        if not as_seat:
            return ViewContext(principal=principal, channel_id=channel_id, view=ViewKind.author)
        seat = await self.seats.get(as_seat)
        if seat is None or (channel_id is not None and seat.channel_id != channel_id):
            raise NotFound("seat", as_seat)
        if seat.role == "driver":
            raise ValidationError("驱动席不是角色视角", {"seat_id": as_seat})
        logger.debug("owner view as seat=%s channel=%s", seat.id, seat.channel_id)
        return ViewContext(
            principal=principal,
            channel_id=seat.channel_id,
            view=ViewKind.seat,
            effective_seat_id=seat.id,
            entity_id=seat.entity_id,
            is_guest=False,
        )
