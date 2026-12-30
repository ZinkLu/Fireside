"""Verify DeepSeek request fields using a mock HTTP transport."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Literal

import httpx
import pytest
from tests.support.metered import run_metered
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_kernel.errors import ValidationError as DomainValidationError
from fireside_llmkit.deepseek import DeepSeekBetaJsonSchemaTransformer
from fireside_models.llm import CallContext, Purpose
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside_llm import _pai
from pydantic import BaseModel, Field, ValidationError
from pydantic_ai import Agent, Tool, ToolOutput


class Reply(BaseModel):
    speech: str = Field(max_length=240)


class SearchHit(BaseModel):
    path: str
    excerpt: str


class SearchReply(BaseModel):
    selected: SearchHit | None = None
    results: list[SearchHit]


def tool_response(model: str, name: str, arguments: dict, call_id: str) -> dict:
    return {
        "id": f"completion-{call_id}",
        "object": "chat.completion",
        "created": 1700000000,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(arguments)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
    }


def compatible_gateway(
    make_gateway, base_url, model_name, handler, context_window=None, *, thinking=None, reasoning_effort=None
):
    model_id = f"custom-cloud:{model_name}"
    config = LlmConfig(
        thinking=thinking,
        providers={"custom-cloud": ProviderConfig(kind="openai_compatible", base_url=base_url, local=False)},
        models={
            model_id: ModelConfig(
                provider="custom-cloud",
                model=model_name,
                tools=True,
                context_window=context_window,
                reasoning_effort=reasoning_effort,
            )
        },
        slots=ModelDefaults(default=model_id),
    )
    gateway = make_gateway(
        config,
        secrets=InMemorySecretsStore({"custom-cloud": "dummy-deepseek-test-key"}),
        transport=httpx.MockTransport(handler),
    )
    return gateway


@pytest.mark.parametrize("model_name", ["deepseek-flash", "deepseek-v4-pro"])
@pytest.mark.parametrize(
    "base_url",
    [
        "https://api.deepseek.com",
        "https://api.deepseek.com/v1",
        "https://api.deepseek.com/beta-other",
        "https://api.deepseek.com/v1/beta",
    ],
)
async def test_deepseek_wire_fields_on_every_tool_round(make_gateway, model_name, base_url):
    requests = []
    tool_calls = []

    def handler(request):
        body = json.loads(request.content)
        requests.append((request, body))
        if len(requests) == 1:
            return httpx.Response(200, json=tool_response(model_name, "lookup_setting", {}, "lookup-1"))
        result_tool = next(t["function"]["name"] for t in body["tools"] if t["function"]["name"] != "lookup_setting")
        return httpx.Response(
            200, json=tool_response(model_name, result_tool, {"speech": "The door is locked."}, "reply-1")
        )

    def lookup_setting() -> str:
        tool_calls.append("lookup_setting")
        return "The door is locked."

    gateway = compatible_gateway(make_gateway, base_url, model_name, handler)
    async with gateway.metered(
        Purpose.seat_turn, CallContext(game_id="gam_1"), output_model=Reply, max_tokens=257
    ) as metering:
        agent = Agent(metering.model, output_type=metering.output_spec(Reply), tools=[lookup_setting])
        settings = {
            **metering.settings,
            "extra_body": {"client_tag": "preserved"},
        }
        result = await agent.run("Check the door and report its condition.", model_settings=settings)

    assert result.output == Reply(speech="The door is locked.")
    assert tool_calls == ["lookup_setting"]
    assert len(requests) == 2
    for request, body in requests:
        assert str(request.url) == f"{base_url}/chat/completions"
        assert request.headers["authorization"] == "Bearer dummy-deepseek-test-key"
        assert body["model"] == model_name
        assert body["max_tokens"] == 257
        assert "max_completion_tokens" not in body
        assert "thinking" not in body
        assert "reasoning_effort" not in body
        assert "prompt_cache_key" not in body
        assert body["client_tag"] == "preserved"
        assert all("strict" not in tool["function"] for tool in body["tools"])
        assert "response_format" not in body
    assert any(message["role"] == "tool" for message in requests[1][1]["messages"])


async def test_deepseek_forwards_thinking_only_when_explicitly_configured(make_gateway):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        tool = body["tools"][0]["function"]["name"]
        return httpx.Response(200, json=tool_response("deepseek-flash", tool, {"speech": "Locked."}, "reply-1"))

    gateway = compatible_gateway(make_gateway, "https://api.deepseek.com/v1", "deepseek-flash", handler, thinking=False)
    output, _ = await run_metered(gateway, Purpose.seat_turn, "Check the door.", ctx=CallContext(), output_model=Reply)
    assert output == Reply(speech="Locked.")
    assert bodies[0]["thinking"] == {"type": "disabled"}
    assert "max_tokens" not in bodies[0] and "max_completion_tokens" not in bodies[0]


@pytest.mark.parametrize("base_url", ["https://api.deepseek.com/v1", "https://api.deepseek.com/beta"])
@pytest.mark.parametrize("thinking", [None, False, True])
async def test_deepseek_never_receives_a_declared_reasoning_effort(make_gateway, base_url, thinking):
    """DeepSeek's API takes the thinking switch: an effort on the entry leaves the request as it was."""
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        tool = body["tools"][0]["function"]["name"]
        return httpx.Response(200, json=tool_response("deepseek-flash", tool, {"speech": "Locked."}, "reply-1"))

    for effort in (None, "none", "low"):
        gateway = compatible_gateway(
            make_gateway, base_url, "deepseek-flash", handler, thinking=thinking, reasoning_effort=effort
        )
        assert gateway.reasoning_effort(Purpose.gm_turn, gateway.catalog.require("custom-cloud:deepseek-flash")) is None
        await run_metered(gateway, Purpose.gm_turn, "Check the door.", ctx=CallContext(), output_model=Reply)
    assert bodies[0] == bodies[1] == bodies[2] and "reasoning_effort" not in bodies[0]
    switch = {None: None, False: {"type": "disabled"}, True: {"type": "enabled"}}[thinking]
    assert bodies[0].get("thinking") == switch


