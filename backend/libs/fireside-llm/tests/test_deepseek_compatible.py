"""DeepSeek Chat Completions 的实际出站字段；全部通过 MockTransport，不访问外网。"""

from __future__ import annotations

import json

import httpx
import pytest
from fireside_llm import CallContext, InMemorySecretsStore, LlmConfig, Message, Purpose
from fireside_llm.config import CompatibleEndpoint, ModelDefaults, ModelOverride, ProvidersConfig
from pydantic import BaseModel
from pydantic_ai import Agent


class Reply(BaseModel):
    speech: str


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


def compatible_gateway(make_gateway, base_url, model_name, handler):
    model_id = f"custom-cloud:{model_name}"
    config = LlmConfig(
        providers=ProvidersConfig(
            compatible=[CompatibleEndpoint(name="custom-cloud", base_url=base_url, discover=False)]
        ),
        models={
            model_id: ModelOverride(
                provider="openai_compatible:custom-cloud",
                model_name=model_name,
                capabilities=["tools"],
                local=False,
            )
        },
    )
    gateway = make_gateway(
        config,
        secrets=InMemorySecretsStore({"custom-cloud": "dummy-deepseek-test-key"}),
        transport=httpx.MockTransport(handler),
    )
    gateway.router.set_defaults(ModelDefaults(default=model_id))
    return gateway


@pytest.mark.parametrize("model_name", ["deepseek-flash", "deepseek-v4-pro"])
@pytest.mark.parametrize("base_url", ["https://api.deepseek.com", "https://api.deepseek.com/v1"])
async def test_deepseek_wire_fields_on_every_tool_round(make_gateway, model_name, base_url):
    requests = []
    tool_calls = []

    def handler(request):
        body = json.loads(request.content)
        requests.append((request, body))
        if len(requests) == 1:
            return httpx.Response(200, json=tool_response(model_name, "lookup_setting", {}, "lookup-1"))
        result_tool = next(t["function"]["name"] for t in body["tools"] if t["function"]["name"] != "lookup_setting")
        return httpx.Response(200, json=tool_response(model_name, result_tool, {"speech": "门已锁。"}, "reply-1"))

    def lookup_setting() -> str:
        tool_calls.append("lookup_setting")
        return "门已锁。"

    gateway = compatible_gateway(make_gateway, base_url, model_name, handler)
    async with gateway.metered(
        Purpose.actor_turn, CallContext(channel_id="chn_1"), output_model=Reply, max_tokens=257
    ) as metering:
        agent = Agent(metering.model, output_type=metering.output_spec(Reply), tools=[lookup_setting])
        settings = {
            **metering.settings,
            "extra_body": {"client_tag": "preserved", "thinking": {"type": "enabled"}},
        }
        result = await agent.run("检查门的状态并回答。", model_settings=settings)

    assert result.output == Reply(speech="门已锁。")
    assert tool_calls == ["lookup_setting"]
    assert len(requests) == 2
    assert settings["extra_body"]["thinking"] == {"type": "enabled"}  # 不修改调用方的字典
    for request, body in requests:
        assert str(request.url) == f"{base_url}/chat/completions"
        assert request.headers["authorization"] == "Bearer dummy-deepseek-test-key"
        assert body["model"] == model_name
        assert body["max_tokens"] == 257
        assert "max_completion_tokens" not in body
        assert body["thinking"] == {"type": "disabled"}
        assert "reasoning_effort" not in body
        assert body["client_tag"] == "preserved"
        assert all("strict" not in tool["function"] for tool in body["tools"])
        assert "response_format" not in body
    assert any(message["role"] == "tool" for message in requests[1][1]["messages"])


@pytest.mark.parametrize("host", ["local.test", "api.deepseek.com.example", "proxy.deepseek.com"])
async def test_other_compatible_hosts_keep_openai_wire_fields(make_gateway, host):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        name = body["tools"][0]["function"]["name"]
        return httpx.Response(200, json=tool_response(body["model"], name, {"speech": "好。"}, "reply-1"))

    gateway = compatible_gateway(make_gateway, f"https://{host}/v1", "deepseek-flash", handler)
    result, _ = await gateway.call(
        Purpose.actor_turn,
        [Message("user", "回答。")],
        ctx=CallContext(channel_id="chn_1"),
        output_schema=Reply,
        max_tokens=257,
    )

    assert result == Reply(speech="好。")
    assert len(bodies) == 1
    assert bodies[0]["max_completion_tokens"] == 257
    assert "max_tokens" not in bodies[0]
    assert "thinking" not in bodies[0]
    assert bodies[0]["tools"][0]["function"]["strict"] is True
