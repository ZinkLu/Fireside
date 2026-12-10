"""SDK-backed models over a mock transport, and the classification of what their requests raise."""

import json

import httpx
import httpx2
import pytest
from fireside_llmkit.deepseek import DeepSeekBetaChatModel
from fireside_llmkit.errors import ProviderRejected, ProviderTransient, ProviderUnavailable
from fireside_llmkit.sdk import (
    TRANSIENT_OUTPUT_MARKERS,
    anthropic_model,
    async_http_client,
    classify,
    openai_compatible_model,
    openai_model,
    output_failure,
)
from pydantic_ai.direct import model_request
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    ModelAuthenticationError,
    ModelQuotaExceededError,
    ModelRequestRejectedError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
)
from pydantic_ai.messages import ModelRequest
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.tools import ToolDefinition

PROMPT = [ModelRequest.user_text_prompt("Hello")]
TOOL = ToolDefinition(
    name="lookup", parameters_json_schema={"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
)


def chat_completion(model: str, text: str = "Hi there") -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    }


def responses_message(model: str, item: dict | None = None) -> dict:
    """A Responses API reply holding one output item: a message by default."""
    if item is None:
        content = [{"type": "output_text", "text": "Hi there", "annotations": []}]
        item = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed", "content": content}
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": model,
        "status": "completed",
        "output": [item],
        "usage": {
            "input_tokens": 3,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 2,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 5,
        },
    }


def anthropic_message(model: str, text: str = "Hi there") -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 3, "output_tokens": 2},
    }


def server(reply, seen: list[httpx.Request]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply(request)

    return httpx.MockTransport(handle)


def test_provider_failures_pass_through():
    failure = ProviderUnavailable("acme", "missing api key", reason="missing_key")
    assert classify(failure, "other") is failure


def test_content_filter_is_a_content_policy_rejection():
    failure = classify(ContentFilterError("Content filter triggered"), "acme")
    assert isinstance(failure, ProviderRejected) and failure.reason == "content_policy"


@pytest.mark.parametrize(
    "text",
    [
        "Invalid response: insufficient_system_resource, please retry later",
        "Invalid response from openai chat completions endpoint, expected JSON data",
        "Invalid response: <!DOCTYPE html><title>502 Bad Gateway</title>",
        "The server is busy. Please try again later.",
    ],
)
def test_provider_failures_disguised_as_malformed_output_are_transient(text):
    failure = classify(UnexpectedModelBehavior(text), "acme")
    assert isinstance(failure, ProviderTransient) and failure.kind == "overload" and failure.provider == "acme"


def test_genuinely_malformed_output_is_not_a_provider_failure():
    genuine = UnexpectedModelBehavior("choices.0.finish_reason: Input should be 'stop', 'length', 'content_filter'")
    assert classify(genuine, "acme") is None


def test_output_failure_keeps_the_start_of_the_text():
    failure = output_failure("Rate limit reached. " + "x" * 400, "acme")
    assert isinstance(failure, ProviderTransient) and failure.message == ("Rate limit reached. " + "x" * 400)[:300]
    assert output_failure("missing required field 'speech'", "acme") is None
    assert all(marker == marker.lower() for marker in TRANSIENT_OUTPUT_MARKERS)


@pytest.mark.parametrize("status", [408, 409, 425, 429, 500, 503, 529])
def test_throttling_and_server_errors_are_transient(status):
    body = {"error": {"message": "slow down"}}
    failure = classify(ModelHTTPError(status, "m", body=body, retry_after=3.0), "acme")
    assert isinstance(failure, ProviderTransient)
    assert (failure.status, failure.retry_after_s, failure.kind) == (status, 3.0, "http")
    assert failure.message == json.dumps(body)


def test_an_error_without_a_body_reports_the_exception():
    failure = classify(ModelHTTPError(503, "m"), "acme")
    assert isinstance(failure, ProviderTransient) and failure.message == str(ModelHTTPError(503, "m"))


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"error": {"message": "Unknown parameter"}}, "request"),
        ({"error": {"code": "content_policy_violation"}}, "content_policy"),
        ({"error": {"message": "Blocked by safety system"}}, "content_policy"),
    ],
)
def test_client_errors_are_rejections(body, reason):
    failure = classify(ModelHTTPError(400, "m", body=body), "acme")
    assert isinstance(failure, ProviderRejected) and (failure.status, failure.reason) == (400, reason)


