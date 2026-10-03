"""作者专用的 Base Wiki 创作助手。模型调用不在写事务中。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, Depends
from fireside_authoring.domain.model import (
    AuthoringSession,
    Citation,
    MessageResult,
    Operation,
    Proposal,
    SessionDetail,
)
from fireside_kernel.errors import ValidationError
from fireside_world.domain.model import EntityKind
from pydantic import BaseModel, Field

from fireside_server.authoring_search import SearchCapabilities, WebSearch
from fireside_server.container import Container
from fireside_server.deps import author_view, authoring_service, get_container, write

if TYPE_CHECKING:
    from fireside_authoring.application import AuthoringService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["authoring"], dependencies=[Depends(author_view)])


class SessionIn(BaseModel):
    title: str = Field(default="", max_length=120)


class SearchIn(BaseModel):
    web_search: bool = False
    search_query: str = Field(default="", max_length=300)


class GenerateIn(SearchIn):
    prompt: str = Field(default="", max_length=20000)
    kind: EntityKind | None = None
    entity_id: str | None = None
    context_entity_id: str | None = None
    selected_text: str = Field(default="", max_length=2000)


class MessageIn(SearchIn):
    content: str = Field(min_length=1, max_length=20000)
    mode: Literal["ask", "edit"] = "edit"
    entity_id: str | None = None
    context_entity_id: str | None = None
    selected_text: str = Field(default="", max_length=2000)


class ApplyIn(BaseModel):
    expected_revision: int | None = Field(default=None, ge=0)
    operation_indexes: tuple[int, ...] | None = None


class ProposalPatch(BaseModel):
    expected_revision: int = Field(ge=0)
    operations: tuple[Operation, ...] = Field(min_length=1, max_length=30)


class Capabilities(BaseModel):
    web_search: SearchCapabilities


async def _sources(body: SearchIn, c: Container) -> tuple[Citation, ...]:
    if not body.web_search:
        return ()
    if not body.search_query.strip():
        raise ValidationError("联网检索需要明确填写检索关键词")
    return await WebSearch(c.config.authoring.web_search, c.secrets).search(body.search_query)


@router.get("/authoring/capabilities", operation_id="authoring_capabilities")
async def capabilities(c: Container = Depends(get_container)) -> Capabilities:
    return Capabilities(web_search=WebSearch(c.config.authoring.web_search, c.secrets).capabilities())


@router.get("/worlds/{world_id}/authoring/sessions", operation_id="authoring_sessions_list")
async def sessions(world_id: str, svc: AuthoringService = Depends(authoring_service)) -> tuple[AuthoringSession, ...]:
    return await svc.list_sessions(world_id)


@router.post("/worlds/{world_id}/authoring/sessions", status_code=201, operation_id="authoring_sessions_create")
async def create_session(
    world_id: str,
    body: SessionIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> AuthoringSession:
    async with write(c):
        return await svc.create_session(world_id, title=body.title)


@router.get("/authoring/sessions/{session_id}", operation_id="authoring_sessions_get")
async def session_detail(session_id: str, svc: AuthoringService = Depends(authoring_service)) -> SessionDetail:
    return await svc.session_detail(session_id)


@router.post("/authoring/sessions/{session_id}/messages", operation_id="authoring_messages_create")
async def send_message(
    session_id: str,
    body: MessageIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> MessageResult:
    await svc.get_session(session_id)
    sources = await _sources(body, c)
    prepared = await svc.prepare_reply(
        session_id,
        content=body.content,
        mode=body.mode,
        entity_id=body.entity_id,
        context_entity_id=body.context_entity_id,
        selected_text=body.selected_text,
        sources=sources,
    )
    async with write(c):
        return await svc.save_reply(prepared)


@router.post("/worlds/{world_id}/authoring/generate", status_code=201, operation_id="authoring_generate")
async def generate(
    world_id: str,
    body: GenerateIn,
    c: Container = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    await svc.world_service.get_world(world_id)
    sources = await _sources(body, c)
    prepared = await svc.generate(
        world_id,
        prompt=body.prompt,
        kind=body.kind,
        entity_id=body.entity_id,
        context_entity_id=body.context_entity_id,
        selected_text=body.selected_text,
        sources=sources,
    )
    async with write(c):
        return await svc.save_proposal(prepared)


@router.patch("/authoring/proposals/{proposal_id}", operation_id="authoring_proposals_update")
async def update_proposal(
    proposal_id: str,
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
    proposal_id: str,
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
    proposal_id: str, c: Container = Depends(get_container), svc: AuthoringService = Depends(authoring_service)
) -> Proposal:
    async with write(c):
        return await svc.reject(proposal_id)


@router.get("/worlds/{world_id}/authoring/proposals", operation_id="authoring_proposals_list")
async def list_proposals(
    world_id: str,
    status: Literal["pending", "applied", "rejected"] | None = None,
    svc: AuthoringService = Depends(authoring_service),
) -> tuple[Proposal, ...]:
    await svc.world_service.get_world(world_id)
    proposals = await svc.authoring.proposals_for_world(world_id)
    return tuple(p for p in proposals if status is None or p.status == status)


@router.get("/authoring/proposals/{proposal_id}", operation_id="authoring_proposals_get")
async def get_proposal(proposal_id: str, svc: AuthoringService = Depends(authoring_service)) -> Proposal:
    return await svc.get_proposal(proposal_id)
