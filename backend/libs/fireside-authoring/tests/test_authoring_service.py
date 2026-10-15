"""创作助手用例：检索端口注入、角色模板接入、提案列表过滤与条件更新（HTTP 全流程见 backend/tests/test_authoring.py）。"""

from dataclasses import replace

import pytest
from fireside_agents.application import AgentTemplateService
from fireside_agents.host import AgentHost
from fireside_agents.loop import LoopResult, PrefixedToolNames
from fireside_authoring import AuthoringOutput, Citation, GenerationRequest, Operation, SearchCapabilities, WebSearch
from fireside_authoring.application import AuthoringService
from fireside_authoring.config import AuthoringConfig
from fireside_kernel.errors import DomainError
from fireside_kernel.ids import new_authoring_proposal_id
from fireside_llm import Message
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed
from fireside_world.domain.predicates import DEFAULT_REGISTRY, PredicateRegistry


class RecordingLoop:
    """记录中立工具循环请求并返回给定输出，不发真实模型请求。"""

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
        return LoopResult(output=self.output, requests=1, usage=None, messages_json=None)


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def capabilities(self) -> SearchCapabilities:
        return SearchCapabilities(provider="fake", available=True, label="假检索")

    async def search(self, query: str) -> tuple[Citation, ...]:
        self.queries.append(query)
        return (Citation(kind="web", id="web_1", label="资料", excerpt="港口资料", url="https://example.com/a"),)


@pytest.fixture
async def ctx(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    gateway = RecordingLoop(
        AuthoringOutput(answer="请审阅", operations=(Operation(action="create_entity", kind="place", name="灯塔"),))
    )
    search = FakeSearch()
    env.container.bind_instance(AgentHost, AgentHost(None, loop=gateway))
    env.container.bind_instance(AuthoringConfig, AuthoringConfig())
    env.container.bind_instance(PredicateRegistry, DEFAULT_REGISTRY)
    env.container.bind_instance(WebSearch, search)
    try:
        yield env, s, gateway, search, await env.load(AuthoringService)
    finally:
        await close_current_session()
        await env.db.dispose()


async def test_web_search_goes_through_the_injected_port_and_needs_an_explicit_query(ctx):
    env, s, gateway, search, svc = ctx
    with pytest.raises(DomainError):
        await svc.generate(s.world_id, prompt="补一座灯塔", web_search=True, search_query="  ")
    assert search.queries == [] and gateway.calls == []
    proposal = await svc.generate(s.world_id, prompt="补一座灯塔", web_search=True, search_query="灯塔 历史")
    assert search.queries == ["灯塔 历史"]
    request = GenerationRequest.model_validate_json(gateway.calls[0][1][-1].content)
    assert any(c.id == "web_1" for c in request.sources)
    assert any(c.kind == "web" for c in proposal.citations)
    assert svc.capabilities().provider == "fake"


async def test_model_and_system_prompt_come_from_the_authoring_assistant_template(ctx):
    env, s, gateway, _, svc = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="test:default", system_prompt="TEMPLATE_RULE")
    await svc.generate(s.world_id, prompt="补一座灯塔")
    purpose, messages, call_ctx = gateway.calls[-1]
    assert purpose == "authoring_generate" and call_ctx.model_override == "test:default"
    assert messages[0].role == "system" and messages[0].content.rstrip().endswith("TEMPLATE_RULE")


async def test_status_filter_runs_in_the_query_so_old_pending_proposals_stay_listed(ctx):
    env, s, _, _, svc = ctx
    pending = await svc.generate(s.world_id, prompt="补一座灯塔")
    async with transaction_scope():
        await svc.save_proposal(pending)
        for _ in range(101):  # 之后又有 101 份已处理的提案，最近 100 份里一份待审都没有
            await env.repos.authoring_proposals.add(replace(pending, id=new_authoring_proposal_id(), status="rejected"))
    listed = await svc.list_proposals(s.world_id, status="pending")
    assert [p.id for p in listed] == [pending.id]
    assert len(await svc.list_proposals(s.world_id)) == 100