@pytest.mark.parametrize("error", [ModelRequestRejectedError, ModelAuthenticationError, ModelQuotaExceededError])
def test_sdk_rejections_without_an_http_response_keep_the_cause(error):
    failure = classify(error("m", "Check the model configuration"), "acme")
    assert isinstance(failure, ProviderRejected) and failure.message == "Check the model configuration"


#: The curated official models and one that does not reason, with the reasoning effort that each unified thinking
#: setting sends: the provider's default sends none, and thinking off sends the least the model accepts.
OFFICIAL_EFFORTS = {
    "gpt-6.1-sol": {None: None, True: "medium", False: "low"},
    "gpt-6-astra": {None: None, True: "medium", False: "low"},
    "gpt-6-luna": {None: None, True: "medium", False: "none"},
    "gpt-4.1-mini": {None: None, True: None, False: None},
}


@pytest.mark.parametrize("thinking", [None, True, False], ids=["provider-default", "thinking-on", "thinking-off"])
@pytest.mark.parametrize("model_name", list(OFFICIAL_EFFORTS))
async def test_every_official_model_calls_tools_through_the_responses_api(model_name, thinking):
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "lookup", "arguments": '{"q":"dock"}'}
    seen = []
    transport = server(lambda r: httpx.Response(200, json=responses_message(model_name, call)), seen)
    settings = {} if thinking is None else {"thinking": thinking}
    async with async_http_client(5, transport) as http:
        model = openai_model(model_name, api_key="test", base_url=None, http_client=http)
        response = await model_request(
            model,
            PROMPT,
            model_settings=settings,
            model_request_parameters=ModelRequestParameters(function_tools=[TOOL]),
        )
    assert type(model) is OpenAIResponsesModel and model.client.max_retries == 0
    (request,) = seen
    body = json.loads(request.content)
    assert request.url.path == "/v1/responses" and body["store"] is False
    assert body.get("reasoning", {}).get("effort") == OFFICIAL_EFFORTS[model_name][thinking]
    assert body["tools"][0]["name"] == response.tool_calls[0].tool_name == "lookup"


@pytest.mark.parametrize("base_url", [None, "https://proxy.acme.example/v1", "https://api.deepseek.com/beta"])
async def test_the_official_provider_uses_the_responses_api_whatever_its_base_url(base_url):
    seen = []
    transport = server(lambda r: httpx.Response(200, json=responses_message("gpt-6-luna")), seen)
    async with async_http_client(5, transport) as http:
        model = openai_model("gpt-6-luna", api_key="test", base_url=base_url, http_client=http)
        await model_request(model, PROMPT)
    assert type(model) is OpenAIResponsesModel and model.system == "openai"
    assert str(seen[0].url) == f"{base_url or 'https://api.openai.com/v1'}/responses"


