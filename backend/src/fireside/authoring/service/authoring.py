"""Draft changes outside the write transaction and apply reviewed operations atomically."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fireside_docs.collaboration import initial_body_state
from fireside_docs.document import LinkCatalog, bind_document_links, document_from_markdown, remap_document_entity_ids
from fireside_docs.fork import DocumentFork, current_frontiers
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError

from fireside.agents.host import AgentHost
from fireside.agents.instance import AgentInstance
from fireside.agents.tools import ToolOutputBudget
from fireside.authoring.config import AuthoringConfig
from fireside.authoring.service.context import progressive_context, static_context
from fireside.authoring.service.merge import PlannedOperation, plan_merge, reconcile_file_tree, replay_tree_ops
from fireside.authoring.service.prompts import ENTRY_PROMPT, FRAMEWORK_PROMPT, system_prompt
from fireside.authoring.service.tools import AuthoringTools
from fireside.authoring.staging.area import StagingArea, StagingLimits
from fireside.authoring.status import StatusCallback, emit_status, tool_status_adapter
from fireside.authoring.validation import validate_operations
from fireside.authoring.web_search import WebSearch
from fireside.authoring.workspace import ReadLedger, WorkspaceView
from fireside.models.authoring import (
    AuthoringAnswer,
    AuthoringMessage,
    AuthoringMode,
    AuthoringOutput,
    AuthoringSession,
    AuthoringTarget,
    BeforeState,
    Citation,
    DraftOperation,
    MessageResult,
    Operation,
    OperationResolution,
    PreparedReply,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
    Snapshot,
)
from fireside.models.ids import (
    AuthoringProposalId,
    AuthoringSessionId,
    EntityId,
    ModuleId,
    WorldId,
    new_authoring_message_id,
    new_authoring_proposal_id,
    new_authoring_session_id,
)
from fireside.models.llm import CallContext
from fireside.models.module import Module
from fireside.models.rule import RuleDocumentSchema
from fireside.models.world import CharacterSeat, TreeNode, document_paths
from fireside.store.repos.authoring import (
    AuthoringMessageRepository,
    AuthoringProposalRepository,
    AuthoringSessionRepository,
)
from fireside.store.repos.docs import DocumentBodyRepository
from fireside.store.repos.modules import ModuleRepository
from fireside.store.repos.world import EntityRepository
from fireside.world.service.entities import entity_fingerprint
from fireside.world.service.references import build_link_catalog

if TYPE_CHECKING:
    from fireside.module.service.modules import ModuleService
    from fireside.world.service.entities import EntityService
    from fireside.world.service.worlds import WorldService

logger = logging.getLogger(__name__)

# Authoring role in the template registry.
TEMPLATE_ROLE = "authoring_assistant"
PROGRESSIVE_EDIT_MAX_TOOL_CALLS = 40
DEFAULT_MAX_TOOL_CALLS = 12
STATIC_PROMPT_RESERVE_CHARS = 2000


class ContextStrategy(StrEnum):
    """Effective context strategy for one generation request."""

    PROGRESSIVE = "progressive"
    STATIC = "static"
    STATIC_FALLBACK = "static(fallback)"

    @property
    def is_progressive(self) -> bool:
        return self is ContextStrategy.PROGRESSIVE

    @property
    def tools_available(self) -> bool:
        return self is not ContextStrategy.STATIC_FALLBACK


@dataclass(frozen=True, kw_only=True)
class _ResolvedStrategy:
    strategy: ContextStrategy
    ctx: CallContext


def _conflict(message: str) -> PreconditionFailed:
    return PreconditionFailed(ErrorCode.E_AUTHORING_CONFLICT, message)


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


def _check_dependencies(proposal: Proposal, indexes: tuple[int, ...]) -> None:
    """Ensure every dependency of a selected operation is also selected for partial apply."""
    providers: dict[str, int] = {}
    for idx, op in enumerate(proposal.operations):
        if op.temp_id:
            providers[op.temp_id] = idx
        for provided in op.provides or ():
            providers[provided] = idx
    selected = set(indexes)
    missing_indexes: set[int] = set()
    missing_deps: list[str] = []
    for idx in indexes:
        op = proposal.operations[idx]
        for dep in op.depends_on or ():
            provider_idx = providers.get(dep)
            if provider_idx is not None and provider_idx not in selected:
                missing_indexes.add(provider_idx)
                if dep not in missing_deps:
                    missing_deps.append(dep)
    if missing_indexes:
        descriptions: list[str] = []
        for idx in sorted(missing_indexes):
            dep_op = proposal.operations[idx]
            label = dep_op.name or dep_op.action
            descriptions.append(f"#{idx + 1} ({dep_op.action}: {label})")
        raise ValidationError(
            "Selected operations depend on unselected items. Also select: " + ", ".join(descriptions),
            {"missing_indexes": sorted(missing_indexes), "missing_dependencies": missing_deps},
        )


def _before_seat(snapshot: Snapshot, op: DraftOperation) -> CharacterSeat | None:
    if op.action != "update_entity":
        return None
    entity = next((e for e in snapshot.entities if e.id == op.entity_id), None)
    return entity.seat if entity is not None else None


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
    document_bodies: DocumentBodyRepository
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
            (world.model_dump(), [e.model_dump() for e in entities], module.model_dump() if module else None),
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        return Snapshot(
            world=world, entities=entities, module=module, revision=hashlib.sha256(payload.encode()).hexdigest()
        )

    async def _capture_workspace(
        self, world_id: WorldId, module_id: ModuleId | None, session_id: AuthoringSessionId | None
    ) -> tuple[
        Snapshot,
        RuleDocumentSchema,
        tuple[Proposal, ...],
        frozenset[AuthoringProposalId],
        tuple[AuthoringMessage, ...],
    ]:
        """Read workspace state, schema, scoped proposals and session history together in one read view."""
        snapshot = await self.snapshot(world_id, module_id)
        schema = await self.entity_service.document_schema(world_id)
        captured, archived = await self.authoring_proposals.read_history(world_id, module_id, session_id)
        history = await self.authoring_messages.by_session(session_id) if session_id is not None else ()
        return snapshot, schema, captured, archived, history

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

    def _compile_staged_proposal(
        self,
        staging: StagingArea | None,
        snapshot: Snapshot,
        *,
        answer: str,
        target: AuthoringTarget,
        citations: tuple[Citation, ...],
        session_id: AuthoringSessionId | None,
    ) -> Proposal | None:
        if staging is None or not staging.has_changes():
            return None
        try:
            return staging.to_proposal(
                snapshot,
                answer=answer,
                target=target,
                citations=citations,
                session_id=session_id,
                created_at=self.clock.now(),
            )
        except ValidationError as exc:
            logger.warning(
                "authoring staged proposal failed validation; returning answer without proposal world=%s: %s",
                snapshot.world.id,
                exc.message,
            )
            return None

    def _resolve_strategy(
        self,
        instance: AgentInstance,
        purpose: str,
        target: AuthoringTarget,
    ) -> _ResolvedStrategy:
        ctx = CallContext(world_id=target.world_id)
        if self.config.context_strategy == "progressive":
            model = self.agent_host.context_model(instance.template, purpose, ctx)
            ctx = ctx.model_copy(update={"model_override": model.id})
            if not instance.gateway.supports_tools(model):
                return _ResolvedStrategy(strategy=ContextStrategy.STATIC_FALLBACK, ctx=ctx)
            return _ResolvedStrategy(strategy=ContextStrategy.PROGRESSIVE, ctx=ctx)
        return _ResolvedStrategy(strategy=ContextStrategy.STATIC, ctx=ctx)

    @staticmethod
    def _resolve_citations(
        snapshot: Snapshot,
        ledger: ReadLedger,
        citation_ids: tuple[str, ...],
    ) -> tuple[Citation, ...]:
        if set(citation_ids) - ledger.entries.keys():
            logger.warning("authoring ignored unknown model citations world=%s", snapshot.world.id)
        return ledger.citations(citation_ids)

    async def _run_progressive(
        self,
        instance: AgentInstance,
        resolved: _ResolvedStrategy,
        snapshot: Snapshot,
        *,
        schema: RuleDocumentSchema,
        view: WorkspaceView,
        ledger: ReadLedger,
        budget: ToolOutputBudget,
        system: str,
        prompt: str,
        mode: AuthoringMode,
        target: AuthoringTarget,
        sources: tuple[Citation, ...],
        history: tuple[AuthoringMessage, ...],
        session_id: AuthoringSessionId | None,
        on_output: Callable[[str], None] | None,
        on_status: StatusCallback | None,
    ) -> tuple[AuthoringOutput, tuple[Citation, ...], Proposal | None]:
        progressive_edit = mode == "edit"
        context = progressive_context(
            view, ledger, target, prompt, mode, sources, history[-self.config.max_history_messages :], schema
        )
        staging = (
            StagingArea(
                view=view,
                schema=schema,
                load_body=self.document_bodies.load_body,
                reply_origin=f"authoring:{session_id or 'generate'}",
            )
            if progressive_edit
            else None
        )
        tools = AuthoringTools(view=view, ledger=ledger, budget=budget, staging=staging, on_status=on_status)
        logger.info(
            "authoring generate world=%s mode=%s context_strategy=%s brief_chars=%d",
            snapshot.world.id,
            mode,
            resolved.strategy.value,
            len(context.prompt),
        )
        emit_status(on_status, "generating_reply")
        trace_context: dict[str, str | int] = {
            "context_strategy": resolved.strategy.value,
            "brief_chars": len(context.prompt),
            "history_chars": sum(len(m.content) for m in context.history),
        }
        timeout_s = self.config.progressive_edit_timeout_s if progressive_edit else self.config.timeout_s
        async with asyncio.timeout(timeout_s):
            prog_run = await instance.run(
                prompt=context.prompt,
                history=context.history,
                trace_context=trace_context,
                output_budget=budget,
                instructions=system,
                output_type=AuthoringAnswer,
                ctx=resolved.ctx,
                tools=tools.library(edit=progressive_edit),
                max_tool_calls=PROGRESSIVE_EDIT_MAX_TOOL_CALLS if progressive_edit else DEFAULT_MAX_TOOL_CALLS,
                max_tokens=self.config.max_output_tokens,
                on_output=on_output,
                on_tool_status=tool_status_adapter(on_status),
                completion_check=staging.completion_check(ledger) if staging is not None else None,
            )
        answer = prog_run.output
        citations = self._resolve_citations(snapshot, ledger, answer.citation_ids)
        proposal = self._compile_staged_proposal(
            staging,
            snapshot,
            answer=answer.answer,
            target=target,
            citations=citations,
            session_id=session_id,
        )
        return AuthoringOutput(answer=answer.answer, citation_ids=answer.citation_ids), citations, proposal

    async def _run_static(
        self,
        instance: AgentInstance,
        resolved: _ResolvedStrategy,
        snapshot: Snapshot,
        *,
        schema: RuleDocumentSchema,
        captured: tuple[Proposal, ...],
        view: WorkspaceView,
        ledger: ReadLedger,
        budget: ToolOutputBudget,
        system: str,
        prompt: str,
        mode: AuthoringMode,
        target: AuthoringTarget,
        sources: tuple[Citation, ...],
        history: tuple[AuthoringMessage, ...],
        session_id: AuthoringSessionId | None,
        on_output: Callable[[str], None] | None,
        on_status: StatusCallback | None,
    ) -> tuple[AuthoringOutput, tuple[Citation, ...], Proposal | None]:
        # max_context_chars applies only to the static / static(fallback) prefilled context path.
        prompt_limit = (
            self.config.max_context_chars - len(instance.template.instructions(system)) - STATIC_PROMPT_RESERVE_CHARS
        )
        context = static_context(
            snapshot,
            ledger,
            target,
            prompt,
            mode,
            sources,
            history,
            captured if session_id is not None else (),
            schema,
            prompt_limit,
            self.config.max_history_messages,
        )
        tools = AuthoringTools(view=view, ledger=ledger, budget=budget, on_status=on_status)
        logger.info(
            "authoring generate world=%s mode=%s context_strategy=%s brief_chars=%d",
            snapshot.world.id,
            mode,
            resolved.strategy.value,
            len(context.prompt),
        )
        emit_status(on_status, "generating_reply")
        trace_context: dict[str, str | int] = {
            "context_strategy": resolved.strategy.value,
            "brief_chars": len(context.prompt),
            "history_chars": sum(len(m.content) for m in context.history),
        }
        async with asyncio.timeout(self.config.timeout_s):
            static_run = await instance.run(
                prompt=context.prompt,
                history=context.history,
                trace_context=trace_context,
                output_budget=budget,
                instructions=system,
                output_type=AuthoringOutput,
                ctx=resolved.ctx,
                tools=tools.library(legacy=True) if resolved.strategy.tools_available else (),
                max_tool_calls=DEFAULT_MAX_TOOL_CALLS,
                max_tokens=self.config.max_output_tokens,
                on_output=on_output,
                on_tool_status=tool_status_adapter(on_status),
            )
        result = static_run.output
        if mode == "ask":
            result = result.model_copy(update={"operations": ()})
        citations = self._resolve_citations(snapshot, ledger, result.citation_ids)
        proposal = self._proposal(snapshot, result, target, citations, session_id) if result.operations else None
        return result, citations, proposal

    async def _generate(
        self,
        snapshot: Snapshot,
        *,
        schema: RuleDocumentSchema,
        captured: tuple[Proposal, ...],
        archived: frozenset[AuthoringProposalId],
        prompt: str,
        mode: AuthoringMode,
        target: AuthoringTarget,
        sources: tuple[Citation, ...],
        history: tuple[AuthoringMessage, ...] = (),
        session_id: AuthoringSessionId | None = None,
        on_output: Callable[[str], None] | None = None,
        on_status: StatusCallback | None = None,
    ) -> tuple[AuthoringOutput, tuple[Citation, ...], Proposal | None]:
        purpose = "authoring_chat" if mode == "ask" else "authoring_generate"
        instance = await self.agent_host.instance(TEMPLATE_ROLE, purpose)
        resolved = self._resolve_strategy(instance, purpose, target)
        system = system_prompt(
            instance.loop.tool_names,
            module=snapshot.module is not None,
            progressive=resolved.strategy.is_progressive,
            tools_available=resolved.strategy.tools_available,
            mode=mode,
        )
        view = WorkspaceView(snapshot, captured, archived=archived, load_archived=self.authoring_proposals.get)
        ledger = ReadLedger()
        budget = ToolOutputBudget(
            page_chars=min(self.config.tool_page_chars, instance.template.harness.spill_over_chars - 1),
            remaining=self.config.tool_output_chars,
        )
        if resolved.strategy.is_progressive:
            return await self._run_progressive(
                instance,
                resolved,
                snapshot,
                schema=schema,
                view=view,
                ledger=ledger,
                budget=budget,
                system=system,
                prompt=prompt,
                mode=mode,
                target=target,
                sources=sources,
                history=history,
                session_id=session_id,
                on_output=on_output,
                on_status=on_status,
            )
        return await self._run_static(
            instance,
            resolved,
            snapshot,
            schema=schema,
            captured=captured,
            view=view,
            ledger=ledger,
            budget=budget,
            system=system,
            prompt=prompt,
            mode=mode,
            target=target,
            sources=sources,
            history=history,
            session_id=session_id,
            on_output=on_output,
            on_status=on_status,
        )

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
            Operation(
                **op.model_dump(include=set(DraftOperation.model_fields)),
                before=_before(snapshot, op),
                before_seat=_before_seat(snapshot, op),
            )
            for op in output.operations
        )
        validate_operations(snapshot, operations)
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
        """Draft a proposal against the current revision. The caller persists it separately.

        Under progressive strategy, standalone generate() sees workspace-scoped recent proposals in
        its brief and get_proposal history (unlike static standalone generate(), which omits them).
        """
        target_world, target_module = await self._target_of(world_id, module_id)
        snapshot, schema, captured, archived, _ = await self._capture_workspace(target_world, target_module, None)
        target = self._target(snapshot, entity_id, selected_text)
        sources = await self._sources(web_search=web_search, search_query=search_query)
        default_prompt = FRAMEWORK_PROMPT if entity_id is None and not selected_text else ENTRY_PROMPT
        _, _, proposal = await self._generate(
            snapshot,
            schema=schema,
            captured=captured,
            archived=archived,
            prompt=prompt.strip() or default_prompt,
            mode="edit",
            target=target,
            sources=sources,
        )
        if proposal is None:
            raise ValidationError("No applicable edits were proposed. Revise the request and retry.")
        return proposal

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
        on_status: StatusCallback | None = None,
    ) -> PreparedReply:
        """Prepare a reply and proposed edits before opening the write transaction."""
        if not content.strip():
            raise ValidationError("Enter a question or editing request")
        session = await self.get_session(session_id)
        emit_status(on_status, "reading_workspace")
        snapshot, schema, captured, archived, history = await self._capture_workspace(
            session.world_id, session.module_id, session_id
        )
        target = self._target(snapshot, entity_id, selected_text)
        if web_search:
            emit_status(on_status, "searching_sources")
        sources = await self._sources(web_search=web_search, search_query=search_query)
        output, citations, proposal = await self._generate(
            snapshot,
            schema=schema,
            captured=captured,
            archived=archived,
            prompt=content,
            mode=mode,
            target=target,
            sources=sources,
            history=history,
            session_id=session_id,
            on_output=on_output,
            on_status=on_status,
        )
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
        session = session.model_copy(
            update={
                "updated_at": now,
                "title": prepared.content[:60]
                if not history and session.title == "Authoring conversation"
                else session.title,
            }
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
        resolutions: tuple[OperationResolution, ...] = (),
    ) -> Proposal:
        proposal = await self.get_proposal(proposal_id)
        if proposal.status == "applied":
            return proposal
        _check_reviewable(proposal, expected_revision)
        snapshot = await self.snapshot(proposal.world_id, proposal.module_id)
        indexes = _selected_indexes(proposal, operation_indexes)
        if self.config.apply_strategy == "merge":
            return await self._apply_merge(proposal, snapshot, indexes, resolutions)
        if snapshot.revision != proposal.base_revision:
            raise _conflict("The workspace changed. Generate and review a fresh proposal.")
        _check_dependencies(proposal, indexes)
        validate_operations(snapshot, tuple(proposal.operations[i] for i in indexes))
        applied = proposal.model_copy(
            update={
                "status": "applied",
                "resolved_at": self.clock.now(),
                "applied_operation_indexes": indexes,
                "result_ids": await self._apply_operations(proposal, snapshot, indexes),
            }
        )
        if not await self.authoring_proposals.update_pending(applied, expected_revision=proposal.revision):
            raise _conflict("Another editor processed this proposal. Refresh to see the result.")
        logger.info("authoring proposal applied proposal=%s operations=%s", applied.id, indexes)
        return applied

    async def _apply_merge(
        self,
        proposal: Proposal,
        snapshot: Snapshot,
        indexes: tuple[int, ...],
        resolutions: tuple[OperationResolution, ...],
    ) -> Proposal:
        validate_operations(snapshot, tuple(proposal.operations[i] for i in indexes), allow_deleted=True)
        plans = await plan_merge(
            proposal,
            snapshot,
            indexes,
            load_body=self.document_bodies.load_body,
            resolutions=resolutions,
        )
        has_conflicts = any(plans[i].status == "needs_review" for i in indexes)
        if has_conflicts:
            annotated: list[Operation] = []
            for idx, op in enumerate(proposal.operations):
                plan = plans.get(idx)
                if plan is None:
                    annotated.append(op.model_copy(update={"merge_status": None, "conflict": None}))
                elif plan.status == "needs_review":
                    annotated.append(op.model_copy(update={"merge_status": "needs_review", "conflict": plan.conflict}))
                else:
                    annotated.append(op.model_copy(update={"merge_status": "clean", "conflict": None}))
            pending_review = proposal.model_copy(
                update={"operations": tuple(annotated), "revision": proposal.revision + 1}
            )
            if not await self.authoring_proposals.update_pending(pending_review, expected_revision=proposal.revision):
                raise _conflict("Another editor processed this proposal. Refresh to see the result.")
            logger.info(
                "authoring proposal needs conflict review proposal=%s conflicts=%s",
                pending_review.id,
                [i for i in indexes if plans[i].status == "needs_review"],
            )
            return pending_review

        effective_indexes = tuple(i for i in indexes if plans[i].status != "skip")
        if effective_indexes:
            _check_dependencies(proposal, effective_indexes)
            validate_operations(snapshot, tuple(proposal.operations[i] for i in effective_indexes))
        result_ids = (
            await self._apply_merge_operations(proposal, snapshot, effective_indexes, plans)
            if effective_indexes
            else ()
        )
        cleaned_ops = tuple(
            op.model_copy(update={"merge_status": None, "conflict": None}) for op in proposal.operations
        )
        applied = proposal.model_copy(
            update={
                "status": "applied",
                "operations": cleaned_ops,
                "resolved_at": self.clock.now(),
                "applied_operation_indexes": effective_indexes,
                "result_ids": result_ids,
            }
        )
        if not await self.authoring_proposals.update_pending(applied, expected_revision=proposal.revision):
            raise _conflict("Another editor processed this proposal. Refresh to see the result.")
        logger.info("authoring proposal merged proposal=%s operations=%s", applied.id, effective_indexes)
        return applied

    async def _seed_new_folders(
        self, proposal: Proposal, snapshot: Snapshot, selected_ops: list[tuple[int, Operation]]
    ) -> frozenset[str]:
        existing_folders = {n.id for n in snapshot.world.file_tree if n.kind == "folder"}
        needed = {
            op.parent_id
            for _, op in selected_ops
            if op.action == "create_entity" and op.parent_id and op.parent_id not in existing_folders
        }
        if not needed:
            return frozenset()
        for _, op in selected_ops:
            if op.action == "replace_tree" and op.file_tree is not None:
                new_folders = tuple(n for n in op.file_tree if n.kind == "folder" and n.id not in existing_folders)
                if new_folders:
                    await self.world_service.update_world(
                        proposal.world_id, file_tree=(*snapshot.world.file_tree, *new_folders)
                    )
                    return frozenset(n.id for n in new_folders)
                return frozenset()
        return frozenset()

    async def _verify_pending_guards(
        self,
        remaining_ops: list[tuple[int, Operation]],
        expected_frontiers: dict[EntityId, bytes],
        expected_fingerprints: dict[EntityId, str],
    ) -> None:
        """Verify live frontiers/fingerprints for pending updates before a rename propagates across documents."""
        checked: set[EntityId] = set()
        for _, pending_op in remaining_ops:
            if pending_op.action != "update_entity" or pending_op.entity_id is None or pending_op.entity_id in checked:
                continue
            eid = pending_op.entity_id
            checked.add(eid)
            if eid in expected_frontiers:
                stored = await self.document_bodies.load_body(eid)
                entity = await self.entities.get(eid)
                if stored is None or entity is None:
                    raise _conflict("The document changed while merging. Retry applying the proposal.")
                fallback = (
                    pending_op.before.body_markdown
                    if pending_op.before is not None and pending_op.before.body_markdown is not None
                    else entity.body_markdown
                )
                live_frontiers = current_frontiers(stored.snapshot, stored.updates, markdown_fallback=fallback)
                if live_frontiers != expected_frontiers[eid]:
                    raise _conflict("The document changed while merging. Retry applying the proposal.")
            if eid in expected_fingerprints:
                entity = await self.entities.get(eid)
                if entity is None or entity_fingerprint(entity) != expected_fingerprints[eid]:
                    raise _conflict("Document changed since review")

    async def _refresh_mutated_guards(
        self,
        mutated_ids: set[EntityId],
        remaining_ops: list[tuple[int, Operation]],
        expected_frontiers: dict[EntityId, bytes],
        expected_fingerprints: dict[EntityId, str],
    ) -> None:
        """Advance expected TOCTOU guards to the post-mutation state for docs touched earlier in this batch."""
        pending_by_id = {
            op.entity_id: op for _, op in remaining_ops if op.action == "update_entity" and op.entity_id is not None
        }
        for eid in mutated_ids:
            pending_op = pending_by_id.get(eid)
            if pending_op is None:
                continue
            if eid in expected_frontiers:
                stored = await self.document_bodies.load_body(eid)
                entity = await self.entities.get(eid)
                if stored is not None and entity is not None:
                    fallback = (
                        pending_op.before.body_markdown
                        if pending_op.before is not None and pending_op.before.body_markdown is not None
                        else entity.body_markdown
                    )
                    expected_frontiers[eid] = current_frontiers(
                        stored.snapshot, stored.updates, markdown_fallback=fallback
                    )
            if eid in expected_fingerprints:
                entity = await self.entities.get(eid)
                if entity is not None:
                    expected_fingerprints[eid] = entity_fingerprint(entity)

    async def _apply_merge_single_update(
        self,
        proposal: Proposal,
        snapshot: Snapshot,
        op: Operation,
        plan: PlannedOperation,
        temp_id_map: dict[str, EntityId],
        *,
        expected_frontiers: bytes | None = None,
        expected_fingerprint: str | None = None,
        rename_affected: set[EntityId] | None = None,
    ) -> str | None:
        if op.action == "update_entity" and op.entity_id is not None:
            has_fields = any(
                v is not None for v in (plan.name, plan.doc_type, plan.summary, plan.aliases, plan.attributes)
            )
            track_rename = rename_affected if plan.name is not None else None
            if plan.body_mode == "delta" and plan.body_delta is not None:
                fallback = op.before.body_markdown if op.before is not None else None
                await self.world_service.bodies.apply(
                    op.entity_id,
                    plan.body_delta,
                    markdown_fallback=fallback,
                    expected_frontiers=expected_frontiers,
                )
                if temp_id_map and op.depends_on and any(dep in temp_id_map for dep in op.depends_on):
                    live_world = await self.world_service.get_world(proposal.world_id)
                    live_entities = await self.entities.list(proposal.world_id)
                    catalog = build_link_catalog(live_entities, live_world.file_tree)
                    folder = document_paths(live_world.file_tree).get(op.entity_id, ())
                    remap = {k: str(v) for k, v in temp_id_map.items()}
                    await self.world_service.bodies.transform(
                        op.entity_id,
                        lambda tree, f=folder, r=remap, c=catalog: bind_document_links(
                            remap_document_entity_ids(tree, r), c, current_folder=f
                        ),
                        catalog=catalog,
                    )
                if has_fields:
                    await self.entity_service.update_entity(
                        op.entity_id,
                        name=plan.name,
                        doc_type=plan.doc_type,
                        summary=plan.summary,
                        attributes=plan.attributes,
                        body_markdown=None,
                        aliases=list(plan.aliases) if plan.aliases is not None else None,
                        rename_affected=track_rename,
                    )
                return op.entity_id
            if has_fields or plan.body_mode == "replace":
                entity = await self.entity_service.update_entity(
                    op.entity_id,
                    name=plan.name,
                    doc_type=plan.doc_type,
                    summary=plan.summary,
                    attributes=plan.attributes,
                    body_markdown=plan.body_markdown if plan.body_mode == "replace" else None,
                    aliases=list(plan.aliases) if plan.aliases is not None else None,
                    expected_fingerprint=expected_fingerprint,
                    rename_affected=track_rename,
                )
                return entity.id
            return op.entity_id
        if op.action == "update_world":
            if plan.name is not None or plan.description is not None:
                world = await self.world_service.update_world(
                    proposal.world_id, name=plan.name, description=plan.description
                )
                return world.id
            return proposal.world_id
        if op.action == "update_module" and snapshot.module is not None:
            if plan.name is not None or plan.description is not None:
                current = await self.module_service.get(snapshot.module.id)
                await self.module_service.update(
                    snapshot.module.id,
                    expected_revision=current.module.revision,
                    title=plan.name,
                    seed=plan.description,
                )
            return snapshot.module.id
        return None

    async def _apply_merge_tree(
        self,
        proposal: Proposal,
        op: Operation,
        plan: PlannedOperation,
        temp_id_map: dict[str, EntityId],
        seeded_folder_ids: frozenset[str],
    ) -> str:
        live_world = await self.world_service.get_world(proposal.world_id)
        live_entities = await self.entities.list(proposal.world_id)
        if plan.tree_mode == "replay" and op.tree_ops:
            base_tree = op.before.file_tree if op.before and op.before.file_tree is not None else ()
            replayed, conflicts = replay_tree_ops(
                op.tree_ops,
                base_tree=base_tree,
                live_tree=live_world.file_tree,
                live_entities=live_entities,
                temp_id_map={k: str(v) for k, v in temp_id_map.items()},
                seeded_folder_ids=seeded_folder_ids,
            )
            if conflicts or replayed is None:
                raise _conflict(" ".join(conflicts) or "The directory tree changed concurrently.")
            await self.world_service.update_world(proposal.world_id, file_tree=replayed)
            return proposal.world_id
        if plan.tree_mode == "replace" and plan.resolved_tree is not None:
            reconciled = reconcile_file_tree(
                plan.resolved_tree,
                live_tree=live_world.file_tree,
                live_entities=live_entities,
                temp_id_map=temp_id_map,
            )
            await self.world_service.update_world(proposal.world_id, file_tree=reconciled)
            return proposal.world_id
        return proposal.world_id

    async def _apply_merge_creations(
        self,
        proposal: Proposal,
        selected_ops: list[tuple[int, Operation]],
        plans: dict[int, PlannedOperation],
        results: dict[int, str],
        temp_id_map: dict[str, EntityId],
    ) -> tuple[int, bool]:
        created_count = 0
        has_creation_deps = False
        for index, op in selected_ops:
            if op.action != "create_entity":
                continue
            plan = plans[index]
            entity = await self.entity_service.create_entity(
                proposal.world_id,
                name=plan.name if plan.name is not None else (op.name or ""),
                aliases=plan.aliases if plan.aliases is not None else (op.aliases or ()),
                doc_type=plan.doc_type if plan.doc_type is not None else (op.doc_type or "text"),
                summary=plan.summary if plan.summary is not None else (op.summary or ""),
                attributes=plan.attributes if plan.attributes is not None else (op.attributes or {}),
                body_markdown=plan.body_markdown if plan.body_markdown is not None else (op.body_markdown or ""),
                parent_id=op.parent_id,
            )
            results[index] = entity.id
            created_count += 1
            if op.temp_id:
                temp_id_map[op.temp_id] = entity.id
            if op.depends_on:
                has_creation_deps = True
        return created_count, has_creation_deps

    @staticmethod
    def _initial_merge_guards(
        selected_ops: list[tuple[int, Operation]],
        plans: dict[int, PlannedOperation],
    ) -> tuple[dict[EntityId, bytes], dict[EntityId, str]]:
        expected_frontiers: dict[EntityId, bytes] = {}
        expected_fingerprints: dict[EntityId, str] = {}
        for index, op in selected_ops:
            if op.action != "update_entity" or op.entity_id is None:
                continue
            plan = plans[index]
            if plan.expected_body_frontiers is not None and op.entity_id not in expected_frontiers:
                expected_frontiers[op.entity_id] = plan.expected_body_frontiers
            if plan.expected_fingerprint is not None and op.entity_id not in expected_fingerprints:
                expected_fingerprints[op.entity_id] = plan.expected_fingerprint
        return expected_frontiers, expected_fingerprints

    async def _apply_merge_operations(
        self,
        proposal: Proposal,
        snapshot: Snapshot,
        indexes: tuple[int, ...],
        plans: dict[int, PlannedOperation],
    ) -> tuple[str, ...]:
        results: dict[int, str] = {}
        temp_id_map: dict[str, EntityId] = {}
        selected_ops = [(index, proposal.operations[index]) for index in indexes]
        seeded_folders = await self._seed_new_folders(proposal, snapshot, selected_ops)

        created_count, has_creation_deps = await self._apply_merge_creations(
            proposal, selected_ops, plans, results, temp_id_map
        )

        # Maintain active TOCTOU guards across the batch: verify pending guards before any rename
        # propagates, then advance guards to the post-mutation state for docs touched by this batch.
        expected_frontiers, expected_fingerprints = self._initial_merge_guards(selected_ops, plans)

        for pos, (index, op) in enumerate(selected_ops):
            plan = plans[index]
            remaining = selected_ops[pos + 1 :]
            if op.action == "update_entity" and plan.name is not None and remaining:
                await self._verify_pending_guards(remaining, expected_frontiers, expected_fingerprints)
            mutated_ids: set[EntityId] = set()
            if result := await self._apply_merge_single_update(
                proposal,
                snapshot,
                op,
                plan,
                temp_id_map,
                expected_frontiers=expected_frontiers.get(op.entity_id) if op.entity_id is not None else None,
                expected_fingerprint=expected_fingerprints.get(op.entity_id) if op.entity_id is not None else None,
                rename_affected=mutated_ids,
            ):
                results[index] = result
                if op.action == "update_entity" and op.entity_id is not None:
                    mutated_ids.add(op.entity_id)
                if mutated_ids and remaining:
                    await self._refresh_mutated_guards(
                        mutated_ids, remaining, expected_frontiers, expected_fingerprints
                    )

        for index, op in selected_ops:
            if op.action == "replace_tree":
                results[index] = await self._apply_merge_tree(proposal, op, plans[index], temp_id_map, seeded_folders)

        has_replace_update_dep = any(
            op.action == "update_entity" and plans[idx].body_mode == "replace" and bool(op.depends_on)
            for idx, op in selected_ops
        )
        if (created_count > 1 and has_creation_deps) or (created_count > 0 and has_replace_update_dep):
            await self.world_service.bodies.sync_container_links(proposal.world_id)
        return tuple(results[index] for index in indexes)

    async def _apply_single_update(self, proposal: Proposal, snapshot: Snapshot, op: Operation) -> str | None:
        if op.action == "update_entity" and op.entity_id is not None:
            entity = await self.entity_service.update_entity(
                op.entity_id,
                name=op.name,
                doc_type=op.doc_type,
                summary=op.summary,
                attributes=op.attributes,
                body_markdown=op.body_markdown,
                aliases=list(op.aliases) if op.aliases is not None else None,
            )
            return entity.id
        if op.action == "update_world":
            world = await self.world_service.update_world(proposal.world_id, name=op.name, description=op.description)
            return world.id
        if op.action == "update_module" and snapshot.module is not None:
            current = await self.module_service.get(snapshot.module.id)
            await self.module_service.update(
                snapshot.module.id, expected_revision=current.module.revision, title=op.name, seed=op.description
            )
            return snapshot.module.id
        return None

    async def _apply_replace_tree(self, proposal: Proposal, op: Operation, temp_id_map: dict[str, EntityId]) -> str:
        resolved_nodes: list[TreeNode] = []
        for node in op.file_tree or ():
            if node.kind == "file" and node.id.startswith("new:"):
                mapped = temp_id_map.get(node.id)
                if mapped is not None:
                    resolved_nodes.append(node.model_copy(update={"id": mapped}))
            else:
                resolved_nodes.append(node)
        await self.world_service.update_world(proposal.world_id, file_tree=tuple(resolved_nodes))
        return proposal.world_id

    async def _apply_operations(
        self, proposal: Proposal, snapshot: Snapshot, indexes: tuple[int, ...]
    ) -> tuple[str, ...]:
        """Apply selected operations in dependency order and return their IDs in review order."""
        results: dict[int, str] = {}
        temp_id_map: dict[str, EntityId] = {}
        selected_ops = [(index, proposal.operations[index]) for index in indexes]
        await self._seed_new_folders(proposal, snapshot, selected_ops)

        created_count = 0
        has_creation_deps = False
        for index, op in selected_ops:
            if op.action != "create_entity":
                continue
            entity = await self.entity_service.create_entity(
                proposal.world_id,
                name=op.name or "",
                aliases=op.aliases or (),
                doc_type=op.doc_type or "text",
                summary=op.summary or "",
                attributes=op.attributes or {},
                body_markdown=op.body_markdown or "",
                parent_id=op.parent_id,
            )
            results[index] = entity.id
            created_count += 1
            if op.temp_id:
                temp_id_map[op.temp_id] = entity.id
            if op.depends_on:
                has_creation_deps = True

        for index, op in selected_ops:
            if result := await self._apply_single_update(proposal, snapshot, op):
                results[index] = result

        for index, op in selected_ops:
            if op.action == "replace_tree" and op.file_tree is not None:
                results[index] = await self._apply_replace_tree(proposal, op, temp_id_map)

        if created_count > 1 and has_creation_deps:
            await self.world_service.bodies.sync_container_links(proposal.world_id)
        return tuple(results[index] for index in indexes)

    async def _recompute_edited_body_update(
        self,
        proposal: Proposal,
        original: Operation,
        revised: Operation,
        snapshot: Snapshot,
        catalog: LinkCatalog,
        folders: dict[str, tuple[str, ...]],
    ) -> str | None:
        """Recompute incremental Loro body_update from the saved body_base when an author edits a proposal.

        Note: if an existing document has an empty Loro body record matching its base markdown, this helper
        lazily persists the deterministic seed snapshot via save_snapshot so fork_at(body_base) can replay
        the author's revision during this PATCH transaction.
        """
        if not (
            revised.action == "update_entity"
            and revised.entity_id is not None
            and original.body_base is not None
            and revised.body_markdown is not None
            and revised.body_markdown != original.body_markdown
        ):
            return original.body_update
        entity = next((e for e in snapshot.entities if e.id == revised.entity_id), None)
        fallback_md = (
            original.before.body_markdown
            if original.before is not None and original.before.body_markdown is not None
            else (entity.body_markdown if entity is not None else "")
        )
        stored = await self.document_bodies.load_body(revised.entity_id)
        if stored is not None and not stored.snapshot and not stored.updates:
            seed_md = entity.body_markdown if entity is not None else fallback_md
            if seed_md == fallback_md:
                await self.document_bodies.save_snapshot(revised.entity_id, initial_body_state(seed_md), seed_md)
                stored = await self.document_bodies.load_body(revised.entity_id)
        tree = bind_document_links(
            document_from_markdown(revised.body_markdown),
            catalog,
            current_folder=folders.get(revised.entity_id, ()),
        )
        try:
            delta = DocumentFork.from_base_and_replace(
                stored.snapshot if stored else b"",
                stored.updates if stored else (),
                base64.b64decode(original.body_base),
                tree,
                origin=f"authoring:proposal:{proposal.id}",
                message="author proposal edit",
                markdown_fallback=fallback_md,
            )
        except ValidationError as exc:
            if "baseline" in exc.message.lower() or "frontiers" in exc.message.lower():
                raise _conflict(
                    "The document body baseline is unavailable. Generate and review a fresh proposal."
                ) from exc
            raise
        if len(delta) > StagingLimits().max_body_update_bytes:
            raise ValidationError("Edited proposal body delta exceeds the 1 MB limit.")
        return base64.b64encode(delta).decode("ascii")

    async def update_proposal(
        self, proposal_id: AuthoringProposalId, *, operations: tuple[Operation, ...], expected_revision: int
    ) -> Proposal:
        """Save author edits to a pending proposal, recomputing incremental body deltas when applicable.

        Under strict apply_strategy, rejects edits if the workspace revision drifted; under merge strategy,
        unrelated workspace edits are allowed and per-document conflict detection runs at apply time.
        """
        proposal = await self.get_proposal(proposal_id)
        if proposal.status != "pending":
            raise _conflict("Only pending proposals can be edited")
        if proposal.revision != expected_revision:
            raise _conflict("The proposal changed. Refresh before editing.")
        if len(operations) != len(proposal.operations):
            raise ValidationError("Regenerate the proposal to add or remove operations")
        snapshot = await self.snapshot(proposal.world_id, proposal.module_id)
        if self.config.apply_strategy == "strict" and snapshot.revision != proposal.base_revision:
            raise _conflict("The workspace changed. Generate and review a fresh proposal.")
        catalog = build_link_catalog(snapshot.entities, snapshot.world.file_tree)
        folders = document_paths(snapshot.world.file_tree)
        edited: list[Operation] = []
        for original, revised in zip(proposal.operations, operations, strict=True):
            if (original.action, original.entity_id) != (revised.action, revised.entity_id):
                raise ValidationError("An edit cannot change the operation type or target")
            body_update = await self._recompute_edited_body_update(
                proposal, original, revised, snapshot, catalog, folders
            )
            tree_ops = (
                None
                if revised.action == "replace_tree" and revised.file_tree != original.file_tree
                else original.tree_ops
            )
            edited.append(
                revised.model_copy(
                    update={
                        "before": original.before,
                        "merge_status": None,
                        "conflict": None,
                        "body_base": original.body_base,
                        "body_update": body_update,
                        "tree_ops": tree_ops,
                        "temp_id": original.temp_id,
                        "parent_id": original.parent_id,
                        "depends_on": original.depends_on,
                        "provides": original.provides,
                    }
                )
            )
        validate_operations(snapshot, tuple(edited))
        updated = proposal.model_copy(update={"operations": tuple(edited), "revision": proposal.revision + 1})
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
        rejected = proposal.model_copy(update={"status": "rejected", "resolved_at": self.clock.now()})
        if not await self.authoring_proposals.update_pending(rejected, expected_revision=proposal.revision):
            raise _conflict("Another editor processed this proposal. Refresh to see the result.")
        logger.info("authoring proposal rejected proposal=%s", rejected.id)
        return rejected
