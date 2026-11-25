"""Browser regression server: the real app with the offline model and fault injection."""

import argparse
from pathlib import Path
from typing import Literal

import uvicorn
from fireside_llm.testing import TestProviderControl
from fireside_server import create_app, load_settings
from pydantic import BaseModel, Field


class FaultControl(BaseModel):
    latency_ms: int = Field(default=0, ge=0, le=5000)
    fail_on_call: list[int] = Field(default_factory=list)
    authoring_context_strategy: Literal["static", "progressive"] | None = None
    authoring_apply_strategy: Literal["strict", "merge"] | None = None


parser = argparse.ArgumentParser()
parser.add_argument("--home", type=Path, required=True)
parser.add_argument("command", choices=["serve"])
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()
config = load_settings([], home=args.home, overrides={"model": "test"})
app = create_app(config)


@app.post("/__test/control", include_in_schema=False)
async def control(body: FaultControl) -> dict[str, bool]:
    """Only this browser fixture exposes fault injection; the shipped server does not."""
    TestProviderControl.reset()
    TestProviderControl.latency(body.latency_ms)
    TestProviderControl.fail_on_call(*body.fail_on_call)
    app.state.container.config.authoring.context_strategy = body.authoring_context_strategy or "progressive"
    app.state.container.config.authoring.apply_strategy = body.authoring_apply_strategy or "strict"
    return {"ok": True}


uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