@pytest.mark.parametrize("thinking", [None, True, False], ids=["provider-default", "thinking-on", "thinking-off"])
@pytest.mark.parametrize("model_name", ["gpt-6.1-sol", "gpt-6-astra", "gpt-6-luna"])
async def test_a_compatible_endpoint_serves_official_model_names_over_chat_with_tools(model_name, thinking):
    seen = []
    transport = server(lambda r: httpx.Response(200, json=chat_completion(model_name)), seen)
    settings = {} if thinking is None else {"thinking": thinking}
    async with async_http_client(5, transport) as http:
        model = openai_compatible_model(model_name, api_key=None, base_url="https://other.example/v1", http_client=http)
        await model_request(
            model,
            PROMPT,
            model_settings=settings,
            model_request_parameters=ModelRequestParameters(function_tools=[TOOL]),
        )
    assert type(model) is OpenAIChatModel and model.client.max_retries == 0
    (request,) = seen
    assert str(request.url) == "https://other.example/v1/chat/completions"
    assert json.loads(request.content)["tools"][0]["function"]["name"] == TOOL.name
    assert "authorization" not in request.headers


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (ModelTimeoutError("m", "upstream read failed"), "timeout"),
        (ModelAPIError("m", "Request timed out."), "timeout"),
        (ModelAPIError("m", "Connection error."), "unreachable"),
        (httpx2.ReadTimeout("read timed out"), "timeout"),
        (httpx.ConnectTimeout("connect timed out"), "timeout"),
        (httpx2.ConnectError("connection refused"), "unreachable"),
        (httpx.RemoteProtocolError("peer closed connection"), "unreachable"),
    ],
)
def test_transport_failures_are_transient(exc, kind):
    failure = classify(exc, "acme")
    assert isinstance(failure, ProviderTransient) and failure.kind == kind


def test_other_exceptions_are_left_to_the_caller():
    assert classify(ValueError("bug"), "acme") is None


async def test_async_client_sends_through_a_synchronous_transport():
    seen = []
    transport = server(lambda r: httpx.Response(201, headers={"x-reply": "yes"}, content=b"done"), seen)
    async with async_http_client(5.0, transport) as client:
        assert client.timeout.read == 5.0
        resp = await client.post("https://api.acme.example/v1/items", content=b"payload", headers={"x-trace": "t1"})
    assert (resp.status_code, resp.headers["x-reply"], resp.content) == (201, "yes", b"done")
    request = seen[0]
    assert (request.method, str(request.url), request.headers["x-trace"], request.content) == (
        "POST",
        "https://api.acme.example/v1/items",
        "t1",
        b"payload",
    )


@pytest.mark.parametrize(
    ("raised", "expected"),
    [(httpx.ReadTimeout("slow"), httpx2.ReadTimeout), (httpx.ConnectError("down"), httpx2.ConnectError)],
)
async def test_synchronous_transport_failures_reach_the_async_client(raised, expected):
    def handle(request: httpx.Request) -> httpx.Response:
        raise raised

    async with async_http_client(5.0, httpx.MockTransport(handle)) as client:
        with pytest.raises(expected):
            await client.get("https://api.acme.example/")


async def test_openai_model_calls_the_openai_api():
    seen = []
    transport = server(lambda r: httpx.Response(200, json=responses_message("gpt-x")), seen)
    async with async_http_client(10.0, transport) as http:
        model = openai_model("gpt-x", api_key="sk-openai-test", base_url=None, http_client=http)
        response = await model_request(model, PROMPT)
    assert str(seen[0].url) == "https://api.openai.com/v1/responses"
    assert seen[0].headers["authorization"] == "Bearer sk-openai-test"
    assert json.loads(seen[0].content)["model"] == "gpt-x"
    assert response.parts[0].content == "Hi there"


@pytest.mark.parametrize(
    ("build", "reply", "path", "sent"),
    [
        (openai_model, responses_message, "/v1/responses", True),
        (openai_compatible_model, chat_completion, "/v1/chat/completions", False),
    ],
    ids=["openai", "compatible endpoint"],
)
async def test_only_openai_itself_receives_the_organization_and_project(monkeypatch, build, reply, path, sent):
    monkeypatch.setenv("OPENAI_ORG_ID", "org-from-env")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-from-env")
    seen = []
    transport = server(lambda r: httpx.Response(200, json=reply("m1")), seen)
    async with async_http_client(10.0, transport) as http:
        model = build("m1", api_key="k", base_url="https://llm.acme.example/v1", http_client=http)
        await model_request(model, PROMPT)
    assert str(seen[0].url) == f"https://llm.acme.example{path}" and model.system == "openai"
    assert ("openai-organization" in seen[0].headers) is sent and ("openai-project" in seen[0].headers) is sent