def schema_nodes(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from schema_nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from schema_nodes(child)


async def test_deepseek_native_schema_setting_still_uses_supported_tool_protocol(make_gateway):
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        tool = body["tools"][0]["function"]["name"]
        return httpx.Response(
            200, json=tool_response("deepseek-flash", tool, {"speech": "The door is locked."}, "reply")
        )

    model_id = "custom-cloud:deepseek-flash"
    config = LlmConfig(
        model=model_id,
        providers={"custom-cloud": ProviderConfig(kind="openai_compatible", base_url="https://api.deepseek.com/v1")},
        models={model_id: ModelConfig(provider="custom-cloud", model="deepseek-flash", json_schema=True, tools=False)},
    )
    gateway = make_gateway(
        config,
        secrets=InMemorySecretsStore({"custom-cloud": "dummy-deepseek-test-key"}),
        transport=httpx.MockTransport(handler),
    )
    async with gateway.metered(Purpose.gm_turn, CallContext(), output_model=Reply) as metering:
        # Tool capability comes from the model's catalog entry alone; the DeepSeek host grants none of its own.
        assert not gateway.supports_tools(metering.spec)
        agent = Agent(metering.model, output_type=metering.output_spec(Reply))
        result = await agent.run("Check the door.", model_settings=metering.settings)
    assert result.output.speech == "The door is locked."
    assert len(requests) == 1 and "response_format" not in requests[0]


def assert_beta_schema(schema):
    for node in schema_nodes(schema):
        assert not {"minLength", "maxLength", "minItems", "maxItems", "default", "const"}.intersection(node)
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
        assert "$ref" not in node and "$defs" not in node
        for case in node.get("anyOf", []):
            assert isinstance(case["type"], str)


@pytest.mark.parametrize("base_url", ["https://api.deepseek.com/beta", "https://api.deepseek.com/beta/"])
async def test_deepseek_beta_all_tools_strict_with_nested_output(make_gateway, base_url):
    schema = SearchReply
    requests, tool_calls = [], []
    original_schema = schema.model_json_schema()
    result_args = {"selected": None, "results": [{"path": "Gate", "excerpt": "The gate is locked."}]}

    def handler(request):
        body = json.loads(request.content)
        requests.append((request, body))
        if len(requests) == 1:
            return httpx.Response(
                200,
                json=tool_response(
                    "deepseek-flash",
                    "lookup_setting",
                    {
                        "query": "door",
                        "kind": "known",
                        "value": 1,
                        "selected": None,
                        "limit": 2,
                    },
                    "lookup-1",
                ),
            )
        name = next(t["function"]["name"] for t in body["tools"] if t["function"]["name"] != "lookup_setting")
        return httpx.Response(200, json=tool_response("deepseek-flash", name, result_args, "reply-1"))

    def lookup_setting(
        query: str, kind: Literal["known"], value: str | int | bool, selected: SearchHit | None = None, limit: int = 2
    ) -> str:
        tool_calls.append((query, kind, value, selected, limit))
        return "The door is locked."

    gateway = compatible_gateway(make_gateway, base_url, "deepseek-flash", handler)
    async with gateway.metered(
        Purpose.seat_turn, CallContext(game_id="gam_1"), output_model=schema, max_tokens=257
    ) as metering:
        # Even explicit per-tool opt-outs cannot produce a mixed strict/non-strict beta request.
        agent = Agent(
            metering.model, output_type=ToolOutput(schema, strict=False), tools=[Tool(lookup_setting, strict=False)]
        )
        result = await agent.run("Check the door and report its condition.", model_settings=metering.settings)

    assert result.output == schema.model_validate(result_args)
    assert tool_calls == [("door", "known", 1, None, 2)]
    assert len(requests) == 2
    assert schema.model_json_schema() == original_schema
    for request, body in requests:
        assert str(request.url) == f"{base_url.rstrip('/')}/chat/completions"
        assert body["max_tokens"] == 257 and "max_completion_tokens" not in body
        assert "thinking" not in body
        assert "reasoning_effort" not in body and "response_format" not in body
        functions = {tool["function"]["name"]: tool["function"] for tool in body["tools"]}
        assert set(functions) == {"lookup_setting", "final_result"}
        for function in functions.values():
            assert function["strict"] is True
            assert_beta_schema(function["parameters"])
        lookup = functions["lookup_setting"]["parameters"]["properties"]
        assert lookup["kind"]["enum"] == ["known"]
        assert {case["type"] for case in lookup["value"]["anyOf"]} == {"string", "integer", "boolean"}
        assert {"type": "null"} in lookup["selected"]["anyOf"]
        final_schema = functions["final_result"]["parameters"]
        assert final_schema["properties"]["results"]["items"]["type"] == "object"
        selected = final_schema["properties"]["selected"]["anyOf"]
        assert [case["type"] for case in selected] == ["object", "null"]
        assert set(selected[0]["properties"]) == set(SearchHit.model_fields)


async def run_beta_schema_tool(make_gateway, schema, requests, *, context_window=None):
    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(200, json=tool_response("deepseek-flash", "final_result", {"speech": "Okay."}, "reply-1"))

    def inspect_value(**kwargs) -> str:
        return "Okay."

    gateway = compatible_gateway(
        make_gateway, "https://api.deepseek.com/beta", "deepseek-flash", handler, context_window=context_window
    )
    tool = Tool.from_schema(inspect_value, "inspect_value", "Inspect supplied value", schema)
    async with gateway.metered(
        Purpose.seat_turn, CallContext(game_id="gam_1"), output_model=Reply, max_tokens=1
    ) as metering:
        agent = Agent(metering.model, output_type=metering.output_spec(Reply), tools=[tool])
        return await agent.run("Answer.", model_settings=metering.settings)


async def test_deepseek_beta_ref_site_annotations_and_constraints_survive_sdk_inlining(make_gateway):
    schema = {
        "type": "object",
        "properties": {
            "code": {"$ref": "#/$defs/Code", "description": "reference site", "maxLength": 5},
            "other_code": {"$ref": "#/$defs/Code"},
        },
        "required": ["code", "other_code"],
        "$defs": {"Code": {"type": "string", "description": "definition", "pattern": "^[A-Z]+$", "minLength": 2}},
    }
    original = deepcopy(schema)
    requests = []
    await run_beta_schema_tool(make_gateway, schema, requests)
    parameters = next(
        tool["function"]["parameters"] for tool in requests[0]["tools"] if tool["function"]["name"] == "inspect_value"
    )
    assert_beta_schema(parameters)
    code = parameters["properties"]["code"]
    assert code["type"] == "string" and code["pattern"] == "^[A-Z]+$"
    assert all(note in code["description"] for note in ("definition", "reference site", "minLength=2", "maxLength=5"))
    other = parameters["properties"]["other_code"]
    assert other["type"] == "string" and other["pattern"] == code["pattern"]
    assert "reference site" not in other["description"] and "maxLength=5" not in other["description"]
    assert schema == original
    assert DeepSeekBetaJsonSchemaTransformer(parameters, strict=True).walk() == parameters


class TitledChild(BaseModel):
    name: str


class TitledReply(BaseModel):
    child: TitledChild = Field(title="Child slot")


async def test_deepseek_beta_ref_site_title_annotation_is_not_a_constraint_conflict(make_gateway):
    original = TitledReply.model_json_schema()
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(
            200, json=tool_response("deepseek-flash", "final_result", {"child": {"name": "Mara"}}, "reply-1")
        )

    gateway = compatible_gateway(make_gateway, "https://api.deepseek.com/beta", "deepseek-flash", handler)
    output, _ = await run_metered(
        gateway,
        Purpose.seat_turn,
        "Answer.",
        ctx=CallContext(game_id="gam_1"),
        output_model=TitledReply,
    )
    assert output == TitledReply(child=TitledChild(name="Mara"))
    schema = bodies[0]["tools"][0]["function"]["parameters"]
    assert_beta_schema(schema)
    assert schema["properties"]["child"]["type"] == "object"
    assert schema["properties"]["child"]["required"] == ["name"]
    assert all("title" not in node for node in schema_nodes(schema))
    assert TitledReply.model_json_schema() == original


@pytest.mark.parametrize(
    "schema, reason",
    [
        (
            {
                "type": "object",
                "properties": {"value": {"$ref": "#/$defs/Code", "pattern": ".*"}},
                "$defs": {"Code": {"type": "string", "pattern": "^[A-Z]+$"}},
            },
            "conflicting reference constraints",
        ),
        ({"type": "object", "properties": {"value": {"$ref": "#/$defs/Missing"}}}, "cannot resolve"),
        (
            {
                "type": "object",
                "properties": {"value": {"$ref": "#/$defs/Node"}},
                "$defs": {"Node": {"type": "object", "properties": {"child": {"$ref": "#/$defs/Node"}}}},
            },
            "recursive",
        ),
        (
            {"type": "object", "properties": {"value": {"anyOf": [{"enum": ["A"]}, {"type": "null"}]}}},
            "type on every union branch",
        ),
    ],
)
async def test_deepseek_beta_unrepresentable_refs_or_untyped_unions_stop_before_http(make_gateway, schema, reason):
    requests = []
    original = deepcopy(schema)
    with pytest.raises(ProviderError, match=reason) as rejected:
        await run_beta_schema_tool(make_gateway, schema, requests)
    assert rejected.value.code == ErrorCode.E_PROVIDER_REJECTED
    assert not requests and schema == original


class RecursiveReply(BaseModel):
    child: RecursiveReply | None = None


async def test_deepseek_beta_recursive_output_root_ref_stops_before_http(make_gateway):
    requests = []

    def handler(request):
        requests.append(request)
        raise AssertionError("recursive schema must not reach HTTP")

    gateway = compatible_gateway(make_gateway, "https://api.deepseek.com/beta", "deepseek-flash", handler)
    with pytest.raises(ProviderError, match="recursive"):
        await run_metered(
            gateway,
            Purpose.seat_turn,
            "Answer.",
            ctx=CallContext(game_id="gam_1"),
            output_model=RecursiveReply,
        )
    assert not requests


async def test_deepseek_beta_context_limit_counts_expanded_repeated_refs_before_http(make_gateway, monkeypatch):
    schema = {
        "type": "object",
        "properties": {f"item_{index}": {"$ref": "#/$defs/Item"} for index in range(8)},
        "$defs": {
            "Item": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Required explanation inside the quote." * 100},
                },
                "required": ["name"],
            }
        },
    }
    original = deepcopy(schema)
    expanded = DeepSeekBetaJsonSchemaTransformer(schema, strict=True).walk()
    raw_tokens = _pai.estimate_tokens(json.dumps(schema, ensure_ascii=False))
    expanded_tokens = _pai.estimate_tokens(json.dumps(expanded, ensure_ascii=False))
    window = (raw_tokens + expanded_tokens) // 2
    captured = []
    before = _pai.Metering.before_request

    def capture(metering, messages, parameters):
        assert parameters.function_tools[0].parameters_json_schema == expanded
        overhead = _pai.estimate_messages_tokens(_pai.flatten(messages), metering.spec.id)
        overhead += sum(
            _pai.estimate_tokens(json.dumps(tool.parameters_json_schema, ensure_ascii=False))
            for tool in parameters.output_tools
        )
        assert raw_tokens + overhead + metering.max_tokens < window
        captured.append(overhead + expanded_tokens)
        return before(metering, messages, parameters)

    monkeypatch.setattr(_pai.Metering, "before_request", capture)
    requests = []
    with pytest.raises(DomainValidationError) as caught:
        await run_beta_schema_tool(make_gateway, schema, requests, context_window=window)
    assert caught.value.details["reason"] == "context_overflow"
    assert caught.value.details["est_in"] == captured[0] > window
    assert not requests and schema == original


