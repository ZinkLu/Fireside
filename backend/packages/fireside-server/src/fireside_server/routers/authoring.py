"""Reviewable authoring sessions and proposals."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fireside_models.authoring import (
    AuthoringSession,
    MessageResult,
    Operation,
    OperationResolution,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
)
from fireside_models.ids import AuthoringProposalId, AuthoringSessionId, EntityId, ModuleId, WorldId
from fireside_server.authoring_replies import AuthoringMessageIn, ReplyState, SearchIn
from fireside_server.container import ServerContainer
from fireside_server.deps import authoring_service, document_collab, get_container, owner_only, write

if TYPE_CHECKING:
    from fireside_authoring.service.authoring import AuthoringService
    from fireside_editor.collab import DocumentCollab

logger = logging.getLogger(__name__)
router = APIRouter(tags=["authoring"], dependencies=[Depends(owner_only)])


class SessionIn(BaseModel):
    title: str = Field(default="", max_length=120)


class GenerateIn(SearchIn):
    prompt: str = Field(default="", max_length=20000)
    entity_id: EntityId | None = None
    selected_text: str = Field(default="", max_length=2000)


class ApplyIn(BaseModel):
    expected_revision: int | None = Field(default=None, ge=0)
    operation_indexes: tuple[int, ...] | None = None
    resolutions: tuple[OperationResolution, ...] | None = None


class ProposalPatch(BaseModel):
    expected_revision: int = Field(ge=0)
    operations: tuple[Operation, ...] = Field(min_length=1, max_length=30)


class Capabilities(BaseModel):
    web_search: SearchCapabilities


class SessionDetailView(SessionDetail):
    """An authoring session with messages and proposed changes."""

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
    c: ServerContainer = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> AuthoringSession:
    async with write(c):
        return await svc.create_session(world_id, title=body.title)


@router.get("/authoring/sessions/{session_id}", operation_id="authoring_sessions_get")
async def session_detail(
    session_id: AuthoringSessionId,
    c: ServerContainer = Depends(get_container),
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
    c: ServerContainer = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> MessageResult:
    prepared = await svc.prepare_reply(
        session_id,
        content=body.content,
        mode=body.mode,
        entity_id=body.entity_id,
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
    c: ServerContainer = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    prepared = await svc.generate(
        world_id,
        prompt=body.prompt,
        entity_id=body.entity_id,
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
    c: ServerContainer = Depends(get_container),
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
    c: ServerContainer = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
    collab: DocumentCollab = Depends(document_collab),
) -> Proposal:
    # Barrier: the revision and frontier checks see every edit made in live editors.
    await collab.flush_all()
    async with write(c):
        return await svc.apply(
            proposal_id,
            operation_indexes=body.operation_indexes if body else None,
            expected_revision=body.expected_revision if body else None,
            resolutions=(body.resolutions or ()) if body else (),
        )


@router.post("/authoring/proposals/{proposal_id}/reject", operation_id="authoring_proposals_reject")
async def reject_proposal(
    proposal_id: AuthoringProposalId,
    c: ServerContainer = Depends(get_container),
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


@router.get("/modules/{module_id}/authoring/sessions", operation_id="authoring_module_sessions_list")
async def module_sessions(
    module_id: ModuleId, svc: AuthoringService = Depends(authoring_service)
) -> tuple[AuthoringSession, ...]:
    return await svc.list_module_sessions(module_id)


@router.post(
    "/modules/{module_id}/authoring/sessions", status_code=201, operation_id="authoring_module_sessions_create"
)
async def create_module_session(
    module_id: ModuleId,
    body: SessionIn,
    c: ServerContainer = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> AuthoringSession:
    async with write(c):
        return await svc.create_session(None, module_id=module_id, title=body.title)


@router.post("/modules/{module_id}/authoring/generate", status_code=201, operation_id="authoring_module_generate")
async def generate_for_module(
    module_id: ModuleId,
    body: GenerateIn,
    c: ServerContainer = Depends(get_container),
    svc: AuthoringService = Depends(authoring_service),
) -> Proposal:
    prepared = await svc.generate(
        None,
        module_id=module_id,
        prompt=body.prompt,
        entity_id=body.entity_id,
        selected_text=body.selected_text,
        web_search=body.web_search,
        search_query=body.search_query,
    )
    async with write(c):
        return await svc.save_proposal(prepared)


@router.get("/modules/{module_id}/authoring/proposals", operation_id="authoring_module_proposals_list")
async def module_proposals(
    module_id: ModuleId,
    status: ProposalStatus | None = None,
    svc: AuthoringService = Depends(authoring_service),
) -> tuple[Proposal, ...]:
    return await svc.list_module_proposals(module_id, status=status)