@pytest.mark.parametrize("base_url", [None, "https://proxy.acme.example"])
async def test_anthropic_model_calls_the_messages_api(base_url):
    seen = []
    transport = server(lambda r: httpx.Response(200, json=anthropic_message("claude-x")), seen)
    async with async_http_client(10.0, transport) as http:
        model = anthropic_model("claude-x", api_key="sk-ant-test", base_url=base_url, http_client=http)
        response = await model_request(model, PROMPT)
    assert isinstance(model, AnthropicModel) and model.system == "anthropic"
    assert str(seen[0].url) == f"{base_url or 'https://api.anthropic.com'}/v1/messages"
    headers = seen[0].headers
    assert headers.get("x-api-key") == "sk-ant-test" or headers.get("authorization") == "Bearer sk-ant-test"
    assert response.parts[0].content == "Hi there"


@pytest.mark.parametrize(
    ("build", "path"),
    [
        (lambda http: openai_model("gpt-x", api_key="k", base_url=None, http_client=http), "/v1/responses"),
        (
            lambda http: openai_compatible_model(
                "m", api_key="k", base_url="https://llm.acme.example/v1", http_client=http
            ),
            "/v1/chat/completions",
        ),
        (lambda http: anthropic_model("claude-x", api_key="k", base_url=None, http_client=http), "/v1/messages"),
    ],
    ids=["openai", "compatible endpoint", "anthropic"],
)
async def test_sdk_clients_leave_retries_to_the_caller(build, path):
    seen = []
    overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    transport = server(lambda r: httpx.Response(529, headers={"retry-after": "4"}, json=overloaded), seen)
    async with async_http_client(10.0, transport) as http:
        with pytest.raises(ModelHTTPError) as caught:
            await model_request(build(http), PROMPT)
    assert [r.url.path for r in seen] == [path]
    failure = classify(caught.value, "acme")
    assert isinstance(failure, ProviderTransient) and failure.status == 529


@pytest.mark.parametrize(
    ("base_url", "system", "beta"),
    [
        ("https://api.deepseek.com/beta", "deepseek", True),
        ("https://api.deepseek.com/beta/", "deepseek", True),
        ("https://api.deepseek.com", "deepseek", False),
        ("https://api.deepseek.com/v1", "deepseek", False),
        ("http://api.deepseek.com/beta", "deepseek", False),
        ("https://deepseek.acme.example/beta", "openai", False),
    ],
)
async def test_compatible_deepseek_endpoints_get_deepseek_models(base_url, system, beta):
    seen = []
    transport = server(lambda r: httpx.Response(200, json=chat_completion("m")), seen)
    async with async_http_client(10.0, transport) as http:
        model = openai_compatible_model("m", api_key="k", base_url=base_url, http_client=http)
        await model_request(model, PROMPT, model_request_parameters=ModelRequestParameters(function_tools=[TOOL]))
    assert model.system == system and isinstance(model, DeepSeekBetaChatModel) is beta
    if system == "deepseek":
        profile = model.profile
        assert profile.get("supports_thinking") is False and profile.get("thinking_enabled_by_default") is False
        assert profile.get("openai_supports_strict_tool_definition") is beta
        assert profile.get("openai_chat_supports_max_completion_tokens") is False
        body = json.loads(seen[0].content)
        assert body["tools"][0]["function"].get("strict") is (True if beta else None)


async def test_keyless_compatible_model_omits_authorization_header(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-secret")
    seen = []
    transport = server(lambda r: httpx.Response(200, json=chat_completion("m")), seen)
    async with async_http_client(10.0, transport) as http:
        model = openai_compatible_model("m", api_key=None, base_url="http://127.0.0.1:11434/v1", http_client=http)
        response = await model_request(model, PROMPT)
    assert response.parts[0].content == "Hi there"
    assert "authorization" not in seen[0].headers
