"""Request-scoped service and principal dependencies."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import Depends, Request
from fireside_kernel.errors import VisibilityDenied
from fireside_kernel.net import is_loopback_name

from fireside.access.errors import AuthRequired
from fireside.models.ids import GameId
from fireside.store.orm.transaction import transaction_scope
from fireside.store.repositories import Repositories

if TYPE_CHECKING:
    from fireside.access.service.invites import InviteService
    from fireside.access.service.resolve_view import ViewResolverService
    from fireside.agents.service.templates import AgentTemplateService
    from fireside.agents.service.traces import AgentTraceService
    from fireside.authoring.service.authoring import AuthoringService
    from fireside.media.service.assets import MediaAssetService
    from fireside.media.service.gc import MediaGcService
    from fireside.media.service.images import MediaImageService
    from fireside.models.access import Authenticated, Principal
    from fireside.models.play import Seat
    from fireside.module.service.modules import ModuleService
    from fireside.module.service.packages import ModulePackageService
    from fireside.play.service.games import GameService
    from fireside.play.service.rule_tools import RuleToolService
    from fireside.play.service.table import TableService
    from fireside.samples.service.installs import SampleService
    from fireside.server.container import ServerContainer
    from fireside.world.collab import DocumentCollab
    from fireside.world.service.entities import EntityService
    from fireside.world.service.markdown_import import MarkdownImportService
    from fireside.world.service.worlds import WorldService

logger = logging.getLogger(__name__)


def get_container(request: Request) -> ServerContainer:
    return request.app.state.container


class AuthRateLimited(AuthRequired):
    """Authentication throttling with a retry interval."""

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(
            f"Too many attempts. Retry in {retry_after_s} seconds",
            {"reason": "rate_limited", "retry_after_s": retry_after_s},
        )
        self.retry_after_s = retry_after_s


def _is_local_peer(host: str) -> bool:
    return is_loopback_name(host) or host == "testclient"


def _limit_key(host: str, forwarded_for: str | None) -> str:
    """Determine the source address used for throttling."""
    if forwarded_for and _is_local_peer(host):
        last = forwarded_for.rsplit(",", 1)[-1].strip()
        if last:
            return last
    return host or "unknown"


def request_limit_key(request: Request) -> str:
    """Determine the source address used for per-client rate limiting."""
    host = request.client.host if request.client else ""
    return _limit_key(host, request.headers.get("x-forwarded-for"))


async def authenticate(
    c: ServerContainer,
    *,
    authorization: str | None,
    host: str,
    proxied: bool = False,
    forwarded_for: str | None = None,
) -> Authenticated:
    """Validate a request credential and resolve its principal."""
    from fireside.access.service.resolve_view import ViewResolverService

    loopback = _is_local_peer(host) and not proxied
    resolver = await c.load(ViewResolverService)
    token = c.config.access.token or c.config.server.token
    if not authorization:
        return await resolver.authenticate(authorization=None, remote_is_loopback=loopback, token=token)
    key = _limit_key(host, forwarded_for)
    wait = c.auth_limiter.retry_after(key, authorization)
    if wait is not None:
        logger.warning("auth rate limited source=%s retry_after=%ss", key, wait)
        raise AuthRateLimited(wait)
    try:
        return await resolver.authenticate(authorization=authorization, remote_is_loopback=loopback, token=token)
    except AuthRequired:
        c.auth_limiter.record(key, authorization)
        raise


def current_principal(request: Request) -> Principal:
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None:
        raise AuthRequired("Sign in first")
    return principal


def owner_only(principal: Principal = Depends(current_principal)) -> Principal:
    """Require the owner principal."""
    if not principal.is_owner:
        raise VisibilityDenied("Only the owner can view this resource")
    return principal


async def seat_of(c: ServerContainer, principal: Principal, game_id: GameId) -> Seat | None:
    from fireside.access.service.resolve_view import ViewResolverService

    return await (await c.load(ViewResolverService)).seat_for(principal, game_id)


@asynccontextmanager
async def write(c: ServerContainer) -> AsyncGenerator[Repositories, None]:
    """Open a short write transaction."""
    async with transaction_scope():
        yield c.repos


@asynccontextmanager
async def read(c: ServerContainer) -> AsyncGenerator[Repositories, None]:
    """Scope database reads to the request."""
    yield c.repos


async def document_collab(c: ServerContainer = Depends(get_container)) -> DocumentCollab:
    """The live document rooms. Flush them before a transaction that reads or freezes document bodies."""
    from fireside.world.collab import DocumentCollab

    return await c.resolve(DocumentCollab)


async def world_service(c: ServerContainer = Depends(get_container)) -> WorldService:
    from fireside.world.service.worlds import WorldService

    return await c.load(WorldService)


async def module_service(c: ServerContainer = Depends(get_container)) -> ModuleService:
    from fireside.module.service.modules import ModuleService

    return await c.load(ModuleService)


async def module_package_service(c: ServerContainer = Depends(get_container)) -> ModulePackageService:
    from fireside.module.service.packages import ModulePackageService

    return await c.load(ModulePackageService)


async def entity_service(c: ServerContainer = Depends(get_container)) -> EntityService:
    from fireside.world.service.entities import EntityService

    return await c.load(EntityService)


async def markdown_import_service(c: ServerContainer = Depends(get_container)) -> MarkdownImportService:
    from fireside.world.service.markdown_import import MarkdownImportService

    return await c.load(MarkdownImportService)


async def invite_service(c: ServerContainer = Depends(get_container)) -> InviteService:
    from fireside.access.service.invites import InviteService

    return await c.load(InviteService)


async def view_resolver_service(c: ServerContainer = Depends(get_container)) -> ViewResolverService:
    from fireside.access.service.resolve_view import ViewResolverService

    return await c.load(ViewResolverService)


async def agent_template_service(c: ServerContainer = Depends(get_container)) -> AgentTemplateService:
    from fireside.agents.service.templates import AgentTemplateService

    return await c.load(AgentTemplateService)


async def agent_trace_service(c: ServerContainer = Depends(get_container)) -> AgentTraceService:
    from fireside.agents.service.traces import AgentTraceService

    return await c.load(AgentTraceService)


async def authoring_service(c: ServerContainer = Depends(get_container)) -> AuthoringService:
    from fireside.authoring.service.authoring import AuthoringService

    return await c.load(AuthoringService)


async def media_asset_service(c: ServerContainer = Depends(get_container)) -> MediaAssetService:
    from fireside.media.service.assets import MediaAssetService

    return await c.load(MediaAssetService)


async def media_gc_service(c: ServerContainer = Depends(get_container)) -> MediaGcService:
    from fireside.media.service.gc import MediaGcService

    return await c.load(MediaGcService)


async def media_image_service(c: ServerContainer = Depends(get_container)) -> MediaImageService:
    from fireside.media.service.images import MediaImageService

    return await c.load(MediaImageService)


async def game_service(c: ServerContainer = Depends(get_container)) -> GameService:
    from fireside.play.service.games import GameService

    return await c.load(GameService)


async def table_service(c: ServerContainer = Depends(get_container)) -> TableService:
    from fireside.play.service.table import TableService

    return await c.load(TableService)


async def rule_tool_service(c: ServerContainer = Depends(get_container)) -> RuleToolService:
    from fireside.play.service.rule_tools import RuleToolService

    return await c.load(RuleToolService)


async def sample_service(c: ServerContainer = Depends(get_container)) -> SampleService:
    from fireside.samples.service.installs import SampleService

    return await c.load(SampleService)
