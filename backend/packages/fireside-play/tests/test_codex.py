"""Codex v2 wire contract and publication through the real table, without a CLI, login or network."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError

from fireside_agents.config import AgentsConfig
from fireside_agents.host import AgentHost
from fireside_agents.loop import Conversation
from fireside_agents.loops import build_loop, codex, probe_loop
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_agents.templates import ConfigTemplateSource
from fireside_agents.tools import define_tool
from fireside_llm.config import LlmConfig
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_models.authoring import AuthoringAnswer
from fireside_models.llm import CallContext, Message, Purpose
from fireside_play.service.replays import ReplayService
from fireside_play.service.seat_agent import SeatAgent
from fireside_store.orm.transaction import transaction_scope

MODEL = "openai:gpt-6.1-sol"


class Wire:
    """Script the CLI's stdout at the process boundary. Never invoke an installed Codex."""

    def __init__(self):
        self.turns = []
        self.calls = []
        self.replies = []
        self.threads = {}
        self.started = asyncio.Event()
        self.total = 0
        self.traces = []

    async def record(self, trace):
        self.traces.append(trace)

    @asynccontextmanager
    async def process(self, cwd, *args):
        self.args = args
        self.returncode = 0
        if args[0] == "app-server":
            assert "mcp_servers.unrelated.enabled=false" in args
            assert "features.shell_tool=false" in args and "features.hooks=false" in args
            assert not list(Path(cwd).iterdir())
            catalog = json.loads((Path(cwd).parent / "models.json").read_text())
            assert catalog["models"][0]["tool_mode"] is None
            self.stdin = self
            self.stdout = asyncio.StreamReader()
        yield self

    async def communicate(self):
        if self.args[0] == "login":
            return b"", b""
        result = (
            [{"name": "unrelated"}]
            if self.args[0] == "mcp"
            else {"models": [{"slug": "gpt-6.1-sol", "tool_mode": "code"}]}
        )
        return json.dumps(result).encode(), b""

    async def drain(self):
        pass

    def emit(self, **message):
        self.stdout.feed_data(json.dumps(message).encode() + b"\n")

    def write(self, raw):
        message = json.loads(raw)
        if "result" in message:
            self.replies.append(message["result"])
            return
        method = message["method"]
        params = message.get("params", {})
        self.calls.append((method, params))
        if method in ("initialized", "turn/interrupt"):
            return
        result = {}
        if method == "thread/list":
            result = {"data": [{"name": name, "id": tid} for name, tid in self.threads.items()]}
        elif method == "thread/name/set":
            self.threads[params["name"]] = params["threadId"]
        elif method in ("thread/start", "thread/fork", "thread/resume"):
            assert params["approvalPolicy"] == "never" and params["sandbox"] == "read-only"
            tid = params["threadId"] if method == "thread/resume" else f"thread-{len(self.threads)}"
            result = {"thread": {"id": tid}, "model": params["model"]}
        elif method == "turn/start":
            self.emit(id=message["id"], result={"turn": {"id": "turn"}})
            self.started.set()
            self.play(params["threadId"], self.turns.pop(0))
            return
        self.emit(id=message["id"], result=result)

    def play(self, tid, items):
        if items is None:
            return  # Simulate a provider waiting indefinitely.
        status = "completed"
        for number, item in enumerate(items):
            ids = {"threadId": tid, "turnId": "turn"}
            if isinstance(item, str):
                key = f"message-{number}"
                for piece in (item[:9], item[9:]):
                    self.emit(method="item/agentMessage/delta", params={**ids, "itemId": key, "delta": piece})
                self.emit(
                    method="item/completed", params={**ids, "item": {"type": "agentMessage", "id": key, "text": item}}
                )
            elif "status" in item:
                status = item["status"]
                break
            elif "type" in item:
                self.emit(method="item/started", params={**ids, "item": item})
                break
            else:
                self.emit(method="item/tool/call", id=100 + number, params={**ids, "callId": f"call-{number}", **item})
            self.total += 17
            tokens = {
                "total": {"totalTokens": self.total},
                "last": {"inputTokens": 12, "cachedInputTokens": 2, "outputTokens": 5},
            }
            self.emit(method="thread/tokenUsage/updated", params={**ids, "tokenUsage": tokens})
        self.emit(method="turn/completed", params={"threadId": tid, "turn": {"id": "turn", "status": status}})

    def requests(self, method):
        return [params for name, params in self.calls if name == method]


