"""Tool contracts: one portable argument schema per tool, the tools capability upfront and errors the model reads."""

from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest
from fireside_llmkit.deepseek import DeepSeekBetaJsonSchemaTransformer
from pydantic_ai.profiles.openai import OpenAIJsonSchemaTransformer
from pydantic_ai.providers.anthropic import AnthropicJsonSchemaTransformer

from fireside_agents.host import AgentHost
from fireside_agents.service.conversations import FiresideConversationStore
from fireside_agents.loop import LoopTool
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_agents.tools import TurnDeps, define_tool
from fireside_agents.templates import ConfigTemplateSource
from fireside_agents.config import AgentsConfig
from fireside_agents.service.traces import RepoTraceSink
from fireside_authoring.config import AuthoringConfig
from fireside_authoring.service.authoring import AuthoringService
from fireside_authoring.service.tools import AuthoringTools
from fireside_authoring.web_search import WebSearch
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_models.authoring import Citation, SearchCapabilities
from fireside_models.llm import CallContext, UsageQuery
from fireside_play.service.agent_tools import TurnTools
from fireside_store.orm.session import close_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_kernel.errors import ValidationError
from tests.support.env import make_env, seed

API = "/api/v1"
STRICT_TRANSFORMERS = {
    "openai": OpenAIJsonSchemaTransformer,
    "deepseek_beta": DeepSeekBetaJsonSchemaTransformer,
    "anthropic": AnthropicJsonSchemaTransformer,
}


#: A game's document types as the rule tools order them: its documents' types by key, then rule.
DOC_TYPES = ("character", "creature", "item", "text", "rule")


def _turn_catalogue(role: str, doc_types: tuple[str, ...] = ()) -> tuple[LoopTool, ...]:
    # A catalogue only binds the tool methods and the game's document types, so it needs no table behind it.
    tools = object.__new__(TurnTools)
    tools.role, tools.doc_types = role, doc_types
    return tools.catalogue()


#: The tools whose doc_type takes a game's document types as its enum.
TYPED = ("search_docs", "list_docs")


def _typed(role: str, name: str, doc_types: tuple[str, ...]) -> LoopTool:
    return next(tool for tool in _turn_catalogue(role, doc_types) if tool.name == name)


CATALOGUE = [
    *((f"{role}.{tool.name}", tool) for role in ("director", "gm", "seat") for tool in _turn_catalogue(role)),
    # The typed tools once more with a game's document types as the enum of doc_type: several, and a single one.
    *(
        (f"{role}.{name}[{'|'.join(types)}]", _typed(role, name, types))
        for role in ("director", "gm")
        for name in TYPED
        for types in (DOC_TYPES, ("text",))
    ),
    *((f"authoring.{tool.name}", tool) for tool in object.__new__(AuthoringTools).library(edit=True)),
]


def _nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child)


def _assert_refs_resolve(schema: dict) -> None:
    defs = schema.get("$defs", {})
    for node in _nodes(schema):
        if "$ref" in node:
            assert node["$ref"].removeprefix("#/$defs/") in defs, node["$ref"]


def _assert_beta_strict(schema: dict) -> None:
    for node in _nodes(schema):
        assert "$ref" not in node and "$defs" not in node, node
        if node.get("type") == "object":
            assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"]), node


def assert_portable(tool: LoopTool) -> None:
    """The advertised root schema is closed, its references resolve, and every strict transformer accepts it."""
    schema = tool.parameters
    assert schema["type"] == "object" and schema["additionalProperties"] is False, schema
    _assert_refs_resolve(schema)
    for transformer in STRICT_TRANSFORMERS.values():
        _assert_refs_resolve(transformer(tool.parameters, strict=True).walk())
    _assert_beta_strict(DeepSeekBetaJsonSchemaTransformer(tool.parameters, strict=True).walk())


@pytest.mark.parametrize(("label", "tool"), CATALOGUE, ids=[label for label, _ in CATALOGUE])
def test_every_tool_advertises_one_portable_argument_schema(label, tool):
    assert_portable(tool)


def test_public_roll_fields_and_speaker_labels_identify_their_audience():
    handoff = _typed("gm", "handoff", DOC_TYPES).parameters
    assert "never a concealed name or alias" in handoff["properties"]["speakers"]["description"]
    for fields in (
        handoff["$defs"]["RollSpec"]["properties"],
        _typed("gm", "roll_dice", DOC_TYPES).parameters["properties"],
    ):
        for key in ("reason", "basis"):
            description = fields[key]["description"]
            assert "everyone on scene sees this before rolling" in description
            assert "Omit private traits even when they affect the odds" in description
        basis = fields["basis"]["description"]
        assert basis.startswith("The public calculation behind the formula.")
        assert "only the net modifier or odds" in basis
        assert "hidden enemy or object stats" in basis
        assert "the roller's own modifiers" not in basis
        assert "private reasons for the odds" in fields["private_outcome"]["description"]


