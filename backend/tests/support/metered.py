"""Exercise the gateway's metered scope with a real Pydantic AI agent."""

from pydantic_ai import Agent

from fireside_llm.streaming import forward_output


async def run_metered(gateway, purpose, prompt, *, ctx, instructions=None, output_model=None, on_output=None, **limits):
    async def observe(_, events):
        await forward_output(events, on_output)

    async with gateway.metered(purpose, ctx, output_model=output_model, **limits) as meter:
        agent = Agent(
            meter.model,
            instructions=instructions,
            output_type=meter.output_spec(output_model),
            capabilities=[meter.capability],
            retries={"tools": 0, "output": 1},
        )
        result = await agent.run(
            prompt, model_settings=meter.settings, event_stream_handler=observe if on_output else None
        )
    assert meter.usage is not None
    return result.output, meter.usage
