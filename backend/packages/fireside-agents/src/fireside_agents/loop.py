"Provider-independent contracts for agent loops."

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, Literal, NamedTuple, Protocol, TypeAlias, TypeVar, override

from pydantic import BaseModel
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaMode, JsonSchemaValue
from pydantic_core import CoreSchema, core_schema

from fireside_models.agents import HarnessSettings, LoopName
from fireside_models.llm import CallContext, Message, Usage

if TYPE_CHECKING:
    from fireside_agents.tools import TurnDeps

OutT = TypeVar("OutT", bound=BaseModel | str)

# The first argument receives run dependencies. The remaining keyword arguments are the validated fields of the
# tool's argument model, passed as typed values.
ToolFunc: TypeAlias = Callable[..., Awaitable[str | list[str]]]
#: Whether the model may call the catalogue's tools. `none` still advertises every tool, so a run that repeats
#: another run's prefix keeps it byte-identical, but asks the provider for a text answer only.
ToolChoice: TypeAlias = Literal["auto", "none"]


class TextPartKey(NamedTuple):
    """Which streamed text part an update belongs to.

    `stream` counts the run's event streams, one for each model request and each tool step, and `part` counts the
    parts that stream started. Every part gets its own key, so a consumer never reads text the model writes after a
    tool call, or in a later response, as the continuation of an earlier part.
    """

    stream: int
    part: int


class _ArgumentSchema(GenerateJsonSchema):
    "Leave out the titles pydantic derives from Python names; descriptions carry the meaning."

    @override
    def field_title_should_be_set(self, schema: object) -> bool:
        return False

    @override
    def json_schema(self, schema: core_schema.JsonSchema) -> JsonSchemaValue:
        # A Json[...] argument is JSON text that its model decodes. Strict tool schemas cannot carry an open map,
        # so the text stands in for one and is advertised as the plain string it is.
        return {"type": "string"}

    @override
    def literal_schema(self, schema: core_schema.LiteralSchema) -> JsonSchemaValue:
        # A choice of one value is advertised as an enum like any other choice, never as a const.
        out = super().literal_schema(schema)
        if "const" in out:
            out = {"enum": [out.pop("const")], **out}
        return out

    @override
    def generate(self, schema: CoreSchema, mode: JsonSchemaMode = "validation") -> JsonSchemaValue:
        out = super().generate(schema, mode)
        out.pop("title", None)
        for definition in out.get("$defs", {}).values():
            definition.pop("title", None)
        return out


def argument_schema(args: type[BaseModel]) -> dict[str, Any]:
    "The root JSON Schema of an argument model: nested definitions sit in the root $defs its references name."
    return args.model_json_schema(schema_generator=_ArgumentSchema)


@dataclass(frozen=True)
class LoopTool:
    "A callable in the model's tool catalog."

    name: str
    description: str
    # The one argument model: its root JSON Schema is advertised and it validates every call.
    args: type[BaseModel]
    func: ToolFunc
    status: str | None = None  # Optional status shown when the tool starts.

    @property
    def parameters(self) -> dict[str, Any]:
        "The advertised JSON Schema of the arguments."
        return argument_schema(self.args)


type Commit = Callable[[], Awaitable[None]]
type Spawn = Callable[[Callable[[], Awaitable[None]]], asyncio.Task[None]]


@dataclass(frozen=True)
class Conversation:
    """An opaque identity and the host services available throughout a conversation."""

    key: str
    spawn: Spawn | None = None
    private_records: Callable[[], Awaitable[str]] | None = None
    compaction_focus: Callable[[], str] | None = None


