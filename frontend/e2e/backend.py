"""Browser regression server: the real app with the offline model and fault injection."""

import argparse
from pathlib import Path
from typing import Literal

import uvicorn
from pydantic import BaseModel, Field

from fireside_llm.testing import TestProviderControl
from fireside_server.app import create_app
from fireside_bootstrap.config import load_settings


class FaultControl(BaseModel):
    latency_ms: int = Field(default=0, ge=0, le=5000)
    fail_on_call: list[int] = Field(default_factory=list)
    authoring_apply_strategy: Literal["strict", "merge"] | None = None


parser = argparse.ArgumentParser()
parser.add_argument("--home", type=Path, required=True)
parser.add_argument("command", choices=["serve"])
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()
#: The channel judge's decision model, so the browser specs keep Jev's offline answers; under the test model it answers
#: offline.
DECISION_LANE = {
    "providers": {"typesafe": {"kind": "typesafe"}},
    "decision_models": {
        "channel_judge": {"provider": "typesafe", "model": "jev-1.14.0", "intervention_threshold": 0.5}
    },
}
config = load_settings([], home=args.home, overrides={"model": "test", "llm": DECISION_LANE})
app = create_app(config)


@app.post("/__test/control", include_in_schema=False)
async def control(body: FaultControl) -> dict[str, bool]:
    """Only this browser fixture exposes fault injection; the shipped server does not."""
    TestProviderControl.reset()
    TestProviderControl.latency(body.latency_ms)
    TestProviderControl.fail_on_call(*body.fail_on_call)
    app.state.container.config.authoring.apply_strategy = body.authoring_apply_strategy or "strict"
    return {"ok": True}


# Playwright reuses an API connection after UI interactions. Keep it open for the full 45-second test
# so a game read after joining a seat cannot race Uvicorn's five-second idle timeout.
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", timeout_keep_alive=60)
