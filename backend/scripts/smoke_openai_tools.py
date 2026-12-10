"""Run one paid tool-call probe on an explicitly selected official OpenAI model.

Every official model goes through the Responses API, whatever its reasoning setting. From backend/, supply
FIRESIDE_SMOKE_OPENAI_KEY and run `uv run --locked python scripts/smoke_openai_tools.py MODEL` for each model listed
by --help.
"""

import argparse
import asyncio
import os

from fireside_llmkit.sdk import async_http_client, openai_model
from pydantic_ai import Agent, ModelSettings, ToolOutput, UsageLimits

MODELS = ("gpt-6.1-sol", "gpt-6-astra", "gpt-6-luna")


async def smoke(model_name: str, key: str, *, thinking: bool | None = None) -> None:
    calls = []

    def record_marker(marker: int) -> int:
        """Record the integer supplied for this probe."""
        calls.append(marker)
        return marker

    # The output budget includes the reasoning that precedes the call.
    settings = ModelSettings(tool_choice=["record_marker"], timeout=45, max_tokens=2048)
    if thinking is not None:
        settings["thinking"] = thinking
    async with async_http_client(45) as http:
        model = openai_model(model_name, api_key=key, base_url="https://api.openai.com/v1", http_client=http)
        agent = Agent(model, output_type=ToolOutput(record_marker, name="record_marker"), retries=0)
        result = await agent.run(
            "Call record_marker once with marker 117.",
            model_settings=settings,
            usage_limits=UsageLimits(request_limit=1),
        )
    if calls != [117] or result.output != 117:
        raise RuntimeError(f"{model_name} did not execute record_marker(117) once")
    usage = result.usage
    mode = {None: "provider-default", True: "on", False: "off"}[thinking]
    print(
        f"{model_name} {type(model).__name__} thinking={mode} record_marker(117) OK "
        f"response_id={result.response.provider_response_id} requests={usage.requests} "
        f"input={usage.input_tokens} cached={usage.cache_read_tokens} output={usage.output_tokens}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=MODELS)
    parser.add_argument("--thinking", choices=("on", "off"), help="Omit to use the provider default.")
    args = parser.parse_args()
    if not (api_key := os.environ.get("FIRESIDE_SMOKE_OPENAI_KEY")):
        parser.error("Set FIRESIDE_SMOKE_OPENAI_KEY to the key authorized for this probe")
    asyncio.run(smoke(args.model, api_key, thinking={None: None, "on": True, "off": False}[args.thinking]))