async def test_proposal_writes_are_conditional_on_pending_status_and_revision(ctx):
    env, s, _, _, svc = ctx
    proposal = await svc.generate(s.world_id, prompt="补一座灯塔")
    async with transaction_scope():
        await svc.save_proposal(proposal)
        edited = await svc.update_proposal(proposal.id, operations=proposal.operations, expected_revision=0)
        assert edited.revision == 1
        stale = replace(edited, revision=2)
        assert not await env.repos.authoring_proposals.update_pending(stale, expected_revision=0)
        rejected = await svc.reject(proposal.id)
        assert not await env.repos.authoring_proposals.update_pending(
            replace(rejected, status="applied"), expected_revision=1
        )
    assert (await svc.get_proposal(proposal.id)).status == "rejected"


async def test_session_keeps_engine_and_model_when_template_changes(ctx):
    env, s, loop, _, svc = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", loop="codex", model="openai:test-model")
        session = await svc.create_session(s.world_id)
        await templates.update_template("authoring_assistant", loop="claude_sdk", model="anthropic:another-model")
    assert (session.loop, session.model) == ("codex", "openai:test-model")
    assert (await svc.get_session(session.id)).loop == "codex"
    selected = []
    resolve = svc.agent_host.loop_for

    def resolve_recorded(template):
        selected.append(template.loop)
        return resolve(template)

    svc.agent_host.loop_for = resolve_recorded
    prepared = await svc.prepare_reply(session.id, content="完善世界资料")
    assert selected[-1] == "codex"
    assert loop.request.ctx.model_override == "openai:test-model"
    assert {t.name for t in loop.request.tools} == {"search_wiki", "read_wiki", "list_stories", "read_story"}
    async with transaction_scope():
        await svc.save_reply(prepared)
        other = await svc.create_session(s.world_id, loop="pydantic_ai")
    assert other.loop == "pydantic_ai" and other.model is None


async def test_tools_read_full_profiles_and_branch_data_only_in_session_world(ctx):
    import json

    env, s, loop, _, svc = ctx
    await svc.generate(s.world_id, prompt="检查剧本与人物档案")
    tools = {t.name: t for t in loop.request.tools}
    deps = loop.request.deps
    result = await tools["read_wiki"].func(deps, s.entity_ids["张三"])
    assert "寡言，认死理" in result
    assert s.channel_id in await tools["list_stories"].func(deps)
    result = await tools["read_story"].func(deps, s.channel_id, s.branch_id)
    source = json.loads(result.split("\n已读完")[0])
    assert source["kind"] == "story" and "周衡是签字人之一" in source["excerpt"]
    with pytest.raises(DomainError):
        await tools["read_wiki"].func(deps, "ent_other_world")
    with pytest.raises(DomainError):
        await svc.authoring_reader.story("wld_other", s.channel_id, s.branch_id)
    with pytest.raises(DomainError):
        await tools["read_story"].func(deps, s.channel_id, "branch_other")
    assert (await tools["search_wiki"].func(deps, "张三")).find(s.entity_ids["张三"]) >= 0


async def test_prepare_reply_forwards_status_callback_to_the_loop_request(ctx):
    """on_status 透传：服务自己的阶段提示与工具的状态文字（经 LoopRequest.on_tool_status → 工具宿主）共用同一回调。"""
    env, s, loop, _, svc = ctx
    async with transaction_scope():
        session = await svc.create_session(s.world_id)
    statuses: list[str] = []
    await svc.prepare_reply(session.id, content="完善世界资料", on_status=statuses.append)
    assert loop.request.on_tool_status is not None
    assert statuses == ["正在读取世界资料…", "正在生成回复…"]
    assert {t.name: t.status for t in loop.request.tools} == {
        "search_wiki": "正在查找世界资料…",
        "read_wiki": "正在阅读词条…",
        "list_stories": "正在查看剧本列表…",
        "read_story": "正在阅读剧本…",
    }


