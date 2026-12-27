"""Codex app-server v2 over stdio. The CLI owns login, thread history and context management.

Each run has one child process and a sequential JSON-RPC reader. Dynamic tools call the current ToolHost
directly. A named Codex thread survives closing a room or restarting Fireside. A voice forks that thread
ephemerally and has no executable tools.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, cast

from fireside_kernel.context import trace_id
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from pydantic import BaseModel
from pydantic import ValidationError as OutputError

from fireside_agents.loop import Conversation, LoopCapture, LoopRequest, LoopResult, PrefixedToolNames, TextPartKey
from fireside_agents.tool_host import ToolHost
from fireside_llm._pai import ensure_outside_write_transaction
from fireside_llm.gateway import Gateway
from fireside_models.agents import LoopStatus
from fireside_models.ids import new_usage_id
from fireside_models.llm import CallContext, ModelSpec, Outcome, ReasoningEffort, Usage, UsageRecord

type _Object = dict[str, Any]

# Read-only alone still permits reading files. Remove built-ins at the process and model levels, before
# starting any threads. Codex merges MCP maps so each configured server must be disabled individually.
_DISABLED = (
    "shell_tool",
    "unified_exec",
    "view_image",
    "image_generation",
    "multi_agent",
    "goals",
    "apps",
    "plugins",
    "hooks",
    "browser_use",
    "computer_use",
    "memories",
    "skill_search",
    "tool_suggest",
    "sleep_tool",
)
_OVERRIDES = (
    *(f"features.{key}=false" for key in _DISABLED),
    'model_provider="openai"',
    'web_search="disabled"',
    'developer_instructions=""',
    "notify=[]",
    "project_doc_max_bytes=0",
    "skills.include_instructions=false",
    "tools.experimental_request_user_input.enabled=false",
    "tools.update_plan.enabled=false",
    "include_environment_context=false",
    "include_permissions_instructions=false",
    "include_apps_instructions=false",
    "include_collaboration_mode_instructions=false",
)
_ITEMS = {"userMessage", "agentMessage", "reasoning", "contextCompaction", "dynamicToolCall"}


def codex_model(gateway: Gateway, purpose: str, ctx: CallContext) -> ModelSpec:
    """Use the same YAML selections and tool gate, with Codex credentials instead of the HTTP adapter's key."""
    model = gateway.router.selected_id(purpose, ctx)
    spec = gateway.require_tool_model(model)
    if spec.provider != "openai":
        raise ValidationError(
            "Codex requires a declared OpenAI model. Use pydantic_ai for model: test.", {"model": model}
        )
    return spec


def _unavailable(message: str) -> ProviderError:
    return ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, message, provider="codex")


@asynccontextmanager
async def _process(cwd: str, *args: str) -> AsyncGenerator[asyncio.subprocess.Process]:
    # Keep the CLI's own login and connection settings. Never forward provider credentials or echo CLI output.
    keep = {
        "HOME",
        "USER",
        "PATH",
        "CODEX_HOME",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
        "SYSTEMROOT",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "CODEX_CA_CERTIFICATE",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    proc = await asyncio.create_subprocess_exec(
        "codex",
        *args,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=16 * 1024 * 1024,
    )
    try:
        yield proc
    finally:
        if proc.stdin:
            proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2)
        except (TimeoutError, asyncio.CancelledError) as exc:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
            await proc.wait()
            if isinstance(exc, asyncio.CancelledError):
                raise


async def probe_auth() -> LoopStatus:
    try:
        with tempfile.TemporaryDirectory() as cwd:
            async with asyncio.timeout(10), _process(cwd, "login", "status") as proc:
                await proc.communicate()
                ready = proc.returncode == 0
    except OSError as exc:
        return LoopStatus(
            installed=not isinstance(exc, FileNotFoundError),
            ready=False,
            auth="login",
            detail="Could not run codex login status.",
        )
    return LoopStatus(
        installed=True,
        ready=ready,
        auth="login",
        detail="Codex is signed in." if ready else "Run codex login as the Fireside user.",
    )


async def _cli_json(cwd: str, *args: str) -> _Object | list[_Object]:
    async with _process(cwd, *args) as proc:
        output, _ = await proc.communicate()
        if proc.returncode:
            raise _unavailable("Could not inspect Codex configuration. Check your CLI version and login.")
        return json.loads(output)


