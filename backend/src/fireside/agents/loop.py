"Provider-independent contracts for agent loops."

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, Literal, NamedTuple, Protocol, TypeAlias, TypeVar, override

from pydantic import BaseModel
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaMode, JsonSchemaValue
from pydantic_core import CoreSchema, core_schema

from fireside.models.agents import HarnessSettings, LoopName
from fireside.models.llm import CallContext, Message, Usage

if TYPE_CHECKING:
    from fireside.agents.tools import TurnDeps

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
    history_json: str | None = None
    history: tuple[Message, ...] = ()
    previous_model: str | None = None
    max_tokens: int | None = None
    tool_choice: ToolChoice = "auto"
    # Text sent after the prompt, behind a cache boundary that ends the prompt, in this run's requests only. The
    # session the run returns keeps the prompt without it, so the next run repeats the cached prefix exactly.
    ephemeral_prompt: str = ""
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
class CompactionRequest:
    "Summarize a stored session outside any turn."

    purpose: str  # Ledger purpose
    name: str
    harness: HarnessSettings
    ctx: CallContext
    deps: TurnDeps
    session_json: str


@dataclass(frozen=True)
class LoopResult(Generic[OutT]):
    "Agent output and accounting observations."

    output: OutT
    requests: int  # Model requests across the tool loop
    usage: Usage | None
    messages_json: str | None  # Harness transcript, as every request sent it

    session_json: str | None = None  # The durable history, without the run's ephemeral prompt


@dataclass
class LoopCapture:
    "Partial observations retained when a run fails."

    requests: int = 0
    usage: Usage | None = None
    messages_json: str | None = None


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
    """A long-lived agent of one conversation, reused by every run of it.

    It keeps its model, its frozen instructions and its capabilities from run to run; each run brings its own prompt,
    history, tools and dependencies. A run whose instructions or model differ from the ones the agent holds rebuilds it
    first, so the agent never answers with stale configuration. Its runs never overlap, while a background
    compaction of the conversation may run beside them.
    """

    async def run[OutT: BaseModel | str](
        self, request: LoopRequest[OutT], capture: LoopCapture
    ) -> LoopResult[OutT]: ...

    async def compact(self, request: CompactionRequest, capture: LoopCapture) -> str:
        "Summarize a stored session of this conversation, under the request's own purpose."
        ...

    def close(self) -> None:
        "Release what the agent holds; a later run builds it again."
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

    def session_tokens(self, session_json: str) -> int:
        "Estimate the size of the next request a stored session produces."
        ...

    async def compact(self, request: CompactionRequest, capture: LoopCapture) -> str:
        "Return the compacted session: a summary with the private records, then the kept tail."
        ...

    def agent(self) -> LoopAgent:
        "A long-lived agent for one conversation on this loop."
        ...


__all__ = [
    "AgentLoop",
    "CompactionRequest",
    "LoopAgent",
    "LoopCapture",
    "LoopName",
    "LoopRequest",
    "LoopResult",
    "LoopTool",
    "PrefixedToolNames",
    "TextPartKey",
    "ToolChoice",
    "ToolFunc",
    "ToolNames",
    "argument_schema",
]
