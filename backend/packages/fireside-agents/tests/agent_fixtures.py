"""Tool and output fixtures for agent tests."""

from __future__ import annotations

from fireside_agents.tools import TurnDeps, define_tool
from pydantic import BaseModel, Field


class InstructionOut(BaseModel):
    instruction: str = Field(description="Summarize the intent of this seat.")


class NoteOut(BaseModel):
    title: str | None = Field(None, description="Title")
    text: str = Field(description="Content")


class SpeechOut(BaseModel):
    speech: str | None = Field(None, description="Speech")
    action: str | None = Field(None, description="Attempted action")
    note: NoteOut | None = Field(None, description="One record")


async def recall(deps: TurnDeps, query: str, limit: int = 6) -> list[str]:
    """Recall memories relevant to the query."""
    return [f"[{query}] First private memory", f"[{query}] Second"][:limit]


async def look_around(deps: TurnDeps) -> str:
    """Describe the surroundings."""
    return "At the door."


RECALL = define_tool(recall)
LOOK_AROUND = define_tool(look_around)