def test_secret_rolls_keep_the_full_calculation_with_the_host():
    secret = _typed("gm", "roll_dice", DOC_TYPES).parameters["properties"]["secret"]["description"]
    assert "Players learn only that you rolled" in secret
    assert "reason and basis stay with the host" in secret
    assert "full calculation" in secret and "audit the odds" in secret


def test_calculate_requires_item_checks_before_committing_the_effect():
    manual = " ".join(_typed("gm", "calculate", DOC_TYPES).description.split())
    assert "read the item's entry and resolve any required check" in manual
    assert "even if the target offers no resistance" in manual
    assert "An entry you have already read, or an item without one, needs no new lookup." in manual


def test_the_public_end_handoff_keeps_the_narration_language():
    outcome = _typed("gm", "handoff", DOC_TYPES).parameters["properties"]["outcome"]
    assert "published after your final narration" in outcome["description"]
    assert "in the current table language" in outcome["description"]


@pytest.mark.parametrize("types", [DOC_TYPES, ("text",)], ids=["several", "one"])
@pytest.mark.parametrize("name", TYPED)
@pytest.mark.parametrize("provider", list(STRICT_TRANSFORMERS))
def test_every_strict_provider_receives_a_games_doc_types_as_the_enum_of_doc_type(provider, name, types):
    strict = STRICT_TRANSFORMERS[provider](_typed("gm", name, types).parameters, strict=True).walk()
    values, null = strict["properties"]["doc_type"]["anyOf"]
    # The game's keys in their order, and null for a search or listing of every type.
    assert (values["enum"], null) == (list(types), {"type": "null"})


@pytest.mark.parametrize("provider", list(STRICT_TRANSFORMERS))
def test_every_strict_provider_receives_the_bounds_of_a_listing_page(provider):
    strict = STRICT_TRANSFORMERS[provider](_typed("gm", "list_docs", DOC_TYPES).parameters, strict=True).walk()
    offset, limit = strict["properties"]["offset"], strict["properties"]["limit"]
    assert offset["type"] == limit["type"] == "integer"
    # As schema keywords where the provider enforces them, otherwise spelled out in the description.
    if provider == "anthropic":
        assert "minimum: 0" in offset["description"]
        assert "maximum: 50, minimum: 1" in limit["description"]
    else:
        assert (offset["minimum"], limit["minimum"], limit["maximum"]) == (0, 1, 50)


def test_the_rule_sandbox_tool_meets_the_same_contract(client, monkeypatch):
    captured: list[LoopTool] = []
    run = PydanticAiLoop.run

    async def capture(self, request, observed):
        captured.extend(request.tools)
        return await run(self, request, observed)

    monkeypatch.setattr(PydanticAiLoop, "run", capture)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("House/rule.md", "---\nsystem: house-rules\ntitle: House Rules\n---\n")
        archive.writestr("House/Play/Checks.md", "---\nattributes: {core: true}\n---\nRoll a die.")
    imported = client.post(f"{API}/rules/import", files={"file": ("house.zip", data.getvalue(), "application/zip")})
    assert imported.status_code == 201, imported.text
    wid = client.post(f"{API}/worlds", json={"name": "Example", "rules": "house-rules"}).json()["id"]
    eid = client.post(f"{API}/worlds/{wid}/entities", json={"name": "Skiff", "attributes": {"speed": 8}}).json()["id"]
    tested = client.post(f"{API}/rules/house-rules/ai-test", json={"entity_id": eid, "prompt": "Review this sample."})
    assert tested.status_code == 200, tested.text
    [tool] = captured
    assert tool.name == "calculate"
    assert_portable(tool)


class _NoSearch:
    def capabilities(self) -> SearchCapabilities:
        return SearchCapabilities(provider="none", available=False, label="None")

    async def search(self, query: str) -> tuple[Citation, ...]:
        raise AssertionError("no web search in this test")


