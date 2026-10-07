"""Deterministic model responses for real-browser application regressions."""

import argparse
import json
import re
from collections.abc import Sequence
from pathlib import Path

import uvicorn
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import Message
from fireside_server import create_app, load_settings
from pydantic import BaseModel, Field


def summary(messages: Sequence[Message], seed: int) -> str:
    del seed
    text = "\n".join(message.content for message in messages)
    events = text.partition("本幕发生的事：\n")[2].partition("\n\n既有设定：")[0]
    # Match the hosted summarizer's provenance header and preserve the original text.
    evidence = re.finditer(
        r"^\[(evt_[A-Za-z0-9]+)\] (\{[^\n]+\})\n原文：(.*?)(?=\n\[evt_[A-Za-z0-9]+\] |\Z)",
        events,
        re.MULTILINE | re.DOTALL,
    )
    candidates = []
    for event in evidence:
        source = json.loads(event.group(2))
        if source["kind"] != "speech" or source["sub_channel_id"] is not None:
            continue
        candidates.append({
            "statement": f"{source['author_name']}在本幕明确表示：{event.group(3)}",
            "gate1_reason": "该角色的明确表态可作为后续核对其说法的依据。",
            "source_event_ids": [event.group(1)],
        })
        break
    return json.dumps({
        "achievement": [], "deviations": [], "facts_invoked": [], "candidates": candidates,
    }, ensure_ascii=False)


TestProviderControl.register_responder("summary", summary)


class FaultControl(BaseModel):
    latency_ms: int = Field(default=0, ge=0, le=5000)
    fail_on_call: list[int] = Field(default_factory=list)


parser = argparse.ArgumentParser()
parser.add_argument("--home", type=Path, required=True)
parser.add_argument("command", choices=["serve"])
parser.add_argument("--port", type=int, required=True)
args = parser.parse_args()
config = load_settings([], home=args.home, overrides={"model": "test", "memory": {"prewarm": False}})
app = create_app(config)


@app.post("/__test/control", include_in_schema=False)
async def control(body: FaultControl) -> dict[str, bool]:
    """Only this browser fixture exposes fault injection; the shipped server does not."""
    TestProviderControl.reset()
    TestProviderControl.latency(body.latency_ms)
    TestProviderControl.fail_on_call(*body.fail_on_call)
    return {"ok": True}


uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
