"""Draft changes outside the write transaction and apply reviewed operations atomically."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, replace
from typing import TYPE_CHECKING

from fireside_agents.host import AgentHost
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.ids import (
    AuthoringProposalId,
    AuthoringSessionId,
    EntityId,
    ModuleId,
    WorldId,
    new_authoring_message_id,
    new_authoring_proposal_id,
    new_authoring_session_id,
)
from fireside_llm import CallContext, Message
from fireside_world.domain.model import Entity
from fireside_world.domain.modules import Module
from fireside_world.domain.ports import EntityRepository, ModuleRepository
from pydantic import TypeAdapter

from fireside_authoring.application.prompts import ENTRY_PROMPT, FRAMEWORK_PROMPT, system_prompt
from fireside_authoring.application.tools import AuthoringTools
from fireside_authoring.config import AuthoringConfig
from fireside_authoring.domain.model import (
    EXCERPT_TRUNCATED,
    AuthoringMessage,
    AuthoringMode,
    AuthoringOutput,
    AuthoringSession,
    AuthoringTarget,
    BeforeState,
    Citation,
    DraftOperation,
    GenerationRequest,
    MessageResult,
    Operation,
    PreparedReply,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
    Snapshot,
)
from fireside_authoring.domain.ports import (
    AuthoringMessageRepository,
    AuthoringProposalRepository,
    AuthoringSessionRepository,
    WebSearch,
)

if TYPE_CHECKING:
    from fireside_world.application import EntityService, ModuleService, WorldService

logger = logging.getLogger(__name__)

# Authoring role in the template registry.
TEMPLATE_ROLE = "authoring_assistant"
_MAX_TOOL_CALLS = 12


def _conflict(message: str) -> PreconditionFailed:
    return PreconditionFailed(ErrorCode.E_AUTHORING_CONFLICT, message)


def _entity_excerpt(entity: Entity) -> str:
    metadata = {
        "type": entity.doc_type,
        "aliases": entity.aliases,
        "summary": entity.summary,
        "attributes": entity.attributes,
    }
    return json.dumps(metadata, ensure_ascii=False, sort_keys=True) + "\nBody:\n" + entity.body_markdown


def _citations(snapshot: Snapshot) -> tuple[Citation, ...]:
    return tuple(
        Citation(kind="entity", id=entity.id, label=entity.name, excerpt=_entity_excerpt(entity))
        for entity in snapshot.entities
    )


def _head(snapshot: Snapshot, limit: int) -> Citation:
    return Citation(
        kind="module" if snapshot.module else "world",
        id=snapshot.module.id if snapshot.module else snapshot.world.id,
        label=snapshot.name,
        excerpt=snapshot.description[:limit],
    )


def _fit_file_tree(request: GenerationRequest, limit: int) -> GenerationRequest:
    """Keep the full directory when it fits, then prefer folders and the selected file."""
    if not request.file_tree or len(request.model_dump_json(exclude_defaults=True)) <= limit:
        return request
    outline = tuple(node for node in request.file_tree if node.kind == "folder" or node.id == request.target.entity_id)
    request = request.model_copy(update={"file_tree": outline, "file_tree_truncated": True})
    if len(request.model_dump_json(exclude_defaults=True)) > limit:
        request = request.model_copy(update={"file_tree": ()})
    return request


def _fit_citation(citation: Citation, budget: int) -> Citation | None:
    overhead = len(citation.model_copy(update={"excerpt": ""}).model_dump_json())
    limit = min(12000, budget - overhead)
    while limit >= 0:
        excerpt = citation.excerpt
        if len(excerpt) > limit:
            if limit <= len(EXCERPT_TRUNCATED):
                return None
            excerpt = excerpt[: limit - len(EXCERPT_TRUNCATED)] + EXCERPT_TRUNCATED
        clipped = citation.model_copy(update={"excerpt": excerpt})
        if len(clipped.model_dump_json()) <= budget:
            return clipped
        # JSON escaping can make the excerpt longer on the wire.
        limit = len(excerpt) // 2
    return None


def _context(
    snapshot: Snapshot,
    request: GenerationRequest,
    documents: tuple[Citation, ...],
    sources: tuple[Citation, ...],
    budget: int,
) -> tuple[Citation, ...]:
    """Prioritize the selected document. Other sources remain available through paged tools."""
    query = request.prompt + request.target.selected_text
    entity_id = request.target.entity_id
    tokens = set(re.findall(r"[\w]+", query.lower()))
    tokens.update(query[i : i + 2] for i in range(max(0, len(query) - 1)) if query[i : i + 2].strip())

    def relevance(citation: Citation) -> int:
        text = (citation.label + citation.excerpt).lower()
        return sum(token in text for token in tokens)

    head = _head(snapshot, max(0, min(12000, budget // 4)))
    selected = (c for c in documents if c.id == entity_id)
    others = sorted((c for c in documents if c.id != entity_id), key=relevance, reverse=True)
    result: list[Citation] = []
    for citation in (head, *selected, *sources, *others):
        if citation in request.sources:
            # The full edit target was budgeted before the directory, history and excerpts.
            result.append(citation)
        elif clipped := _fit_citation(citation, budget - 40):
            result.append(clipped)
            budget -= len(clipped.model_dump_json()) + 40
    return tuple(result)


def _validate(snapshot: Snapshot, operations: tuple[Operation, ...]) -> None:
    document_ids = {doc.id for doc in snapshot.entities}
    fields_by_action = {
        "create_entity": {"name", "body_markdown", "doc_type", "summary", "attributes", "aliases"},
        "update_entity": {"entity_id", "name", "body_markdown", "doc_type", "summary", "attributes", "aliases"},
        "update_world": {"name", "description"},
        "update_module": {"name", "description"},
        "replace_tree": {"file_tree"},
    }
    for op in operations:
        fields = set(op.model_dump(exclude_none=True)) - {"action", "before"}
        if unused := fields - fields_by_action[op.action]:
            raise ValidationError(
                "Unexpected fields for this operation", {"action": op.action, "fields": sorted(unused)}
            )
        if op.name is not None and not op.name.strip():
            raise ValidationError("A name cannot be blank")
        if op.action == "create_entity" and not op.name:
            raise ValidationError("A new document needs a name")
        if op.action == "update_entity" and op.entity_id not in document_ids:
            raise ValidationError("The document is outside the current workspace")
        if op.action == "update_entity" and fields == {"entity_id"}:
            raise ValidationError("The document edit is empty")
        if op.action == "replace_tree" and op.file_tree is None:
            raise ValidationError("A tree edit requires file_tree")
        if op.action in ("update_world", "update_module"):
            expected = "update_module" if snapshot.module else "update_world"
            if op.action != expected or (op.name is None and op.description is None):
                raise ValidationError("Invalid workspace metadata edit")


def _check_reviewable(proposal: Proposal, expected_revision: int | None) -> None:
    """Check both pending status and the revision the author reviewed."""
    if proposal.status != "pending":
        raise _conflict("This proposal is no longer pending")
    if (expected_revision is None and proposal.revision > 0) or (
        expected_revision is not None and expected_revision != proposal.revision
    ):
        raise _conflict("The proposal changed. Review it before applying.")


def _selected_indexes(proposal: Proposal, operation_indexes: tuple[int, ...] | None) -> tuple[int, ...]:
    indexes = tuple(range(len(proposal.operations))) if operation_indexes is None else operation_indexes
    if not indexes or len(set(indexes)) != len(indexes) or any(i < 0 or i >= len(proposal.operations) for i in indexes):
        raise ValidationError("Select valid, distinct operations")
    return indexes


def _before(snapshot: Snapshot, op: DraftOperation) -> BeforeState | None:
    if op.action == "update_entity":
        entity = next((e for e in snapshot.entities if e.id == op.entity_id), None)
        if entity is None:
            return None
        return BeforeState(
            name=entity.name,
            doc_type=entity.doc_type,
            summary=entity.summary,
            attributes=entity.attributes,
            aliases=entity.aliases,
            body_markdown=entity.body_markdown,
        )
    if op.action == "replace_tree":
        return BeforeState(file_tree=snapshot.world.file_tree)
    if op.action == "update_world":
        return BeforeState(name=snapshot.world.name, description=snapshot.world.description)
    if op.action == "update_module" and snapshot.module is not None:
        module = snapshot.module
        return BeforeState(name=module.title, description=module.seed)
    return None


class AuthoringService(BaseService):
    """Generate and review document edits against a workspace snapshot."""

    authoring_sessions: AuthoringSessionRepository
    authoring_messages: AuthoringMessageRepository
    authoring_proposals: AuthoringProposalRepository
    entities: EntityRepository
    modules: ModuleRepository
    clock: Clock
    agent_host: AgentHost
    config: AuthoringConfig
    web_search: WebSearch
    entity_service: EntityService
    world_service: WorldService
    module_service: ModuleService

    def capabilities(self) -> SearchCapabilities:
        return self.web_search.capabilities()

    async def snapshot(self, world_id: WorldId, module_id: ModuleId | None = None) -> Snapshot:
        world = await self.world_service.get_world(world_id)
        module: Module | None = None
        if module_id is not None:
            module = await self.modules.get(module_id)
            if module is None or module.world_id != world_id:
                raise NotFound("module", module_id)
        entities = tuple(sorted(await self.entities.list(world_id), key=lambda e: e.id))
        payload = json.dumps(
            (asdict(world), [asdict(e) for e in entities], asdict(module) if module else None),
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        return Snapshot(
            world=world, entities=entities, module=module, revision=hashlib.sha256(payload.encode()).hexdigest()
        )

    async def _target_of(self, world_id: WorldId | None, module_id: ModuleId | None) -> tuple[WorldId, ModuleId | None]:
        """Resolve an authoring session to its world and optional module."""
        if module_id is not None:
            module = await self.modules.get(module_id)
            if module is None:
                raise NotFound("module", module_id)
            return module.world_id, module.id
        if world_id is None:
            raise ValidationError("Choose a world or module for the authoring session")
        await self.world_service.get_world(world_id)
        return world_id, None

    async def create_session(
        self,
        world_id: WorldId | None,
        *,
        title: str = "",
        module_id: ModuleId | None = None,
    ) -> AuthoringSession:
        target_world, target_module = await self._target_of(world_id, module_id)
        now = self.clock.now()
        session = AuthoringSession(
            id=new_authoring_session_id(),
            world_id=target_world,
            module_id=target_module,
            title=title.strip()[:120] or "Authoring conversation",
            created_at=now,
            updated_at=now,
        )
        await self.authoring_sessions.add(session)
        logger.info("authoring session created world=%s module=%s session=%s", target_world, target_module, session.id)
        return session

    async def list_sessions(self, world_id: WorldId) -> tuple[AuthoringSession, ...]:
        await self.world_service.get_world(world_id)
        return tuple(s for s in await self.authoring_sessions.by_world(world_id) if s.module_id is None)

    async def list_module_sessions(self, module_id: ModuleId) -> tuple[AuthoringSession, ...]:
        await self._target_of(None, module_id)
        return await self.authoring_sessions.by_module(module_id)

    async def get_session(self, session_id: AuthoringSessionId) -> AuthoringSession:
        session = await self.authoring_sessions.get(session_id)
        if session is None:
            raise NotFound("Authoring conversation", session_id)
        return session

    async def session_detail(self, session_id: AuthoringSessionId) -> SessionDetail:
        return SessionDetail(
            session=await self.get_session(session_id),
            messages=await self.authoring_messages.by_session(session_id),
            proposals=await self.authoring_proposals.by_session(session_id),
        )

    async def _sources(self, *, web_search: bool, search_query: str) -> tuple[Citation, ...]:
        """Send only the author's explicit search query to the search provider."""
        if not web_search:
            return ()
        if not search_query.strip():
            raise ValidationError("Enter a search query to use web search")
        return await self.web_search.search(search_query)

    async def _generate(
        self,
        snapshot: Snapshot,
        *,
        prompt: str,
        mode: AuthoringMode,
        target: AuthoringTarget,
        sources: tuple[Citation, ...],
        history: tuple[AuthoringMessage, ...] = (),
        proposals: tuple[Proposal, ...] = (),
        on_output: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> tuple[AuthoringOutput, tuple[Citation, ...]]:
        purpose = "authoring_chat" if mode == "ask" else "authoring_generate"
        instance = await self.agent_host.instance(TEMPLATE_ROLE, purpose)
        system = system_prompt(instance.loop.tool_names, module=snapshot.module is not None)
        schema = await self.entity_service.document_schema(snapshot.world.id)
        documents = _citations(snapshot)
        request = GenerationRequest(
            target=target,
            mode=mode,
            prompt=prompt,
            sources=tuple(c for c in documents if c.id == target.entity_id) if mode == "edit" else (),
            document_types={spec.key: tuple(prop.key for prop in spec.properties) for spec in schema.doc_types},
            file_tree=snapshot.world.file_tree,
        )
        prompt_limit = self.config.max_context_chars - len(instance.template.instructions(system)) - 2000
        # Leave room for sources and recent turns when choosing how much of the directory to send.
        request = _fit_file_tree(request, prompt_limit - 1000)
        budget = prompt_limit - len(request.model_dump_json(exclude_defaults=True))
        if budget < 0:
            if request.sources:
                raise ValidationError("The document exceeds the available authoring context")
            raise ValidationError("The request exceeds the authoring context budget")
        history_messages: list[Message] = []
        history_budget = budget // 4
        for item in reversed(history[-self.config.max_history_messages :]):
            message = Message(role=item.role, content=item.content[:8000])
            size = len(json.dumps(asdict(message), ensure_ascii=False))
            if size > history_budget:
                break
            history_messages.insert(0, message)
            history_budget -= size
        state = TypeAdapter(tuple[Proposal, ...]).dump_json(proposals[-5:]).decode() if proposals else ""
        state = state[: budget // 4]
        request = request.model_copy(update={"history": tuple(history_messages), "proposal_history": state})
        citations = _context(
            snapshot, request, documents, sources, prompt_limit - len(request.model_dump_json(exclude_defaults=True))
        )
        request = request.model_copy(update={"sources": citations})
        logger.info(
            "authoring generate world=%s mode=%s sources=%d model=%s",
            snapshot.world.id,
            mode,
            len(citations),
            instance.template.model or "default",
        )
        tools = AuthoringTools(sources=documents)
        if on_status is not None:
            on_status("Generating reply")
        async with asyncio.timeout(self.config.timeout_s):
            run = await instance.run(
                prompt=request.model_dump_json(exclude_defaults=True),
                instructions=system,
                output_type=AuthoringOutput,
                ctx=CallContext(world_id=target.world_id),
                tools=tools.library(),
                max_tool_calls=_MAX_TOOL_CALLS,
                max_tokens=self.config.max_output_tokens,
                on_output=on_output,
                on_tool_status=on_status,
            )
        result = run.output
        if mode == "ask":
            result = result.model_copy(update={"operations": ()})
        # Authorize citations only for sources supplied by the server or read through a tool.
        available = {(c.id, c.excerpt): c for c in (*citations, *tools.seen)}
        allowed = set(result.citation_ids)
        used = tuple(c for c in available.values() if c.id in allowed or c.kind == "web")
        if allowed - {c.id for c in available.values()}:
            logger.warning("authoring ignored unknown model citations world=%s", snapshot.world.id)
        return result, used

    @staticmethod
    def _target(snapshot: Snapshot, entity_id: EntityId | None, selected_text: str) -> AuthoringTarget:
        active = {e.id for e in snapshot.entities}
        if entity_id and entity_id not in active:
            raise ValidationError("The document is outside the current workspace")
        return AuthoringTarget(
            world_id=snapshot.world.id,
            module_id=snapshot.module.id if snapshot.module else None,
            name=snapshot.name,
            revision=snapshot.revision,
            entity_id=entity_id,
            selected_text=selected_text,
        )

    def _proposal(
        self,
        snapshot: Snapshot,
        output: AuthoringOutput,
        target: AuthoringTarget,
        citations: tuple[Citation, ...],
        session_id: AuthoringSessionId | None,
    ) -> Proposal:
        operations = tuple(
            Operation(**op.model_dump(include=set(DraftOperation.model_fields)), before=_before(snapshot, op))
            for op in output.operations
        )
        _validate(snapshot, operations)
        return Proposal(
            id=new_authoring_proposal_id(),
            world_id=snapshot.world.id,
            module_id=snapshot.module.id if snapshot.module else None,
            target=target,
            session_id=session_id,
            status="pending",
            summary=output.answer,
            operations=operations,
            citations=citations,
            base_revision=snapshot.revision,
            created_at=self.clock.now(),
        )

    async def generate(
        self,
        world_id: WorldId | None,
        *,
        prompt: str = "",
        entity_id: EntityId | None = None,
        selected_text: str = "",
        web_search: bool = False,
        search_query: str = "",
        module_id: ModuleId | None = None,
    ) -> Proposal:
        """Draft a proposal against the current revision. The caller persists it separately."""
        target_world, target_module = await self._target_of(world_id, module_id)
        snapshot = await self.snapshot(target_world, target_module)
        target = self._target(snapshot, entity_id, selected_text)
        sources = await self._sources(web_search=web_search, search_query=search_query)
        default_prompt = FRAMEWORK_PROMPT if entity_id is None and not selected_text else ENTRY_PROMPT
        output, citations = await self._generate(
            snapshot, prompt=prompt.strip() or default_prompt, mode="edit", target=target, sources=sources
        )
        if not output.operations:
            raise ValidationError("No applicable edits were proposed. Revise the request and retry.")
        return self._proposal(snapshot, output, target, citations, None)

    async def prepare_reply(
        self,
        session_id: AuthoringSessionId,
        *,
        content: str,
        mode: AuthoringMode = "edit",
        entity_id: EntityId | None = None,
        selected_text: str = "",
        web_search: bool = False,
        search_query: str = "",
        on_output: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> PreparedReply:
        """Prepare a reply and proposed edits before opening the write transaction."""
        if not content.strip():
            raise ValidationError("Enter a question or editing request")
        session = await self.get_session(session_id)
        if on_status is not None:
            on_status("Reading workspace")
        snapshot = await self.snapshot(session.world_id, session.module_id)
        target = self._target(snapshot, entity_id, selected_text)
        if web_search and on_status is not None:
            on_status("Searching sources")
        sources = await self._sources(web_search=web_search, search_query=search_query)
        history = await self.authoring_messages.by_session(session_id)
        output, citations = await self._generate(
            snapshot,
            prompt=content,
            mode=mode,
            target=target,
            sources=sources,
            history=history,
            proposals=await self.authoring_proposals.by_session(session_id),
            on_output=on_output,
            on_status=on_status,
        )
        proposal = self._proposal(snapshot, output, target, citations, session.id) if output.operations else None
        return PreparedReply(
            session=session,
            content=content,
            output=output,
            proposal=proposal,
            citations=citations,
            last_message_id=history[-1].id if history else None,
            target=target,
        )

    async def save_reply(self, prepared: PreparedReply) -> MessageResult:
        session = await self.get_session(prepared.session.id)
        history = await self.authoring_messages.by_session(session.id)
        if (history[-1].id if history else None) != prepared.last_message_id:
            raise _conflict("The conversation has new messages. Retry with the latest history.")
        now = self.clock.now()
        user = AuthoringMessage(
            id=new_authoring_message_id(),
            session_id=session.id,
            role="user",
            content=prepared.content,
            created_at=now,
            target=prepared.target,
        )
        message = AuthoringMessage(
            id=new_authoring_message_id(),
            session_id=session.id,
            role="assistant",
            content=prepared.output.answer,
            citations=prepared.citations,
            proposal_id=prepared.proposal.id if prepared.proposal else None,
            created_at=now,
            target=prepared.target,
        )
        if prepared.proposal:
            await self.save_proposal(prepared.proposal)
        await self.authoring_messages.add(user)
        await self.authoring_messages.add(message)
        session = replace(
            session,
            updated_at=now,
            title=prepared.content[:60] if not history and session.title == "Authoring conversation" else session.title,
        )
        await self.authoring_sessions.save(session)
        logger.info(
            "authoring reply saved session=%s proposal=%s",
            session.id,
            prepared.proposal.id if prepared.proposal else None,
        )
        return MessageResult(session=session, message=message, proposal=prepared.proposal)

    async def save_proposal(self, proposal: Proposal) -> Proposal:
        await self.authoring_proposals.add(proposal)
        logger.info(
            "authoring proposal saved proposal=%s world=%s operations=%d",
            proposal.id,
            proposal.world_id,
            len(proposal.operations),
        )
        return proposal

    async def list_proposals(self, world_id: WorldId, *, status: ProposalStatus | None = None) -> tuple[Proposal, ...]:
        """List recent proposals with the status filter applied before pagination."""
        await self.world_service.get_world(world_id)
        return await self.authoring_proposals.by_world(world_id, status=status)

    async def list_module_proposals(
        self, module_id: ModuleId, *, status: ProposalStatus | None = None
    ) -> tuple[Proposal, ...]:
        world_id, _ = await self._target_of(None, module_id)
        return await self.list_proposals(world_id, status=status)

    async def get_proposal(self, proposal_id: AuthoringProposalId) -> Proposal:
        proposal = await self.authoring_proposals.get(proposal_id)
        if proposal is None:
            raise NotFound("authoring_proposal", proposal_id)
        return proposal

    async def apply(
        self,
        proposal_id: AuthoringProposalId,
        *,
        operation_indexes: tuple[int, ...] | None = None,
        expected_revision: int | None = None,
    ) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status == "applied":
            return proposal
        _check_reviewable(proposal, expected_revision)
        snapshot = await self.snapshot(proposal.world_id, proposal.module_id)
        if snapshot.revision != proposal.base_revision:
            raise _conflict("The workspace changed. Generate and review a fresh proposal.")
        indexes = _selected_indexes(proposal, operation_indexes)
        _validate(snapshot, tuple(proposal.operations[i] for i in indexes))
        applied = replace(
            proposal,
            status="applied",
            resolved_at=self.clock.now(),
            applied_operation_indexes=indexes,
            result_ids=await self._apply_operations(proposal, snapshot, indexes),
        )
        if not await self.authoring_proposals.update_pending(applied, expected_revision=proposal.revision):
            raise _conflict("Another editor processed this proposal. Refresh to see the result.")
        logger.info("authoring proposal applied proposal=%s operations=%s", applied.id, indexes)
        return applied

    async def _apply_operations(
        self, proposal: Proposal, snapshot: Snapshot, indexes: tuple[int, ...]
    ) -> tuple[str, ...]:
        """Apply the selected operations and return their IDs in review order."""
        results: dict[int, str] = {}
        for index in indexes:
            op = proposal.operations[index]
            if op.action == "create_entity":
                entity = await self.entity_service.create_entity(
                    proposal.world_id,
                    name=op.name or "",
                    aliases=op.aliases or (),
                    doc_type=op.doc_type or "text",
                    summary=op.summary or "",
                    attributes=op.attributes or {},
                    body_markdown=op.body_markdown or "",
                )
                results[index] = entity.id
            elif op.action == "update_entity" and op.entity_id is not None:
                entity = await self.entity_service.update_entity(
                    op.entity_id,
                    name=op.name,
                    doc_type=op.doc_type,
                    summary=op.summary,
                    attributes=op.attributes,
                    body_markdown=op.body_markdown,
                    aliases=list(op.aliases) if op.aliases is not None else None,
                )
                results[index] = entity.id
            elif op.action == "update_world":
                world = await self.world_service.update_world(
                    proposal.world_id, name=op.name, description=op.description
                )
                results[index] = world.id
            elif op.action == "replace_tree":
                await self.world_service.update_world(proposal.world_id, file_tree=op.file_tree)
                results[index] = proposal.world_id
            elif op.action == "update_module" and snapshot.module is not None:
                current = await self.module_service.get(snapshot.module.id)
                await self.module_service.update(
                    snapshot.module.id, expected_revision=current.module.revision, title=op.name, seed=op.description
                )
                results[index] = snapshot.module.id
        return tuple(results[index] for index in indexes)

    async def update_proposal(
        self, proposal_id: AuthoringProposalId, *, operations: tuple[Operation, ...], expected_revision: int
    ) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status != "pending":
            raise _conflict("Only pending proposals can be edited")
        if proposal.revision != expected_revision:
            raise _conflict("The proposal changed. Refresh before editing.")
        if len(operations) != len(proposal.operations):
            raise ValidationError("Regenerate the proposal to add or remove operations")
        edited: list[Operation] = []
        for original, revised in zip(proposal.operations, operations, strict=True):
            if (original.action, original.entity_id) != (revised.action, revised.entity_id):
                raise ValidationError("An edit cannot change the operation type or target")
            edited.append(revised.model_copy(update={"before": original.before}))
        snapshot = await self.snapshot(proposal.world_id, proposal.module_id)
        if snapshot.revision != proposal.base_revision:
            raise _conflict("The workspace changed. Generate and review a fresh proposal.")
        _validate(snapshot, tuple(edited))
        updated = replace(proposal, operations=tuple(edited), revision=proposal.revision + 1)
        if not await self.authoring_proposals.update_pending(updated, expected_revision=expected_revision):
            raise _conflict("The proposal changed. Refresh before editing.")
        logger.info("authoring proposal edited proposal=%s revision=%d", updated.id, updated.revision)
        return updated

    async def reject(self, proposal_id: AuthoringProposalId) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status == "applied":
            raise _conflict("This proposal has already been applied")
        if proposal.status == "rejected":
            return proposal
        rejected = replace(proposal, status="rejected", resolved_at=self.clock.now())
        if not await self.authoring_proposals.update_pending(rejected, expected_revision=proposal.revision):
            raise _conflict("Another editor processed this proposal. Refresh to see the result.")
        logger.info("authoring proposal rejected proposal=%s", rejected.id)
        return rejected
