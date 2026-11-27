"""Authoring service tests for search, templates, proposals and conditional updates."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fireside.agents.service.templates import AgentTemplateService, RepoTemplateSource
from fireside.agents.service.traces import RepoTraceSink
from fireside.agents.host import AgentHost
from fireside.agents.loop import LoopResult, PrefixedToolNames
from fireside.agents.tool_host import ToolHost
from fireside_models.authoring import (
    AuthoringAnswer,
    AuthoringOutput,
    Citation,
    GenerationRequest,
    Operation,
    SearchCapabilities,
)
from fireside.authoring.web_search import WebSearch
from fireside.authoring.service.authoring import AuthoringService
from fireside.authoring.config import AuthoringConfig
from fireside_kernel.errors import DomainError
from fireside_models.ids import new_authoring_proposal_id
from fireside_models.llm import Message
from fireside.store.orm.transaction import transaction_scope
from fireside.store.orm.session import close_current_session
from tests.support.env import make_env, seed


class RecordingLoop:
    """Capture the request and return the configured authoring result."""

    def __init__(self, output: AuthoringOutput) -> None:
        self.output = output
        self.calls = []

    name = "pydantic_ai"
    tool_names = PrefixedToolNames()

    async def run(self, request, capture):
        self.calls.append(
            (
                request.purpose,
                [Message(role="system", content=request.instructions), Message(role="user", content=request.prompt)],
                request.ctx,
            )
        )
        self.request = request
        if request.output_type is AuthoringAnswer:
            host = ToolHost.for_request(request)
            if any(t.name == "create_document" for t in request.tools):
                for op in self.output.operations:
                    if op.action == "create_entity" and op.name:
                        await host.call(
                            "create_document",
                            {
                                "name": op.name,
                                "doc_type": op.doc_type or "text",
                                "content": op.body_markdown or "",
                            },
                        )
            return LoopResult(
                output=AuthoringAnswer(answer=self.output.answer, citation_ids=self.output.citation_ids),
                requests=1,
                usage=None,
                messages_json=None,
            )
        return LoopResult(output=self.output, requests=1, usage=None, messages_json=None)


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def capabilities(self) -> SearchCapabilities:
        return SearchCapabilities(provider="fake", available=True, label="Test search")

    async def search(self, query: str) -> tuple[Citation, ...]:
        self.queries.append(query)
        return (
            Citation(kind="web", id="web_1", label="Reference", excerpt="Harbor records", url="https://example.com/a"),
        )


@pytest.fixture
async def ctx(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    gateway = RecordingLoop(
        AuthoringOutput(answer="Ready for review.", operations=(Operation(action="create_entity", name="Lighthouse"),))
    )
    search = FakeSearch()
    env.container.bind_instance(
        AgentHost,
        AgentHost(
            SimpleNamespace(
                clock=env.clock,
                resolve_model=lambda purpose, ctx: SimpleNamespace(id=ctx.model_override or "test:default"),
                supports_tools=lambda spec: True,
            ),
            loop=gateway,
            templates=await env.load(RepoTemplateSource),
            traces=await env.load(RepoTraceSink),
        ),
    )
    env.container.bind_instance(AuthoringConfig, AuthoringConfig())
    env.container.bind_instance(WebSearch, search)
    try:
        yield env, s, gateway, search, await env.load(AuthoringService)
    finally:
        await close_current_session()
        await env.db.dispose()


@pytest.mark.parametrize("strategy", ["static", "progressive"])
async def test_web_search_goes_through_the_injected_port_and_needs_an_explicit_query(ctx, strategy):
    env, s, gateway, search, svc = ctx
    svc.config.context_strategy = strategy
    with pytest.raises(DomainError):
        await svc.generate(s.world_id, prompt="Add a lighthouse.", web_search=True, search_query="  ")
    assert search.queries == [] and gateway.calls == []
    proposal = await svc.generate(
        s.world_id, prompt="Add a lighthouse.", web_search=True, search_query="lighthouse history"
    )
    assert search.queries == ["lighthouse history"]
    payload = json.loads(gateway.calls[0][1][-1].content)
    sources = payload["web_results"] if strategy == "progressive" else payload["sources"]
    assert any(c["id"] == "web_1" for c in sources)
    assert any(c.kind == "web" for c in proposal.citations)
    await svc.generate(s.world_id, prompt="Search the web for lighthouse records.")
    assert search.queries == ["lighthouse history"]
    assert svc.capabilities().provider == "fake"


async def test_model_and_system_prompt_come_from_the_authoring_assistant_template(ctx):
    env, s, gateway, _, svc = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="test:default", system_prompt="TEMPLATE_RULE")
    await svc.generate(s.world_id, prompt="Add a lighthouse.")
    purpose, messages, call_ctx = gateway.calls[-1]
    assert purpose == "authoring_generate" and call_ctx.model_override == "test:default"
    assert messages[0].role == "system" and messages[0].content.rstrip().endswith("TEMPLATE_RULE")


async def test_status_filter_runs_in_the_query_so_old_pending_proposals_stay_listed(ctx):
    env, s, _, _, svc = ctx
    pending = await svc.generate(s.world_id, prompt="Add a lighthouse.")
    async with transaction_scope():
        await svc.save_proposal(pending)
        for _ in range(101):
            await env.repos.authoring_proposals.add(
                pending.model_copy(update={"id": new_authoring_proposal_id(), "status": "rejected"})
            )
    listed = await svc.list_proposals(s.world_id, status="pending")
    assert [p.id for p in listed] == [pending.id]
    assert len(await svc.list_proposals(s.world_id)) == 100


async def test_proposal_writes_are_conditional_on_pending_status_and_revision(ctx):
    env, s, _, _, svc = ctx
    proposal = await svc.generate(s.world_id, prompt="Add a lighthouse.")
    async with transaction_scope():
        await svc.save_proposal(proposal)
        edited = await svc.update_proposal(proposal.id, operations=proposal.operations, expected_revision=0)
        assert edited.revision == 1
        stale = edited.model_copy(update={"revision": 2})
        assert not await env.repos.authoring_proposals.update_pending(stale, expected_revision=0)
        rejected = await svc.reject(proposal.id)
        assert not await env.repos.authoring_proposals.update_pending(
            rejected.model_copy(update={"status": "applied"}), expected_revision=1
        )
    assert (await svc.get_proposal(proposal.id)).status == "rejected"


async def test_session_picks_up_the_current_model(ctx):
    env, seeded, loop, _, service = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="anthropic:first")
        session = await service.create_session(seeded.world_id)
        await templates.update_template("authoring_assistant", model="anthropic:second")
    await service.prepare_reply(session.id, content="Develop the setting")
    assert loop.request.ctx.model_override == "anthropic:second"


def test_default_authoring_config_uses_progressive_context_and_strict_apply():
    cfg = AuthoringConfig()
    assert cfg.context_strategy == "progressive"
    assert cfg.apply_strategy == "strict"


async def test_tools_read_full_documents_only_in_the_session_target(ctx):
    env, s, loop, _, svc = ctx
    await svc.generate(s.world_id, prompt="Review the character documents.")
    tools = {t.name: t for t in loop.request.tools}
    deps = loop.request.deps
    assert "read_wiki" not in tools and "search_wiki" not in tools
    assert "brass key" in await tools["read_document"].func(deps, s.entity_ids["Mara"])
    with pytest.raises(DomainError):
        await tools["read_document"].func(deps, "ent_other_world")
    assert (await tools["find_documents"].func(deps, "Mara")).find(s.entity_ids["Mara"]) >= 0

    # Legacy static aliases remain available when explicitly configured for static mode (§3.7).
    svc.config.context_strategy = "static"
    await svc.generate(s.world_id, prompt="Review the character documents.")
    static_tools = {t.name: t for t in loop.request.tools}
    static_deps = loop.request.deps
    assert "brass key" in await static_tools["read_wiki"].func(static_deps, s.entity_ids["Mara"])
    with pytest.raises(DomainError):
        await static_tools["read_wiki"].func(static_deps, "ent_other_world")
    assert (await static_tools["search_wiki"].func(static_deps, "Mara")).find(s.entity_ids["Mara"]) >= 0


async def test_prepare_reply_forwards_status_callback_to_the_loop_request(ctx):
    env, s, loop, _, svc = ctx
    async with transaction_scope():
        session = await svc.create_session(s.world_id)
    statuses: list[tuple[str, str, dict[str, str]]] = []
    await svc.prepare_reply(
        session.id, content="Develop the setting.", on_status=lambda msg, code, args: statuses.append((msg, code, args))
    )
    assert loop.request.on_tool_status is not None
    assert statuses == [
        ("Reading workspace", "reading_workspace", {}),
        ("Generating reply", "generating_reply", {}),
        ("Creating document", "creating_document", {}),
        ("Creating document", "creating_document", {"name": "Lighthouse"}),
    ]
    assert {t.name: t.status for t in loop.request.tools} == {
        "list_folder": "Finding documents",
        "find_documents": "Finding documents",
        "search_text": "Finding documents",
        "read_document": "Reading document",
        "get_proposal": "Reading proposal",
        "edit_document": "Editing document",
        "insert_text": "Editing document",
        "write_document": "Editing document",
        "create_document": "Creating document",
        "set_document_fields": "Updating document",
        "edit_tree": "Organizing directory",
        "set_workspace_fields": "Updating workspace",
        "view_changes": "Reviewing changes",
        "discard_changes": "Discarding changes",
    }

    svc.config.context_strategy = "static"
    await svc.prepare_reply(
        session.id, content="Develop the setting.", on_status=lambda msg, code, args: statuses.append((msg, code, args))
    )
    assert {t.name: t.status for t in loop.request.tools} == {
        "list_folder": "Finding documents",
        "find_documents": "Finding documents",
        "search_text": "Finding documents",
        "read_document": "Reading document",
        "get_proposal": "Reading proposal",
        "search_wiki": "Finding documents",
        "read_wiki": "Reading document",
    }


async def test_paged_tool_citations_keep_one_short_excerpt_per_document(ctx):
    env, s, loop, _, svc = ctx
    from fireside.world.service.entities import EntityService

    svc.config.context_strategy = "static"
    async with transaction_scope():
        large = await (await env.load(EntityService)).create_entity(
            s.world_id, name="Chronicle", body_markdown="Beginning" + "A" * 12500 + "End"
        )

    async def run(request, capture):
        read = next(t for t in request.tools if t.name == "read_wiki")
        first = await read.func(request.deps, large.id, 0)
        second = await read.func(request.deps, large.id, 12000)
        assert "Beginning" in first and "End" in second
        return LoopResult(
            output=AuthoringOutput(answer="Read both sections.", citation_ids=(large.id,)),
            requests=1,
            usage=None,
            messages_json=None,
        )

    loop.run = run
    async with transaction_scope():
        session = await svc.create_session(s.world_id)
    result = await svc.prepare_reply(session.id, content="Read the entire chronicle.", mode="ask")
    [citation] = result.citations
    assert citation.id == large.id and citation.excerpt == large.body_markdown[:200]


async def test_max_context_chars_bounds_static_only_and_not_progressive(ctx):
    env, seeded, loop, _, service = ctx
    from fireside.world.service.entities import EntityService

    async with transaction_scope():
        entity = await (await env.load(EntityService)).create_entity(
            seeded.world_id, name="Complete chronicle", body_markdown="Full text" * 16000
        )

    # Progressive (default) is NOT bounded by max_context_chars even when set to the minimum 4,000.
    service.config.max_context_chars = 4000
    proposal = await service.generate(seeded.world_id, entity_id=entity.id, prompt="Edit the ending.")
    assert proposal.operations and len(loop.calls) == 1
    assert len(loop.request.prompt) < 4000

    # Static fallback still enforces max_context_chars before invoking the model.
    loop.calls.clear()
    service.config.context_strategy = "static"
    service.config.max_context_chars = 60000
    with pytest.raises(DomainError, match="exceeds the available authoring context"):
        await service.generate(seeded.world_id, entity_id=entity.id, prompt="Edit the ending.")
    assert not loop.calls


async def test_author_can_review_and_apply_a_folder_move(ctx):
    from fireside_models.world import TreeNode

    env, seeded, loop, _, service = ctx
    service.config.context_strategy = "static"
    doc_id = seeded.entity_ids["Tavern"]
    original = (await service.snapshot(seeded.world_id)).world.file_tree
    tree = (
        TreeNode(id="places", kind="folder", name="Places"),
        *(node.model_copy(update={"parent_id": "places"}) if node.id == doc_id else node for node in original),
    )
    loop.output = AuthoringOutput(
        answer="Move the tavern", operations=(Operation(action="replace_tree", file_tree=tree),)
    )
    proposal = await service.generate(seeded.world_id, prompt="Group locations")
    request = GenerationRequest.model_validate_json(loop.request.prompt)
    assert request.file_tree == original and not request.file_tree_truncated
    async with transaction_scope():
        await service.save_proposal(proposal)
        await service.apply(proposal.id)
    assert tree == (await service.snapshot(seeded.world_id)).world.file_tree


async def test_static_fallback_retains_directory_and_excerpt_fitting_when_tools_unsupported(ctx):
    from fireside.world.service.entities import EntityService
    from fireside.world.service.worlds import WorldService
    from fireside_models.world import TreeNode

    env, seeded, loop, _, service = ctx
    # Keep default progressive strategy; disable tool support on the gateway to trigger static(fallback).
    assert service.config.context_strategy == "progressive"
    service.agent_host.gateway.supports_tools = lambda spec: False  # type: ignore[attr-defined]

    # Small workspace: full file_tree preserved, no tools bound, prefilled sources present.
    proposal = await service.generate(seeded.world_id, prompt="Add a lighthouse.")
    assert proposal.operations
    assert loop.request.tools == ()
    assert loop.request.output_type is AuthoringOutput
    small_req = GenerationRequest.model_validate_json(loop.request.prompt)
    assert small_req.file_tree and not small_req.file_tree_truncated
    assert any(s.id == seeded.entity_ids["Mara"] for s in small_req.sources)

    # Large directory exceeding static fallback budget: _fit_file_tree truncates cleanly without 400.
    entity_svc = await env.load(EntityService)
    world_svc = await env.load(WorldService)
    async with transaction_scope():
        extra_nodes = list((await world_svc.get_world(seeded.world_id)).file_tree)
        for idx in range(45):
            created = await entity_svc.create_entity(
                seeded.world_id, name=f"Archive Entry {idx}", body_markdown="Lore excerpt " * 120
            )
            extra_nodes.append(TreeNode(id=created.id, kind="file"))
        # Deduplicate tree nodes while preserving order.
        seen_ids: set[str] = set()
        deduped = tuple(n for n in extra_nodes if not (n.id in seen_ids or seen_ids.add(n.id)))
        await world_svc.update_world(seeded.world_id, file_tree=deduped)

    service.config.max_context_chars = 6000
    fallback_proposal = await service.generate(seeded.world_id, prompt="Add a lighthouse.")
    assert fallback_proposal.operations
    assert loop.request.tools == ()
    large_req = GenerationRequest.model_validate_json(loop.request.prompt)
    assert large_req.file_tree_truncated is True
    assert len(loop.request.prompt) <= service.config.max_context_chars