@dataclass(frozen=True)
class LoopRequest(Generic[OutT]):
    "All inputs for a single agent run."

    purpose: str  # Ledger purpose
    name: str  # Name shared by logs and the harness
    prompt: str
    instructions: str  # Base instructions with role customization
    output_type: type[OutT]
    tools: tuple[LoopTool, ...]
    harness: HarnessSettings
    ctx: CallContext
    deps: TurnDeps
    max_tool_calls: int
    # Dialogue supplied as input by the authoring workspace. The agent owns its own continuation state.
    history: tuple[Message, ...] = ()
    max_tokens: int | None = None
    tool_choice: ToolChoice = "auto"
    # A discarded fork reads the same conversation and stages no changes to it.
    ephemeral: bool = False
    # Current-turn context (such as a notebook). Each engine handles its own caching and retention.
    ephemeral_prompt: str = ""
    # A durable JSON prompt field and its current value. A summary drops old copies and the
    # first turn on the shortened window restores it, even if the value hasn't changed.
    refresh_on_compaction: tuple[str, str] | None = None
    # Cumulative output for display. This callback never writes table state.
    on_output: Callable[[str], None] | None = None
    # The cumulative text of each streamed text part, keyed by the part it belongs to. Display only, like on_output.
    on_text: Callable[[TextPartKey, str], None] | None = None
    # Each complete model response of the run, as the text of its text parts in order, reported before the run acts
    # on it, whether or not the run streams. Compacting the history later never takes a response back.
    on_response: Callable[[tuple[str, ...]], None] | None = None
    # A tool can report progress before its work completes.
    on_tool_status: Callable[[str], None] | None = None


@dataclass(frozen=True)
class LoopResult(Generic[OutT]):
    "Agent output and accounting observations."

    output: OutT
    requests: int  # Model requests across the tool loop
    usage: Usage | None
    commit: Commit | None = None  # Persist opaque state in the caller's publication transaction.


@dataclass
class LoopCapture:
    "Optional engine diagnostics and partial accounting retained when a run fails."

    requests: int = 0
    usage: Usage | None = None
    trace_json: str | None = None  # Engine-specific diagnostic payload carried to the trace as written.


class ToolNames(Protocol):
    "Map tool names between the application and the model."

    def visible(self, name: str) -> str:
        "Return the name the model sees."
        ...

    def canonical(self, reported: str) -> str | None:
        "Resolve a reported tool name to its canonical name."
        ...


@dataclass(frozen=True)
class PrefixedToolNames:
    "Apply a fixed prefix to visible tool names."

    prefix: str = ""

    def visible(self, name: str) -> str:
        return f"{self.prefix}{name}"

    def canonical(self, reported: str) -> str | None:
        if self.prefix and not reported.startswith(self.prefix):
            return None
        return reported.removeprefix(self.prefix)


class LoopAgent(Protocol):
    """One conversation with sequential foreground runs. Its implementation owns continuation and housekeeping."""

    async def run[OutT: BaseModel | str](
        self, request: LoopRequest[OutT], capture: LoopCapture
    ) -> LoopResult[OutT]: ...

    def cancel(self) -> None:
        """Stop background work. The conversation can resume on its next run."""
        ...

    def close(self) -> None:
        "Release the conversation and stop its background work."
        ...


class AgentLoop(Protocol):
    "Contract for executing an agent request."

    name: str

    @property
    def tool_names(self) -> ToolNames:
        "Tool-name mapping used by this engine."
        ...

    async def run[OutT: BaseModel | str](
        self, request: LoopRequest[OutT], capture: LoopCapture
    ) -> LoopResult[OutT]: ...

    def agent(self, conversation: Conversation | None = None) -> LoopAgent:
        """Open a conversation on this engine, or create a stateless agent."""
        ...


__all__ = [
    "AgentLoop",
    "Commit",
    "Conversation",
    "LoopAgent",
    "LoopCapture",
    "LoopName",
    "LoopRequest",
    "LoopResult",
    "LoopTool",
    "PrefixedToolNames",
    "Spawn",
    "TextPartKey",
    "ToolChoice",
    "ToolFunc",
    "ToolNames",
    "argument_schema",
]