class BoundedReply(BaseModel):
    names: list[str] = Field(min_length=1, max_length=2)


async def test_deepseek_beta_unsupported_array_bounds_keep_local_validation(make_gateway):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(200, json=tool_response("deepseek-flash", "final_result", {"names": ["Mara"]}, "reply-1"))

    gateway = compatible_gateway(make_gateway, "https://api.deepseek.com/beta", "deepseek-flash", handler)
    result, _ = await run_metered(
        gateway,
        Purpose.seat_turn,
        "Answer.",
        ctx=CallContext(game_id="gam_1"),
        output_model=BoundedReply,
    )
    assert result == BoundedReply(names=["Mara"])
    parameters = bodies[0]["tools"][0]["function"]["parameters"]
    assert_beta_schema(parameters)
    assert "minItems=1" in parameters["properties"]["names"]["description"]
    assert "maxItems=2" in parameters["properties"]["names"]["description"]
    with pytest.raises(ValidationError):
        BoundedReply(names=[])
    with pytest.raises(ValidationError):
        BoundedReply(names=["Mara", "Quinn", "Oren"])
    with pytest.raises(ValidationError):
        Reply(speech="x" * 241)


class DynamicMappingReply(BaseModel):
    values: dict[str, str]


async def test_deepseek_beta_rejects_dynamic_mapping_before_http(make_gateway):
    requests = []

    def handler(request):
        requests.append(request)
        raise AssertionError("unsupported beta schema must not reach HTTP")

    gateway = compatible_gateway(make_gateway, "https://api.deepseek.com/beta", "deepseek-flash", handler)
    with pytest.raises(ProviderError, match="cannot represent this schema"):
        await run_metered(
            gateway,
            Purpose.seat_turn,
            "Answer.",
            ctx=CallContext(game_id="gam_1"),
            output_model=DynamicMappingReply,
        )
    assert requests == []