def _completion(call_id: str, name: str, arguments: dict) -> dict:
    call = {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
    return {
        "id": f"completion-{call_id}",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "deepseek-v4-flash",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    }


@pytest.fixture
async def deepseek_authoring(tmp_path):
    """The authoring service on a DeepSeek beta endpoint declared with tools; HTTP answers come from a script."""
    env = await make_env(tmp_path)
    seeded = await seed(env)
    requests: list[dict] = []
    script: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        assert len(requests) <= len(script), json.dumps(body["messages"][-2:])
        name, arguments = script[len(requests) - 1]
        return httpx.Response(200, json=_completion(f"call-{len(requests)}", name, arguments))

    model_id = "ds:deepseek-v4-flash"
    gateway = build_gateway(
        LlmConfig(
            providers={"ds": ProviderConfig(kind="openai_compatible", base_url="https://api.deepseek.com/beta")},
            models={model_id: ModelConfig(provider="ds", model="deepseek-v4-flash", tools=True)},
            slots=ModelDefaults(default=model_id),
        ),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore({"ds": "dummy-deepseek-test-key"}),
        transport=httpx.MockTransport(handler),
    )
    spec = gateway.catalog.require(model_id)
    assert "tools" in spec.capabilities
    host = AgentHost(
        gateway,
        windows=await env.load(FiresideConversationStore),
        templates=ConfigTemplateSource(AgentsConfig()),
        traces=await env.load(RepoTraceSink),
    )
    env.container.bind_instance(AgentHost, host)
    env.container.bind_instance(AuthoringConfig, AuthoringConfig())
    env.container.bind_instance(WebSearch, _NoSearch())
    try:
        yield env, seeded, await env.load(AuthoringService), requests, script
    finally:
        await close_current_session()
        await env.db.dispose()


async def test_deepseek_beta_authoring_edits_reach_the_request_as_strict_tools(deepseek_authoring):
    env, seeded, service, requests, script = deepseek_authoring
    tavern = seeded.entity_ids["Tavern"]
    # A strict model sends every property, null for the ones it leaves unset.
    script[:] = [
        ("read_document", {"doc": tavern, "start_line": 1, "max_lines": 200, "start_column": 0}),
        (
            "edit_document",
            {
                "doc": tavern,
                "old_string": None,
                "new_string": None,
                "replace_all": False,
                "edits": [{"old_string": "an old ledger", "new_string": "a sealed ledger", "replace_all": False}],
            },
        ),
        ("list_folder", {"folder": "", "offset": 0}),
        (
            "edit_tree",
            {
                "operations": [
                    {"op": "create_folder", "name": "Places", "parent": "", "items": None, "to": None}
                    | {"before": None, "folder": None},
                    {"op": "move", "name": None, "parent": None, "items": [tavern], "to": "new_folder:1"}
                    | {"before": None, "folder": None},
                ]
            },
        ),
        ("final_result", {"answer": "Sealed the ledger and filed the tavern.", "citation_ids": [tavern]}),
    ]
    proposal = await service.generate(seeded.world_id, prompt="Seal the ledger and file the tavern under Places.")

    assert len(requests) == len(script)
    for body in requests:
        functions = {tool["function"]["name"]: tool["function"] for tool in body["tools"]}
        assert {"edit_document", "edit_tree", "create_document", "set_document_fields"} <= functions.keys()
        for function in functions.values():
            assert function["strict"] is True
            _assert_beta_strict(function["parameters"])
    replies = [m["content"] for body in requests[1:] for m in body["messages"][-1:] if m["role"] == "tool"]
    assert len(replies) == 4 and not any('"error"' in reply for reply in replies), replies
    assert [op.action for op in proposal.operations] == ["update_entity", "replace_tree"]
    assert "a sealed ledger" in proposal.operations[0].body_markdown
    places = next(node for node in proposal.operations[1].file_tree if node.name == "Places")
    assert next(node for node in proposal.operations[1].file_tree if node.id == tavern).parent_id == places.id


async def test_a_failed_tool_call_reaches_the_model_with_its_original_error(deepseek_authoring):
    env, seeded, service, requests, script = deepseek_authoring
    invalid = {"name": "Lighthouse", "doc_type": "text", "content": "", "folder": "", "summary": ""}
    script[:] = [
        ("create_document", invalid | {"aliases": None, "attributes": '{"hp": 12'}),
        ("create_document", invalid | {"aliases": None, "attributes": '{"hp": 12}'}),
        ("final_result", {"answer": "Added the lighthouse.", "citation_ids": []}),
    ]
    proposal = await service.generate(seeded.world_id, prompt="Add a lighthouse.")

    failed = requests[1]["messages"][-1]
    assert failed["role"] == "tool" and json.loads(failed["content"])["error"].startswith(
        "Tool create_document failed with invalid arguments (1 error):\n- attributes: Invalid JSON"
    )
    assert "type=json_invalid" in failed["content"]
    [created] = proposal.operations
    assert created.action == "create_entity" and created.name == "Lighthouse" and created.attributes == {"hp": 12}


async def test_a_tool_less_model_is_refused_before_any_request_or_usage_record(deepseek_authoring):
    env, seeded, service, requests, script = deepseek_authoring
    host = service.agent_host
    catalog = host.gateway.catalog
    plain = catalog.require("ds:deepseek-v4-flash").model_copy(update={"id": "ds:plain", "capabilities": frozenset()})
    catalog._specs[plain.id] = plain
    host.gateway.router.set_defaults(ModelDefaults(default="ds:plain"))
    reason = {"reason": "tools_unsupported", "model": "ds:plain", "capability": "tools"}
    with pytest.raises(ValidationError) as authoring:
        await service.generate(seeded.world_id, prompt="Add a lighthouse.")
    assert authoring.value.details == reason

    async def look(deps: TurnDeps) -> str:
        """Look around."""
        return "A quiet harbor."

    # AI hosting meets the same check in the loop itself, before the metered call.
    gm = await host.instance("gm", "gm_turn")
    with pytest.raises(ValidationError) as hosting:
        await gm.run(
            prompt="Begin.",
            instructions="Run the table.",
            output_type=str,
            ctx=CallContext(),
            tools=(define_tool(look),),
        )
    assert hosting.value.details == reason
    assert requests == []
    assert await env.repos.usage.list(UsageQuery(), limit=10) == []
