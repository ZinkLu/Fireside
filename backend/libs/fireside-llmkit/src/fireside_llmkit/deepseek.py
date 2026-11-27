"""DeepSeek's OpenAI-compatible API: host detection, the chat profile and strict tool schemas on the beta endpoint."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, override
from urllib.parse import urlparse

from pydantic_ai.exceptions import UserError
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIJsonSchemaTransformer

if TYPE_CHECKING:
    from openai import AsyncOpenAI

DEEPSEEK_HOST = "api.deepseek.com"


def is_deepseek_url(url: str) -> bool:
    """Recognize an endpoint on DeepSeek's API host."""
    return urlparse(url).hostname == DEEPSEEK_HOST


class DeepSeekBetaJsonSchemaTransformer(OpenAIJsonSchemaTransformer):
    """Adapt tool schemas to the constraints of the DeepSeek beta endpoint."""

    def __init__(self, schema: dict[str, Any], *, strict: bool | None = None) -> None:
        super().__init__(schema, strict=strict)
        self.prefer_inlined_defs = True
        # The OpenAI root-ref rewrite would reinsert the untransformed definition after inlining.
        self.root_ref = None

    @override
    def _walk_def(self, key: str, siblings: dict[str, Any]) -> dict[str, Any]:
        definition = self.defs.get(key)
        if not isinstance(definition, dict):
            raise UserError("DeepSeek beta strict cannot resolve this local schema reference")
        conflicts = {name for name in siblings if name in definition and siblings[name] != definition[name]}
        # Titles are annotations discarded by the SDK; a field title cannot conflict with a constraint.
        if conflicts - {"description", "title"}:
            raise UserError("DeepSeek beta strict cannot inline conflicting reference constraints")
        if "description" in conflicts:
            siblings = {**siblings, "description": f"{definition['description']}\n{siblings['description']}"}
        return super()._walk_def(key, siblings)

    @override
    def transform(self, schema: dict[str, Any]) -> dict[str, Any]:
        # Recursive references remain after the SDK's inlining attempt; do not invent an empty object.
        if "$ref" in schema:
            raise UserError("DeepSeek beta strict cannot inline a recursive schema reference")
        if any(not isinstance(case, dict) or not isinstance(case.get("type"), str) for case in schema.get("anyOf", [])):
            raise UserError("DeepSeek beta strict requires a type on every union branch after reference inlining")
        # A closed object cannot faithfully represent dynamic map keys or tuple positions.
        unsupported = {
            "allOf",
            "oneOf",
            "prefixItems",
            "patternProperties",
            "unevaluatedProperties",
            "propertyNames",
            "minProperties",
            "maxProperties",
            "unevaluatedItems",
            "contains",
            "minContains",
            "maxContains",
            "uniqueItems",
        }.intersection(schema)
        if unsupported or schema.get("additionalProperties") not in (None, False):
            raise UserError("DeepSeek beta strict cannot represent this schema without changing its structure")
        # These documented unsupported constraints stay enforced by local output/tool validators.
        bounds = [
            f"{key}={schema.pop(key)}" for key in ("minLength", "maxLength", "minItems", "maxItems") if key in schema
        ]
        if bounds:
            description = schema.get("description", "")
            schema["description"] = f"{description} ({', '.join(bounds)})" if description else ", ".join(bounds)
        if "const" in schema:
            schema["enum"] = [schema.pop("const")]
        return super().transform(schema)


class DeepSeekBetaChatModel(OpenAIChatModel):
    """Send the exact normalized schemas used for request budgeting."""

    @override
    def customize_request_parameters(self, model_request_parameters: ModelRequestParameters) -> ModelRequestParameters:
        model_request_parameters = replace(
            model_request_parameters,
            function_tools=[replace(tool, strict=True) for tool in model_request_parameters.function_tools],
            output_tools=[replace(tool, strict=True) for tool in model_request_parameters.output_tools],
        )
        return super().customize_request_parameters(model_request_parameters)


def deepseek_chat_model(model_name: str, openai_client: AsyncOpenAI, *, base_url: str) -> OpenAIChatModel:
    """Build the chat model for a DeepSeek endpoint; the HTTPS ``/beta`` endpoint makes every tool schema strict.

    The profile turns pydantic-ai's thinking setting off. DeepSeek reads its own thinking switch from the request body,
    so callers that want thinking disabled send ``extra_body={"thinking": {"type": "disabled"}}`` with each request.
    """
    from pydantic_ai.profiles.openai import OpenAIModelProfile
    from pydantic_ai.providers.deepseek import DeepSeekProvider

    endpoint = urlparse(base_url)
    beta = endpoint.scheme == "https" and endpoint.path.rstrip("/") == "/beta"
    model_class = DeepSeekBetaChatModel if beta else OpenAIChatModel
    profile = OpenAIModelProfile(
        json_schema_transformer=DeepSeekBetaJsonSchemaTransformer if beta else OpenAIJsonSchemaTransformer,
        openai_chat_supports_max_completion_tokens=False,
        openai_supports_strict_tool_definition=beta,
        supports_thinking=False,
        thinking_enabled_by_default=False,
    )
    return model_class(model_name, provider=DeepSeekProvider(openai_client=openai_client), profile=profile)


__all__ = [
    "DEEPSEEK_HOST",
    "DeepSeekBetaChatModel",
    "DeepSeekBetaJsonSchemaTransformer",
    "deepseek_chat_model",
    "is_deepseek_url",
]