async def test_deepseek_beta_still_rejects_multiple_structured_objects_after_one_repair(make_gateway):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        arguments = {"selected": ["invalid"], "results": []}
        return httpx.Response(
            200, json=tool_response("deepseek-flash", "final_result", arguments, f"reply-{len(bodies)}")
        )

    gateway = compatible_gateway(make_gateway, "https://api.deepseek.com/beta", "deepseek-flash", handler)
    with pytest.raises(ProviderError) as caught:
        await run_metered(
            gateway,
            Purpose.seat_turn,
            "Answer.",
            ctx=CallContext(game_id="gam_1"),
            output_model=SearchReply,
        )
    assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert len(bodies) == 2
    assert all(body["tools"][0]["function"]["strict"] is True for body in bodies)


@pytest.mark.parametrize("host", ["local.test", "api.deepseek.com.example", "proxy.deepseek.com"])
@pytest.mark.parametrize("path", ["/v1", "/beta"])
async def test_other_compatible_hosts_keep_openai_wire_fields(make_gateway, host, path):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        name = body["tools"][0]["function"]["name"]
        return httpx.Response(200, json=tool_response(body["model"], name, {"speech": "Okay."}, "reply-1"))

    gateway = compatible_gateway(make_gateway, f"https://{host}{path}", "deepseek-flash", handler)
    result, _ = await run_metered(
        gateway,
        Purpose.seat_turn,
        "Answer.",
        ctx=CallContext(game_id="gam_1"),
        output_model=Reply,
        max_tokens=257,
    )

    assert result == Reply(speech="Okay.")
    assert len(bodies) == 1
    assert bodies[0]["max_completion_tokens"] == 257
    assert "max_tokens" not in bodies[0]
    assert "thinking" not in bodies[0]
    assert bodies[0]["tools"][0]["function"]["strict"] is True
