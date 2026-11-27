"""DeepSeek host detection and the strict tool schemas of its beta endpoint."""

from copy import deepcopy

import httpx2
import pytest
from fireside_llmkit.deepseek import (
    DeepSeekBetaChatModel,
    DeepSeekBetaJsonSchemaTransformer,
    deepseek_chat_model,
    is_deepseek_url,
)
from openai import AsyncOpenAI
from pydantic import BaseModel
from pydantic_ai.exceptions import UserError
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.tools import ToolDefinition

BETA = "https://api.deepseek.com/beta"


def strict(schema: dict) -> dict:
    return DeepSeekBetaJsonSchemaTransformer(schema, strict=True).walk()


def obj(**properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties)}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://api.deepseek.com", True),
        ("https://api.deepseek.com/beta", True),
        ("http://API.DeepSeek.com:8443/v1", True),
        ("https://deepseek.com", False),
        ("https://proxy.api.deepseek.com/beta", False),
        ("https://gateway.acme.example/api.deepseek.com", False),
        ("", False),
    ],
)
def test_deepseek_is_recognized_by_its_api_host(url, expected):
    assert is_deepseek_url(url) is expected


def test_references_are_inlined_with_both_descriptions():
    schema = {
        **obj(code={"$ref": "#/$defs/Code", "description": "Reference site."}),
        "$defs": {"Code": {"type": "string", "description": "Definition.", "pattern": "^[A-Z]+$"}},
    }
    original = deepcopy(schema)
    out = strict(schema)
    assert schema == original
    assert out == {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Definition.\nReference site.", "pattern": "^[A-Z]+$"}
        },
        "required": ["code"],
        "additionalProperties": False,
    }
    assert strict(out) == out


def test_a_differing_title_at_the_reference_site_is_dropped():
    schema = {**obj(code={"$ref": "#/$defs/Code", "title": "Other"}), "$defs": {"Code": {"type": "string"}}}
    assert strict(schema)["properties"]["code"] == {"type": "string"}


def test_unsupported_bounds_move_into_the_description_and_const_becomes_enum():
    schema = obj(
        code={"type": "string", "minLength": 2, "maxLength": 5, "description": "Code"},
        tags={"type": "array", "items": {"type": "string"}, "minItems": 1},
        kind={"type": "string", "const": "fixed"},
    )
    properties = strict(schema)["properties"]
    assert properties["code"] == {"type": "string", "description": "Code (minLength=2, maxLength=5)"}
    assert properties["tags"] == {"type": "array", "items": {"type": "string"}, "description": "minItems=1"}
    assert properties["kind"] == {"type": "string", "enum": ["fixed"]}


class Node(BaseModel):
    name: str
    children: list["Node"]


class Scores(BaseModel):
    by_name: dict[str, int]


@pytest.mark.parametrize(
    ("schema", "reason"),
    [
        (
            {
                **obj(code={"$ref": "#/$defs/Code", "pattern": "^[a-z]+$"}),
                "$defs": {"Code": {"type": "string", "pattern": "^[A-Z]+$"}},
            },
            "conflicting reference constraints",
        ),
        (obj(code={"$ref": "#/$defs/Missing"}), "cannot resolve this local schema reference"),
        (Node.model_json_schema(), "recursive schema reference"),
        (obj(value={"anyOf": [{"type": "string"}, {"enum": ["a", "b"]}]}), "a type on every union branch"),
        (Scores.model_json_schema(), "without changing its structure"),
        (obj(pair={"type": "array", "prefixItems": [{"type": "string"}, {"type": "integer"}]}), "without changing"),
        (obj(ids={"type": "array", "items": {"type": "string"}, "uniqueItems": True}), "without changing"),
        (obj(any={"oneOf": [{"type": "string"}, {"type": "integer"}]}), "without changing"),
    ],
    ids=["conflict", "unresolved", "recursive", "untyped-union", "map", "tuple", "unique", "one-of"],
)
def test_schemas_strict_mode_cannot_represent_are_refused(schema, reason):
    with pytest.raises(UserError, match=reason):
        strict(schema)


async def test_the_beta_model_makes_every_tool_strict():
    params = ModelRequestParameters(
        function_tools=[ToolDefinition(name="lookup", parameters_json_schema=obj(q={"type": "string"}))],
        output_tools=[
            ToolDefinition(name="final_result", parameters_json_schema=obj(a={"type": "string"}), kind="output")
        ],
    )
    async with httpx2.AsyncClient() as http:
        model = deepseek_chat_model(
            "deepseek-chat", AsyncOpenAI(api_key="k", base_url=BETA, http_client=http), base_url=BETA
        )
        assert isinstance(model, DeepSeekBetaChatModel)
        customized = model.customize_request_parameters(params)
    tools = [*customized.function_tools, *customized.output_tools]
    assert [t.strict for t in tools] == [True, True]
    assert all(t.parameters_json_schema["additionalProperties"] is False for t in tools)
    assert [t.strict for t in [*params.function_tools, *params.output_tools]] == [None, None]