@pytest.fixture
async def wire(bench, monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    wire = Wire()
    monkeypatch.setattr(codex, "_process", wire.process)
    gateway = build_gateway(
        LlmConfig.model_validate(
            {
                "providers": {"openai": {"kind": "openai"}},
                "models": {
                    MODEL: {
                        "provider": "openai",
                        "model": "gpt-6.1-sol",
                        "tools": True,
                        "price_in": 1000000,
                        "price_out": 2000000,
                    }
                },
                "slots": {"default": MODEL},
            }
        ),
        repos=bench.env.repos,
        transaction=transaction_scope,
        clock=bench.env.clock,
        secrets=InMemorySecretsStore(),
    )
    config = AgentsConfig(loop="codex")
    host = AgentHost(gateway, config=config, templates=ConfigTemplateSource(config), traces=wire, windows=bench.windows)
    monkeypatch.setattr(bench.turns, "agent_host", host)
    yield wire
    await gateway.aclose()


async def test_codex_selection_and_login_are_independent_of_http_credentials(bench, wire):
    host = bench.turns.agent_host
    gateway = host.gateway
    assert isinstance(build_loop("codex", gateway=gateway), codex.CodexLoop)
    status = await probe_loop("codex", gateway)
    assert status.ready and status.auth == "login"
    config = AgentsConfig.model_validate({"roles": {"gm": {"loop": "codex"}}})
    mixed = AgentHost(gateway, config=config, templates=ConfigTemplateSource(config))
    assert (await mixed.instance("gm", "gm_prep")).loop.name == "codex"
    assert isinstance((await mixed.instance("player", "seat_turn")).loop, PydanticAiLoop)
    assert host.context_model(await host.template("authoring_assistant"), "authoring_chat", CallContext()).id == MODEL
    assert gateway.decision_route(Purpose.channel_judge).model == MODEL
    with pytest.raises(ProviderError):
        gateway.resolve_model(Purpose.gm_turn, CallContext())
    assert not wire.calls


def handoff(*names):
    return {"tool": "handoff", "arguments": {"kind": "speak", "speakers": list(names)}}


async def test_codex_gm_voice_and_seat_publish_through_the_table_without_windows(bench, wire, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Codex must never access the pydantic-ai conversation store or spawn compaction.")

    for method in ("load", "save", "splice"):
        monkeypatch.setattr(bench.windows, method, forbidden)
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    wire.turns = [
        [handoff("the ferryman", "Mara"), "Private. Missing narration."],
        ["secret <narration>Fog.</narration> private"],
        ["<speech>Welcome.</speech>"],
        ["<action>Waves.</action><speech>Hello.</speech>"],
        ["<narration>Rain.</narration>", handoff("Quinn"), "private"],
    ]
    drafts = []

    def draft(*args):
        drafts.append(args[2])

    async with bench.env.read() as repos:
        agent = SeatAgent(bench.turns, game.id, gm.id, spawn=forbidden)
        await agent.take_turn(on_draft=draft)
        cursor = await repos.seat_turn_cursors.get(gm.id)
        assert cursor.last_synced_seq > 0 and not agent.busy
        assert (await bench.games.next_step(game.id)).kind == "voice"
        await agent.voice(on_draft=draft)
        assert await repos.seat_turn_cursors.get(gm.id) == cursor
        assert (await bench.games.next_step(game.id)).seat_id == mara.id
        await SeatAgent(bench.turns, game.id, mara.id, spawn=forbidden).take_turn(on_draft=draft)
        assert (await bench.games.next_step(game.id)).kind == "gm"
        await agent.aclose()
        await bench.turns.run(game.id, gm.id)
        assert (await repos.seat_turn_cursors.get(gm.id)).last_synced_seq > cursor.last_synced_seq
        assert (await bench.games.next_step(game.id)).seat_id == seats["Quinn"].id
        ledger = await bench.turns.agent_host.gateway.ledger.list()
    events = await bench.visible(game.id, gm.id)
    assert [e.text for e in events if e.kind in ("narration", "action", "speech")] == [
        "Fog.",
        "Welcome.",
        "Waves.",
        "Hello.",
        "Rain.",
    ]
    assert "Fog." in drafts and all("private" not in d.lower() and "secret" not in d for d in drafts)
    assert len(wire.threads) == 2
    assert wire.requests("thread/fork")[0]["ephemeral"] is True
    assert wire.requests("thread/resume")[0]["threadId"] == wire.requests("thread/fork")[0]["threadId"]
    prompts = [r["input"][0]["text"] for r in wire.requests("turn/start")]
    assert "<narration>" in prompts[1]
    assert "Welcome." in prompts[-1] and "Hello." in prompts[-1]
    assert "Fog." not in prompts[-1]
    assert len(ledger) == 4 and all(u.game_id == game.id and u.provider == "codex" for u in ledger)
    assert {u.purpose for u in ledger} == {"gm_turn", "gm_voice", "seat_turn"}
    assert [u.seat_id for u in ledger if u.purpose == "seat_turn"] == [mara.id]
    assert all(t.loop == "codex" and t.outcome == "ok" for t in wire.traces)
    assert wire.traces[0].tool_calls[0].name == "handoff"
    assert wire.traces[0].requests == 3 and wire.traces[-1].tokens_in == 36
    assert any(u.outcome == "repaired" and u.tokens_out == 15 and u.tokens_cache_read == 6 for u in ledger)
    async with transaction_scope():
        for trace in wire.traces:
            await bench.env.repos.agent_traces.add(trace)
    async with bench.env.read():
        replay = await (await bench.env.load(ReplayService)).export(game.id)
    assert replay["usage"]["tokens_cache_read"] == sum(u.tokens_cache_read for u in ledger)
    assert [t["tokens_cache_read"] for t in replay["traces"]] == [t.tokens_cache_read for t in wire.traces]


async def test_structured_output_and_tool_errors_use_the_same_host(bench, wire):
    calls = []

    async def inspect_room(deps, *, number: int) -> str:
        """Look inside one room."""
        calls.append(number)
        return "Clear."

    wire.turns = [
        [
            {"tool": "inspect_room", "arguments": {"number": "invalid"}},
            {"tool": "inspect_room", "arguments": {"number": 7}},
            '{"answer":3}',
        ],
        ['{"answer":"Ready","citation_ids":["doc"]}'],
    ]
    agent = await bench.turns.agent_host.instance("authoring_assistant", "authoring_chat")
    result = await agent.run(
        instructions="Workshop",
        prompt="Check.",
        ctx=CallContext(),
        output_type=AuthoringAnswer,
        history=(Message(role="assistant", content="Remember the hall."),),
        tools=[define_tool(inspect_room)],
    )
    assert result.output == AuthoringAnswer(answer="Ready", citation_ids=("doc",)) and result.commit is None
    assert calls == [7] and [r["success"] for r in wire.replies] == [False, True]
    assert wire.requests("thread/start")[0]["ephemeral"]
    assert wire.requests("thread/start")[0]["dynamicTools"][0]["inputSchema"]["additionalProperties"] is False
    req = wire.requests("turn/start")[0]
    assert "Remember the hall." in req["input"][0]["text"]
    assert req["outputSchema"]["additionalProperties"] is False
    assert req["outputSchema"]["required"] == ["answer", "citation_ids"]
    assert "default" not in req["outputSchema"]["properties"]["citation_ids"]


@pytest.mark.parametrize(
    ("items", "code"),
    [
        ([{"status": "interrupted"}], ErrorCode.E_INTERRUPTED),
        ([{"type": "commandExecution"}], ErrorCode.E_PROVIDER_UNAVAILABLE),
        ([handoff("Mara")], ErrorCode.E_MODEL_OUTPUT_INVALID),
    ],
)
async def test_no_execution_outside_catalogue_or_on_voice_turns(bench, wire, items, code):
    wire.turns = [items]
    agent = await bench.turns.agent_host.instance("gm", "gm_voice")
    with pytest.raises(DomainError) as caught:
        await agent.run(
            instructions="Scene", prompt="Speak", ctx=CallContext(), output_type=str, tool_choice="none", ephemeral=True
        )
    assert caught.value.code == code and not wire.replies and not wire.traces[0].tool_calls


async def test_cancel_interrupts_a_waiting_app_server_and_keeps_its_trace(bench, wire):
    wire.turns = [None]
    host = bench.turns.agent_host
    agent = await host.agent("player", Conversation(key="seat_a"))
    instance = await host.instance("player", "seat_turn")
    task = asyncio.create_task(
        instance.run(instructions="Role", prompt="Speak", ctx=CallContext(), output_type=str, agent=agent)
    )
    await asyncio.wait_for(wire.started.wait(), timeout=3)
    agent.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert wire.requests("turn/interrupt") == [{"threadId": "thread-0", "turnId": "turn"}]
    assert wire.traces[0].outcome == "cancelled"
    async with bench.env.read():
        assert (await host.gateway.ledger.list())[0].outcome == "cancelled"


async def test_offline_override_never_launches_a_live_cli(bench, monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("A real model must never be contacted in offline mode.")

    monkeypatch.setattr(codex, "_overrides", forbidden)
    host = AgentHost(bench.turns.agent_host.gateway, config=AgentsConfig(loop="codex"))
    agent = await host.instance("player", "seat_turn")
    with pytest.raises(DomainError) as caught:
        await agent.run(prompt="Check", instructions="Test", ctx=CallContext(), output_type=str)
    assert caught.value.code == ErrorCode.E_VALIDATION


async def test_exhausted_completion_check_does_not_publish_a_turn(bench, wire):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    wire.turns = [[handoff("Mara"), "No public text"], ["Still missing"]]
    async with bench.env.read() as repos:
        with pytest.raises(ProviderError) as caught:
            await bench.turns.run(game.id, gm.id)
        assert caught.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
        assert (await bench.games.next_step(game.id)).kind == "gm"
        assert await repos.seat_turn_cursors.get(gm.id) is None
        assert (await bench.turns.agent_host.gateway.ledger.list())[0].outcome == "failed"
    assert wire.traces[0].outcome == "failed" and len(wire.requests("turn/start")) == 2


async def test_failed_login_probe_never_discloses_cli_output(monkeypatch, caplog):
    @asynccontextmanager
    async def missing(cwd, *args):
        raise FileNotFoundError("This message must stay private")
        yield

    monkeypatch.setattr(codex, "_process", missing)
    status = await codex.probe_auth()
    assert not status.ready and not status.installed
    assert "stay private" not in status.detail + caplog.text


async def test_codex_obeys_tool_budget_and_propagates_tool_cancellation(bench, wire):
    calls = []

    async def count(deps, *, number: int) -> str:
        """Count one mark."""
        if number == 3:
            raise DomainError(ErrorCode.E_CANCELLED, "Stopped")
        calls.append(number)
        return "Counted"

    tool = define_tool(count)
    wire.turns = [
        [
            {"tool": "count", "arguments": {"number": 1}},
            {"tool": "count", "arguments": {"number": 2}},
            "Done",
        ],
        [{"tool": "count", "arguments": {"number": 3}}],
    ]
    instance = await bench.turns.agent_host.instance("authoring_assistant", "rule_sandbox")
    args = {
        "prompt": "Count",
        "instructions": "Rules",
        "ctx": CallContext(),
        "tools": [tool],
        "output_type": str,
        "max_tool_calls": 1,
    }
    result = await instance.run(**args)
    assert result.output == "Done" and calls == [1] and result.trace.tool_calls[1].error == "limit"
    with pytest.raises(DomainError) as caught:
        await instance.run(**args)
    assert caught.value.code == ErrorCode.E_CANCELLED and len(wire.replies) == 2
    assert wire.requests("turn/interrupt") and wire.traces[-1].outcome == "cancelled"