async def _overrides(cwd: str, model: str) -> list[str]:
    servers = await _cli_json(cwd, "mcp", "list", "--json")
    catalog = await _cli_json(cwd, "debug", "models")
    if not isinstance(servers, list) or not isinstance(catalog, dict):
        raise _unavailable("Unexpected Codex configuration format.")
    options = list(_OVERRIDES)
    for server in servers:
        name = server["name"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise _unavailable("A configured MCP server cannot be disabled. Use a dedicated CODEX_HOME.")
        options.append(f"mcp_servers.{name}.enabled=false")
    if not any(entry["slug"] == model for entry in catalog["models"]):
        raise _unavailable("The selected model is unavailable in the signed-in Codex catalog.")
    for entry in catalog["models"]:
        entry.update(
            tool_mode=None,
            multi_agent_version=None,
            experimental_supported_tools=[],
            supports_search_tool=False,
            node_repl_disabled=True,
            apply_patch_tool_type=None,
        )
    path = Path(cwd) / "models.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    options.append(f"model_catalog_json={json.dumps(str(path))}")
    return [arg for option in options for arg in ("-c", option)]


class _Server:
    def __init__(self, proc: asyncio.subprocess.Process, cwd: str) -> None:
        self.cwd = cwd
        if proc.stdin is None or proc.stdout is None:
            raise RuntimeError("Missing Codex pipes")
        self.writer = proc.stdin
        self.reader = proc.stdout
        self.counter = 0

    async def send(self, **message: object) -> None:
        self.writer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
        await self.writer.drain()

    async def receive(self) -> _Object:
        line = await self.reader.readline()
        if not line:
            raise _unavailable("Codex app-server stopped. Check your CLI version and login.")
        return json.loads(line)

    async def rpc(self, method: str, **params: object) -> _Object:
        self.counter += 1
        await self.send(id=self.counter, method=method, params=params)
        while True:
            message = await self.receive()
            if "id" not in message:
                continue  # Background notifications outside a turn, including the resumed thread's prior usage.
            if message["id"] != self.counter or "result" not in message:
                raise _unavailable(f"Codex rejected {method}. Check your CLI version and login.")
            return message["result"]


@asynccontextmanager
async def _server(model: str) -> AsyncGenerator[_Server]:
    with tempfile.TemporaryDirectory(prefix="fireside-codex-") as cwd:
        options = await _overrides(cwd, model)
        work = Path(cwd) / "work"
        work.mkdir()
        async with _process(str(work), "app-server", *options) as proc:
            server = _Server(proc, str(work))
            await server.rpc(
                "initialize", clientInfo={"name": "fireside", "version": "1.0"}, capabilities={"experimentalApi": True}
            )
            await server.send(method="initialized")
            yield server


def _strict(schema: _Object) -> _Object:
    """Codex sends strict output schemas. Pydantic checks field lengths and all other constraints on return."""
    for field, value in schema.items():
        if field in ("properties", "$defs"):
            for child in value.values():
                _strict(child)
        elif isinstance(value, dict):
            _strict(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    _strict(item)
    if "properties" in schema:
        schema.update(additionalProperties=False, required=list(schema["properties"]))
    for key in ("default", "minLength", "maxLength"):
        schema.pop(key, None)
    return schema


def _prompt(request: LoopRequest[Any]) -> str:
    parts = []
    if request.history:
        history = [message.model_dump(mode="json") for message in request.history]
        parts.append("Prior dialogue (JSON):\n" + json.dumps(history, ensure_ascii=False))
    parts.append(request.prompt)
    if request.ephemeral_prompt:
        parts.append(request.ephemeral_prompt)
    if request.tool_choice == "none":
        parts.append("Answer with text only. No tools may be called on this turn.")
    return "\n\n".join(parts)


class _Run:
    """State scoped to one logical run, including a possible completion repair."""

    def __init__(
        self,
        request: LoopRequest[Any],
        capture: LoopCapture,
        spec: ModelSpec,
        *,
        effort: ReasoningEffort | None = None,
    ) -> None:
        self.request = request
        self.capture = capture
        self.spec = spec
        self.effort = effort
        self.model = spec.api_model
        self.host = ToolHost.for_request(request)
        self.thread = ""
        self.usage = Usage()
        self.total = 0
        self.parts: dict[str, tuple[TextPartKey, str]] = {}
        self.outcome: Outcome = "failed"

    async def open(self, server: _Server, name: str | None) -> None:
        request = self.request
        params: _Object = {
            "model": self.model,
            "modelProvider": "openai",
            "cwd": server.cwd,
            "baseInstructions": request.instructions,
            "approvalPolicy": "never",
            "sandbox": "read-only",
        }
        if self.effort is not None:
            params["config"] = {"model_reasoning_effort": self.effort}
        parent = None
        if name:
            result = await server.rpc("thread/list", searchTerm=name, currentAccountOnly=True)
            parent = next((t["id"] for t in result["data"] if t.get("name") == name), None)
        if parent:
            if request.ephemeral:
                result = await server.rpc("thread/fork", **params, threadId=parent, ephemeral=True, excludeTurns=True)
            else:
                result = await server.rpc("thread/resume", **params, threadId=parent, excludeTurns=True)
        else:
            tools = [
                {"type": "function", "name": tool.name, "description": tool.description, "inputSchema": tool.parameters}
                for tool in self.host.tools
            ]
            result = await server.rpc(
                "thread/start", **params, ephemeral=not name or request.ephemeral, environments=[], dynamicTools=tools
            )
        # project_doc_max_bytes excludes project files, but a global AGENTS.md can still be attached.
        if result.get("instructionSources"):
            raise _unavailable("Codex loaded external instructions. Use a clean CODEX_HOME and run codex login.")
        self.thread = result["thread"]["id"]
        self.model = result["model"]
        if name and not parent and not request.ephemeral:
            await server.rpc("thread/name/set", threadId=self.thread, name=name)

    async def _tool(self, server: _Server, message: _Object, turn: str) -> None:
        params = message["params"]
        if message["method"] != "item/tool/call" or params["threadId"] != self.thread or params["turnId"] != turn:
            raise _unavailable("Unexpected request from Codex app-server.")
        if self.request.tool_choice == "none":
            raise ProviderError(ErrorCode.E_MODEL_OUTPUT_INVALID, "Codex called a tool on a text-only turn.", "codex")
        reply = await self.host.call(params["tool"], params["arguments"], call_id=params["callId"])
        await server.send(
            id=message["id"],
            result={"success": not reply.is_error, "contentItems": [{"type": "inputText", "text": reply.text}]},
        )

    def _account(self, tokens: _Object) -> None:
        # 'total' spans earlier turns too. Only count a newly reported model response, using 'last'.
        total = tokens["total"]["totalTokens"]
        if total == self.total:
            return
        self.total = total
        last = tokens["last"]
        self.capture.requests += 1
        self.usage += Usage(
            tokens_in=last["inputTokens"],
            tokens_out=last["outputTokens"],
            tokens_cache_read=last["cachedInputTokens"],
            tokens_cache_write=last.get("cacheWriteInputTokens", 0),
        )
        if self.capture.requests > self.request.max_tool_calls + 3:
            raise ProviderError(ErrorCode.E_MODEL_OUTPUT_INVALID, "Codex exceeded the model request limit.", "codex")

    async def turn(self, server: _Server, prompt: str) -> str:
        request = self.request
        request.deps.check_cancel()
        params: _Object = {"threadId": self.thread, "input": [{"type": "text", "text": prompt}], "environments": []}
        if self.effort is not None:
            params["effort"] = self.effort
        if issubclass(request.output_type, BaseModel):
            params["outputSchema"] = _strict(request.output_type.model_json_schema())
        turn = (await server.rpc("turn/start", **params))["turn"]["id"]
        try:
            return await self._read(server, turn)
        except BaseException:
            # The child is also closed on every exit, even if the transport is already gone.
            with suppress(OSError):
                async with asyncio.timeout(1):
                    await server.send(
                        id="stop", method="turn/interrupt", params={"threadId": self.thread, "turnId": turn}
                    )
            raise

    def _delta(self, params: _Object) -> None:
        item_id = params["itemId"]
        key, previous = self.parts.get(item_id, (TextPartKey(self.capture.requests, len(self.parts)), ""))
        text = previous + params["delta"]
        self.parts[item_id] = key, text
        if self.request.on_text:
            self.request.on_text(key, text)
        if self.request.on_output:
            self.request.on_output(text)

    def _item(self, method: str, item: _Object) -> str | None:
        if item["type"] not in _ITEMS:
            raise _unavailable("Codex attempted a built-in tool outside the Fireside catalogue.")
        if method == "item/completed" and item["type"] == "agentMessage":
            text = item["text"]
            if self.request.on_response:
                self.request.on_response((text,))
            return text
        return None

    @staticmethod
    def _completed(status: str) -> None:
        if status == "interrupted":
            raise DomainError(ErrorCode.E_INTERRUPTED, "Codex interrupted the turn.")
        if status != "completed":
            raise ProviderError(ErrorCode.E_PROVIDER_REJECTED, "Codex failed to complete the turn.", "codex")

    async def _read(self, server: _Server, turn: str) -> str:
        final = ""
        while True:
            message = await server.receive()
            self.request.deps.check_cancel()
            method = message["method"]
            params = message["params"]
            if "id" in message:
                await self._tool(server, message, turn)
            elif method == "turn/completed" and params["turn"]["id"] == turn:
                self._completed(params["turn"]["status"])
                return final
            elif params.get("turnId") == turn:
                if method == "model/rerouted":
                    self.model = params["toModel"]
                elif method == "thread/tokenUsage/updated":
                    self._account(params["tokenUsage"])
                elif method == "item/agentMessage/delta":
                    self._delta(params)
                elif method in ("item/started", "item/completed"):
                    final = self._item(method, params["item"]) or final

    async def finish(self, gateway: Gateway, started: float) -> None:
        spec = self.spec
        ctx = self.request.ctx
        usage = self.usage
        known = spec.price_known and self.model == spec.api_model and bool(self.capture.requests)
        cost = (
            spec.call_cost(usage.tokens_in, usage.tokens_out, usage.tokens_cache_read, usage.tokens_cache_write)
            if known
            else 0
        )
        record = UsageRecord(
            id=new_usage_id(),
            ts=gateway.clock.now(),
            purpose=self.request.purpose,
            world_id=ctx.world_id,
            game_id=ctx.game_id,
            seat_id=ctx.seat_id,
            job_id=ctx.job_id,
            trace_id=ctx.trace_id or trace_id.get(),
            provider="codex",
            model=f"openai:{self.model}",
            outcome=self.outcome,
            latency_ms=int((time.monotonic() - started) * 1000),
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            tokens_cache_read=usage.tokens_cache_read,
            tokens_cache_write=usage.tokens_cache_write,
            cost_usd_micros=cost,
            cost_unknown=not known,
        )
        self.capture.usage = record
        await gateway.ledger.safe_record(record)


async def _complete[T: BaseModel | str](run: _Run, server: _Server, request: LoopRequest[T]) -> T:
    prompt = _prompt(request)
    for attempt in range(2):
        text = await run.turn(server, prompt)
        try:
            output = (
                request.output_type.model_validate_json(text, strict=True)
                if issubclass(request.output_type, BaseModel)
                else text
            )
        except OutputError:
            prompt = "Return a complete answer satisfying the supplied JSON Schema."
            continue
        check = request.deps.completion_check
        if check is not None and (feedback := await check()):
            prompt = feedback
            continue
        run.outcome = "repaired" if attempt else "ok"
        return cast(T, output)
    raise ProviderError(ErrorCode.E_MODEL_OUTPUT_INVALID, "Codex did not complete the requested output.", "codex")


class CodexAgent:
    """Only the thread name survives between runs. Codex persists and resumes the conversation."""

    def __init__(self, gateway: Gateway, conversation: Conversation | None) -> None:
        self.gateway = gateway
        self.closed = False
        self.task: asyncio.Task[Any] | None = None
        self.name: str | None = None
        if conversation:
            key = f"{gateway.secrets.home.resolve()}\0{conversation.key}"
            self.name = "Fireside-" + hashlib.sha256(key.encode()).hexdigest()

    async def run[T: BaseModel | str](self, request: LoopRequest[T], capture: LoopCapture) -> LoopResult[T]:
        if self.closed:
            raise DomainError(ErrorCode.E_INTERRUPTED, "The conversation is closed.")
        ensure_outside_write_transaction(request.purpose)
        gateway = self.gateway
        spec = codex_model(gateway, request.purpose, request.ctx)
        effort = gateway.reasoning_effort(request.purpose, spec)
        timeout = gateway.config.providers[spec.provider].timeout_s or gateway.config.timeout_s
        run = _Run(request, capture, spec, effort=effort)
        started = time.monotonic()
        self.task = asyncio.current_task()
        try:
            request.deps.check_cancel()
            async with asyncio.timeout(timeout), gateway.limiter.slot(spec.provider), _server(spec.api_model) as server:
                await run.open(server, self.name)
                output = await _complete(run, server, request)
        except (asyncio.CancelledError, DomainError) as exc:
            if isinstance(exc, asyncio.CancelledError) or exc.code in (ErrorCode.E_INTERRUPTED, ErrorCode.E_CANCELLED):
                run.outcome = "cancelled"
            raise
        except TimeoutError:
            raise _unavailable("Codex exceeded the configured timeout.") from None
        except (OSError, json.JSONDecodeError, KeyError):
            raise _unavailable("Could not communicate with Codex. Check the CLI installation and login.") from None
        finally:
            self.task = None
            await run.finish(gateway, started)
        return LoopResult(output=output, requests=capture.requests, usage=capture.usage)

    def cancel(self) -> None:
        if self.task and not self.task.cancelling():
            self.task.cancel()

    def close(self) -> None:
        self.closed = True
        self.cancel()


class CodexLoop:
    name = "codex"
    tool_names = PrefixedToolNames()

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    def agent(self, conversation: Conversation | None = None) -> CodexAgent:
        return CodexAgent(self.gateway, conversation)

    async def run[T: BaseModel | str](self, request: LoopRequest[T], capture: LoopCapture) -> LoopResult[T]:
        return await self.agent().run(request, capture)
