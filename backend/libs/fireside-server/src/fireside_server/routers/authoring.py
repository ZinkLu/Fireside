"""作者专用的 Base Wiki 创作助手（21-authoring.md）。

联网检索与模型调用都在用例里、事务外完成；路由只决定事务边界：生成 / 回复先算好，再在短写事务里落库。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends
from fireside_agents.model import LoopName
from fireside_authoring.domain.model import (
    AuthoringSession,
    MessageResult,
    Operation,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
)
from fireside_kernel.ids import AuthoringProposalId, AuthoringSessionId, EntityId, WorldId
from fireside_world.domain.model import EntityKind
from pydantic import BaseModel, Field

from fireside_server.authoring_replies import AuthoringMessageIn, ReplyState, SearchIn
from fireside_server.container import Container
from fireside_server.deps import author_view, authoring_service, get_container, write

if TYPE_CHECKING:
    from fireside_authoring.application import AuthoringService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["authoring"], dependencies=[Depends(author_view)])


class SessionIn(BaseModel):
    title: str = Field(default="", max_length=120)
    loop: LoopName | None = None


class GenerateIn(SearchIn):
    prompt: str = Field(default="", max_length=20000)
    kind: EntityKind | None = None
    entity_id: EntityId | None = None
    context_entity_id: EntityId | None = None
    selected_text: str = Field(default="", max_length=2000)


class ApplyIn(BaseModel):
    expected_revision: int | None = Field(default=None, ge=0)
    operation_indexes: tuple[int, ...] | None = None


class ProposalPatch(BaseModel):
    expected_revision: int = Field(ge=0)
    operations: tuple[Operation, ...] = Field(min_length=1, max_length=30)


class Capabilities(BaseModel):
    web_search: SearchCapabilities


@dataclass(frozen=True, kw_only=True)
class SessionDetailView(SessionDetail):
    """对话详情，另带最近一次后台回复的状态（只在内存里保留约十分钟；进程重启后为空）。

    回复由实时连接的 ``authoring.send`` 发起（30-contracts/02-realtime.md）；断线或刷新后靠它重读：
    ``running`` → 继续订阅进度；``succeeded`` → 这一轮已在 ``messages`` 里；没有、又不在 ``messages`` 里 → 已中断。
    """

    latest_reply: ReplyState | None = None


@router.get("/authoring/capabilities", operation_id="authoring_capabilities")
async def capabilities(svc: AuthoringService = Depends(authoring_service)) -> Capabilities:
    return Capabilities(web_search=svc.capabilities())


@router.get("/worlds/{world_id}/authoring/sessions", operation_id="authoring_sessions_list")
async def sessions(
    world_id: WorldId, svc: AuthoringService = Depends(authoring_service)
) -> tuple[AuthoringSession, ...]:
    return await svc.list_sessions(world_id)


@router.post("/worlds/{world_id}/authoring/sessions", status_code=201, operation_id="authoring_sessions_create")
async def create_session(
    world_id: WorldId,
    body: SessionIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> AuthoringSession:
    async with write(c):
        return await svc.create_session(world_id, title=body.title, loop=body.loop)


@router.get("/authoring/sessions/{session_id}", operation_id="authoring_sessions_get")
async def session_detail(
    session_id: AuthoringSessionId,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> SessionDetailView:
    detail = await svc.session_detail(session_id)
    return SessionDetailView(
        session=detail.session,
        messages=detail.messages,
        proposals=detail.proposals,
        latest_reply=c.replies.latest(session_id),
    )


@router.post("/authoring/sessions/{session_id}/messages", operation_id="authoring_messages_create")
async def send_message(
    session_id: AuthoringSessionId,
    body: AuthoringMessageIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> MessageResult:
    prepared = await svc.prepare_reply(
        session_id,
        content=body.content,
        mode=body.mode,
        entity_id=body.entity_id,
        context_entity_id=body.context_entity_id,
        selected_text=body.selected_text,
        web_search=body.web_search,
        search_query=body.search_query,
    )
    async with write(c):
        return await svc.save_reply(prepared)


@router.post("/worlds/{world_id}/authoring/generate", status_code=201, operation_id="authoring_generate")
async def generate(
    world_id: WorldId,
    body: GenerateIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    prepared = await svc.generate(
        world_id,
        prompt=body.prompt,
        kind=body.kind,
        entity_id=body.entity_id,
        context_entity_id=body.context_entity_id,
        selected_text=body.selected_text,
        web_search=body.web_search,
        search_query=body.search_query,
    )
    async with write(c):
        return await svc.save_proposal(prepared)


@router.patch("/authoring/proposals/{proposal_id}", operation_id="authoring_proposals_update")
async def update_proposal(
    proposal_id: AuthoringProposalId,
    body: ProposalPatch,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    async with write(c):
        return await svc.update_proposal(
            proposal_id, operations=body.operations, expected_revision=body.expected_revision
        )


@router.post("/authoring/proposals/{proposal_id}/apply", operation_id="authoring_proposals_apply")
async def apply_proposal(
    proposal_id: AuthoringProposalId,
    body: ApplyIn | None = None,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    async with write(c):
        return await svc.apply(
            proposal_id,
            operation_indexes=body.operation_indexes if body else None,
            expected_revision=body.expected_revision if body else None,
        )


@router.post("/authoring/proposals/{proposal_id}/reject", operation_id="authoring_proposals_reject")
async def reject_proposal(
    proposal_id: AuthoringProposalId,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    async with write(c):
        return await svc.reject(proposal_id)


@router.get("/worlds/{world_id}/authoring/proposals", operation_id="authoring_proposals_list")
async def list_proposals(
    world_id: WorldId,
    status: ProposalStatus | None = None,
    svc: AuthoringService = Depends(authoring_service),
) -> tuple[Proposal, ...]:
    return await svc.list_proposals(world_id, status=status)


@router.get("/authoring/proposals/{proposal_id}", operation_id="authoring_proposals_get")
async def get_proposal(
    proposal_id: AuthoringProposalId, svc: AuthoringService = Depends(authoring_service)
) -> Proposal:
    return await svc.get_proposal(proposal_id)
