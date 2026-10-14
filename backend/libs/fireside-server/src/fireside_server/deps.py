"""路由公共依赖：容器、视角（ViewContext）、事务助手。"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Depends, Query, Request
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, VisibilityDenied
from fireside_kernel.ids import ActId, ChannelId, EntityId, PrincipalId, SeatId
from fireside_store.orm.transaction import transaction_scope
from fireside_store.repositories import SqlRepositories

if TYPE_CHECKING:
    from fireside_access.application import AuthorizeService, InviteService, ViewResolverService
    from fireside_access.domain.model import Authenticated, Principal, Session
    from fireside_adjudication.application import AdjudicationService
    from fireside_agents.application import AgentProfileService, AgentTemplateService
    from fireside_authoring.application import AuthoringService
    from fireside_channel.application import ChannelEventService, ChannelQueryService, ChannelService
    from fireside_curation.application import (
        AnnotationService,
        CurationFactService,
        CurationQueryService,
        DecisionService,
    )
    from fireside_export.application import ExportProjectionService, ExportService
    from fireside_import.application import (
        ImportCommonService,
        ImporterRegistry,
        ImportReviewService,
        ImportRunnerService,
        ModuleLoaderService,
        RulebookImportService,
    )
    from fireside_insight.application import (
        CompareService,
        DeadFactsService,
        DiagnosticsService,
        FoldService,
        ReminderService,
    )
    from fireside_media.application import (
        GenerationService,
        MediaAssetService,
        MediaBindingService,
        MediaCommonService,
        MediaComposeService,
        MediaGcService,
        MediaRestoreService,
        StylePresetService,
        VoiceLineService,
        VoiceProfileService,
    )
    from fireside_memory.application import HydrationService
    from fireside_rehearsal.application import (
        ActQuoteService,
        ActService,
        AdvanceService,
        DigestService,
        PreconditionService,
        RehearsalPreviewService,
        RepoCastProvider,
        RepoEntityProbe,
        RunService,
        SuggestService,
    )
    from fireside_theme.application import ThemeService
    from fireside_timeline.application import TimelineService
    from fireside_world.application import EntityService, FactService, WorldQueryService, WorldService

    from fireside_server.composition import CompositionService
    from fireside_server.container import Container

logger = logging.getLogger(__name__)


def get_container(request: Request) -> Container:
    return request.app.state.container


@dataclass(frozen=True)
class View:
    """每请求一个视角（15-server.md §2 ViewContext）。可见性由服务端裁决（A9 / D-015）。"""

    principal_id: PrincipalId | None
    is_guest: bool
    is_author: bool
    seat_id: SeatId | None = None
    entity_id: EntityId | None = None
    channel_id: ChannelId | None = None

    def require_author(self) -> None:
        if not self.is_author:
            raise VisibilityDenied("先回到作者视图")


#: 视为本机的来源地址：本机且未设口令时直接是拥有者（AC-ACC-01）。
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


async def authenticate(c: Container, *, authorization: str | None, host: str) -> Authenticated:
    """HTTP 请求与实时连接共用的鉴权：回环且无口令 → 拥有者；口令 → 拥有者；客人令牌 → 客人。失败抛 E_AUTH_REQUIRED。"""
    from fireside_access.application import ViewResolverService

    resolver = await c.load(ViewResolverService)
    async with transaction_scope():
        return await resolver.authenticate(
            authorization=authorization, remote_is_loopback=host in LOOPBACK_HOSTS, token=c.config.server.token
        )


async def resolve_view(request: Request, c: Container, as_seat: SeatId | None, channel_id: ChannelId | None) -> View:
    """委托 ``fireside_access.resolve_view``：拥有者可切视角；客人强制绑定席位（D-015）。"""
    from fireside_access.application import ViewResolverService

    principal = getattr(request.state, "principal", None)
    session = getattr(request.state, "session", None)
    if principal is None:  # 未经认证中间件（如测试直连）：视为本机拥有者
        resolver = await c.load(ViewResolverService)
        async with transaction_scope():
            principal = await resolver.ensure_owner()
    return await view_for(c, principal, session, as_seat, channel_id)


async def view_for(
    c: Container, principal: Principal, session: Session | None, as_seat: SeatId | None, channel_id: ChannelId | None
) -> View:
    """已认证的身份 → 视角（HTTP 请求与实时订阅共用）。"""
    from fireside_access.application import ViewResolverService

    resolver = await c.load(ViewResolverService)
    vc = await resolver.resolve_view(
        principal=principal, as_seat=as_seat or None, channel_id=channel_id, session=session
    )
    channel = vc.channel_id
    if not vc.is_author and channel is None and vc.effective_seat_id:
        seat = await c.repos.seats.get(vc.effective_seat_id)
        channel = seat.channel_id if seat else None
    return View(
        principal_id=principal.id,
        is_guest=vc.is_guest,
        is_author=vc.is_author,
        seat_id=vc.effective_seat_id,
        entity_id=vc.entity_id,
        channel_id=channel,
    )


async def view_dep(request: Request, as_seat: SeatId | None = Query(default=None)) -> View:
    c = get_container(request)
    channel_id = request.path_params.get("channel_id")
    return await resolve_view(request, c, as_seat, channel_id)


def author_view(view: View = Depends(view_dep)) -> View:
    view.require_author()
    return view


@asynccontextmanager
async def write(c: Container) -> AsyncGenerator[SqlRepositories, None]:
    """路由里的写事务：``async async with write(c) as repos: …``（块结束提交，异常回滚，领域事件提交后派发）。"""
    async with transaction_scope():
        yield c.repos


@asynccontextmanager
async def read(c: Container) -> AsyncGenerator[SqlRepositories, None]:
    """只读：不开事务（逐语句自动提交，看到最新已提交的数据；会话随请求任务结束而关闭）。"""
    yield c.repos


async def channel_of_act(u: SqlRepositories, act_id: ActId) -> ChannelId:
    act = await u.acts.get(act_id)
    if act is None:
        raise NotFound("act", act_id)
    return act.channel_id


# ------------------------------------------------------------------ Service 依赖（照 puzle 的 deps.py）
# 每个 Service 一个 FastAPI 依赖：返回类型是 TYPE_CHECKING 下 import 的字符串注解，实现在函数体内局部 import，
# 实例由容器按需构造并缓存（``Container.load``）。路由里写 ``svc: XService = Depends(x_service)``。


async def world_service(c: Container = Depends(get_container)) -> WorldService:
    from fireside_world.application import WorldService

    return await c.load(WorldService)


async def entity_service(c: Container = Depends(get_container)) -> EntityService:
    from fireside_world.application import EntityService

    return await c.load(EntityService)


async def fact_service(c: Container = Depends(get_container)) -> FactService:
    from fireside_world.application import FactService

    return await c.load(FactService)


async def world_query_service(c: Container = Depends(get_container)) -> WorldQueryService:
    from fireside_world.application import WorldQueryService

    return await c.load(WorldQueryService)


async def timeline_service(c: Container = Depends(get_container)) -> TimelineService:
    from fireside_timeline.application import TimelineService

    return await c.load(TimelineService)


async def theme_service(c: Container = Depends(get_container)) -> ThemeService:
    from fireside_theme.application import ThemeService

    return await c.load(ThemeService)


async def channel_service(c: Container = Depends(get_container)) -> ChannelService:
    from fireside_channel.application import ChannelService

    return await c.load(ChannelService)


async def channel_event_service(c: Container = Depends(get_container)) -> ChannelEventService:
    from fireside_channel.application import ChannelEventService

    return await c.load(ChannelEventService)


async def channel_query_service(c: Container = Depends(get_container)) -> ChannelQueryService:
    from fireside_channel.application import ChannelQueryService

    return await c.load(ChannelQueryService)


async def authorize_service(c: Container = Depends(get_container)) -> AuthorizeService:
    from fireside_access.application import AuthorizeService

    return await c.load(AuthorizeService)


async def invite_service(c: Container = Depends(get_container)) -> InviteService:
    from fireside_access.application import InviteService

    return await c.load(InviteService)


async def view_resolver_service(c: Container = Depends(get_container)) -> ViewResolverService:
    from fireside_access.application import ViewResolverService

    return await c.load(ViewResolverService)


async def adjudication_service(c: Container = Depends(get_container)) -> AdjudicationService:
    from fireside_adjudication.application import AdjudicationService

    return await c.load(AdjudicationService)


async def agent_profile_service(c: Container = Depends(get_container)) -> AgentProfileService:
    from fireside_agents.application import AgentProfileService

    return await c.load(AgentProfileService)


async def agent_template_service(c: Container = Depends(get_container)) -> AgentTemplateService:
    from fireside_agents.application import AgentTemplateService

    return await c.load(AgentTemplateService)


async def annotation_service(c: Container = Depends(get_container)) -> AnnotationService:
    from fireside_curation.application import AnnotationService

    return await c.load(AnnotationService)


async def decision_service(c: Container = Depends(get_container)) -> DecisionService:
    from fireside_curation.application import DecisionService

    return await c.load(DecisionService)


async def curation_fact_service(c: Container = Depends(get_container)) -> CurationFactService:
    from fireside_curation.application import CurationFactService

    return await c.load(CurationFactService)


async def curation_query_service(c: Container = Depends(get_container)) -> CurationQueryService:
    from fireside_curation.application import CurationQueryService

    return await c.load(CurationQueryService)


async def compare_service(c: Container = Depends(get_container)) -> CompareService:
    from fireside_insight.application import CompareService

    return await c.load(CompareService)


async def dead_facts_service(c: Container = Depends(get_container)) -> DeadFactsService:
    from fireside_insight.application import DeadFactsService

    return await c.load(DeadFactsService)


async def diagnostics_service(c: Container = Depends(get_container)) -> DiagnosticsService:
    from fireside_insight.application import DiagnosticsService

    return await c.load(DiagnosticsService)


async def fold_service(c: Container = Depends(get_container)) -> FoldService:
    from fireside_insight.application import FoldService

    return await c.load(FoldService)


async def reminder_service(c: Container = Depends(get_container)) -> ReminderService:
    from fireside_insight.application import ReminderService

    return await c.load(ReminderService)


async def hydration_service(c: Container = Depends(get_container)) -> HydrationService:
    from fireside_memory.application import HydrationService

    return await c.load(HydrationService)


async def media_asset_service(c: Container = Depends(get_container)) -> MediaAssetService:
    from fireside_media.application import MediaAssetService

    return await c.load(MediaAssetService)


async def media_binding_service(c: Container = Depends(get_container)) -> MediaBindingService:
    from fireside_media.application import MediaBindingService

    return await c.load(MediaBindingService)


async def media_common_service(c: Container = Depends(get_container)) -> MediaCommonService:
    from fireside_media.application import MediaCommonService

    return await c.load(MediaCommonService)


async def media_compose_service(c: Container = Depends(get_container)) -> MediaComposeService:
    from fireside_media.application import MediaComposeService

    return await c.load(MediaComposeService)


async def media_gc_service(c: Container = Depends(get_container)) -> MediaGcService:
    from fireside_media.application import MediaGcService

    return await c.load(MediaGcService)


async def generation_service(c: Container = Depends(get_container)) -> GenerationService:
    from fireside_media.application import GenerationService

    return await c.load(GenerationService)


async def media_restore_service(c: Container = Depends(get_container)) -> MediaRestoreService:
    from fireside_media.application import MediaRestoreService

    return await c.load(MediaRestoreService)


async def style_preset_service(c: Container = Depends(get_container)) -> StylePresetService:
    from fireside_media.application import StylePresetService

    return await c.load(StylePresetService)


async def voice_profile_service(c: Container = Depends(get_container)) -> VoiceProfileService:
    from fireside_media.application import VoiceProfileService

    return await c.load(VoiceProfileService)


async def voice_line_service(c: Container = Depends(get_container)) -> VoiceLineService:
    from fireside_media.application import VoiceLineService

    return await c.load(VoiceLineService)


async def export_projection_service(c: Container = Depends(get_container)) -> ExportProjectionService:
    from fireside_export.application import ExportProjectionService

    return await c.load(ExportProjectionService)


async def export_service(c: Container = Depends(get_container)) -> ExportService:
    from fireside_export.application import ExportService

    return await c.load(ExportService)


async def import_common_service(c: Container = Depends(get_container)) -> ImportCommonService:
    from fireside_import.application import ImportCommonService

    return await c.load(ImportCommonService)


async def module_loader_service(c: Container = Depends(get_container)) -> ModuleLoaderService:
    from fireside_import.application import ModuleLoaderService

    return await c.load(ModuleLoaderService)


async def import_review_service(c: Container = Depends(get_container)) -> ImportReviewService:
    from fireside_import.application import ImportReviewService

    return await c.load(ImportReviewService)


async def rulebook_import_service(c: Container = Depends(get_container)) -> RulebookImportService:
    from fireside_import.application import RulebookImportService

    return await c.load(RulebookImportService)


async def import_runner_service(c: Container = Depends(get_container)) -> ImportRunnerService:
    from fireside_import.application import ImportRunnerService

    return await c.load(ImportRunnerService)


async def importer_registry(c: Container = Depends(get_container)) -> ImporterRegistry:
    from fireside_import.application import ImporterRegistry

    return await c.load(ImporterRegistry)


async def authoring_service(c: Container = Depends(get_container)) -> AuthoringService:
    from fireside_authoring.application import AuthoringService

    return await c.load(AuthoringService)


async def act_service(c: Container = Depends(get_container)) -> ActService:
    from fireside_rehearsal.application import ActService

    return await c.load(ActService)


async def advance_service(c: Container = Depends(get_container)) -> AdvanceService:
    from fireside_rehearsal.application import AdvanceService

    return await c.load(AdvanceService)


async def run_service(c: Container = Depends(get_container)) -> RunService:
    from fireside_rehearsal.application import RunService

    return await c.load(RunService)


async def act_quote_service(c: Container = Depends(get_container)) -> ActQuoteService:
    from fireside_rehearsal.application import ActQuoteService

    return await c.load(ActQuoteService)


async def suggest_service(c: Container = Depends(get_container)) -> SuggestService:
    from fireside_rehearsal.application import SuggestService

    return await c.load(SuggestService)


async def digest_service(c: Container = Depends(get_container)) -> DigestService:
    from fireside_rehearsal.application import DigestService

    return await c.load(DigestService)


async def precondition_service(c: Container = Depends(get_container)) -> PreconditionService:
    from fireside_rehearsal.application import PreconditionService

    return await c.load(PreconditionService)


async def rehearsal_preview_service(c: Container = Depends(get_container)) -> RehearsalPreviewService:
    from fireside_rehearsal.application import RehearsalPreviewService

    return await c.load(RehearsalPreviewService)


async def repo_cast_provider(c: Container = Depends(get_container)) -> RepoCastProvider:
    from fireside_rehearsal.application import RepoCastProvider

    return await c.load(RepoCastProvider)


async def repo_entity_probe(c: Container = Depends(get_container)) -> RepoEntityProbe:
    from fireside_rehearsal.application import RepoEntityProbe

    return await c.load(RepoEntityProbe)


async def composition_service(c: Container = Depends(get_container)) -> CompositionService:
    from fireside_server.composition import CompositionService

    return await c.load(CompositionService)


def ensure_view_channel(view: View, channel_id: ChannelId) -> None:
    if not view.is_author and view.channel_id and view.channel_id != channel_id:
        raise VisibilityDenied("这部剧本不在你的视角里")


__all__ = [
    "LOOPBACK_HOSTS",
    "DomainError",
    "ErrorCode",
    "View",
    "authenticate",
    "author_view",
    "get_container",
    "read",
    "view_dep",
    "view_for",
    "write",
]