async def test_session_on_a_removed_engine_follows_the_default_engine(ctx, caplog):
    """存量会话 loop = antigravity（D-069 移除的引擎）：列表与详情改报缺省引擎与模板型号，续聊照常（22 §4.2）。"""
    import logging

    from fireside_kernel.ids import new_authoring_session_id

    env, s, loop, _, svc = ctx
    templates = await env.load(AgentTemplateService)
    async with transaction_scope():
        await templates.update_template("authoring_assistant", model="test:default")
        current = await svc.create_session(s.world_id)
        stale = replace(current, id=new_authoring_session_id(), loop="antigravity", model="google:gemini-3.8-flash")
        await env.repos.authoring_sessions.add(stale)
    with caplog.at_level(logging.WARNING, logger="fireside_authoring.application.service"):
        listed = {x.id: x for x in await svc.list_sessions(s.world_id)}
        detail = (await svc.session_detail(stale.id)).session
    assert (listed[stale.id].loop, listed[stale.id].model) == ("pydantic_ai", "test:default")
    assert (detail.loop, detail.model) == ("pydantic_ai", "test:default")
    assert listed[current.id] == current  # 引擎还在的会话原样返回
    assert any("antigravity" in r.getMessage() for r in caplog.records)
    prepared = await svc.prepare_reply(stale.id, content="世界里有什么？", mode="ask")
    assert prepared.session.loop == "pydantic_ai" and loop.request.ctx.model_override == "test:default"


async def test_authoring_tools_share_the_host_limit_and_naming_check(ctx):
    """创作工具与角色工具共用宿主的每回合上限（AC-TOOL-05）；导入期自检的名字就是 library() 的名字（AC-TOOL-11）。"""
    from fireside_agents.config import AgentsConfig
    from fireside_agents.model import default_profile
    from fireside_agents.tool_host import ToolHost
    from fireside_agents.tools import ENOUGH, TurnDeps
    from fireside_authoring.application.tools import TOOL_NAMES, AuthoringTools
    from fireside_kernel.ids import ChannelId
    from fireside_llm import CallContext

    env, s, loop, _, svc = ctx
    tools = AuthoringTools(world_id=s.world_id, sources=(), reader=svc.authoring_reader)
    assert tuple(t.name for t in tools.library()) == TOOL_NAMES
    deps = TurnDeps(
        profile=replace(default_profile(ChannelId(""), "authoring_assistant"), max_tool_calls=1),
        ctx=CallContext(world_id=s.world_id),
        config=AgentsConfig(),
    )
    host = ToolHost(tools.library(), deps)
    assert not (await host.call("search_wiki", {"query": ""})).is_error
    reply = await host.call("list_stories", {})
    assert reply.text == ENOUGH and not reply.is_error
    assert [(r.name, r.error) for r in deps.tool_calls] == [("search_wiki", None), ("list_stories", "limit")]


async def test_paged_tool_citations_keep_all_read_excerpts(ctx):
    env, s, loop, _, svc = ctx
    from fireside_world.application import EntityService

    async with transaction_scope():
        large = await (await env.load(EntityService)).create_entity(
            s.world_id, kind="place", name="长卷", summary="起点" + "甲" * 12500 + "终点"
        )

    async def run(request, capture):
        read = next(t for t in request.tools if t.name == "read_wiki")
        first = await read.func(request.deps, large.id, 0)
        second = await read.func(request.deps, large.id, 12000)
        assert "起点" in first and "终点" in second
        return LoopResult(
            output=AuthoringOutput(answer="已读两段", citation_ids=(large.id,)),
            requests=1,
            usage=None,
            messages_json=None,
        )

    loop.run = run
    async with transaction_scope():
        session = await svc.create_session(s.world_id)
    result = await svc.prepare_reply(session.id, content="读完整份长卷", mode="ask")
    assert any("起点" in c.excerpt for c in result.citations)
    assert any("终点" in c.excerpt for c in result.citations)
