"""Tool dispatch, validation, limits, cancellation and result recording."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest
from agent_fixtures import InstructionOut
from fireside.agents.config import AgentsConfig
from fireside.agents.loop import LoopRequest, LoopTool
from fireside.models.agents import HarnessSettings
from fireside.agents.tool_host import ToolHost
from fireside.agents.tools import ENOUGH, TOOL_NAME_RULE, TurnDeps, define_tool
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside.models.llm import CallContext


def _deps(*, max_tool_calls: int = 4, cancel_check=None) -> TurnDeps:
    return TurnDeps(
        role="npc",
        max_tool_calls=max_tool_calls,
        ctx=CallContext(game_id="gam_1", seat_id="seat_1", cancel_check=cancel_check),
        config=AgentsConfig(),
    )


async def recall(deps: TurnDeps, query: str) -> list[str]:
    """Recall memories relevant to the query."""
    return ["The door is red.", f"Query: {query}"]


async def peek(deps: TurnDeps) -> str:
    """Look around."""
    return "At the door."


def _host(*tools: LoopTool, deps: TurnDeps | None = None, on_status: Callable[[str], None] | None = None) -> ToolHost:
    return ToolHost(tools, deps or _deps(), on_status=on_status)


RECALL = define_tool(recall)
PEEK = define_tool(peek)


async def test_call_runs_tool_and_records_with_ms_and_preview():
    deps = _deps()
    host = _host(RECALL, PEEK, deps=deps)
    reply = await host.call("recall", {"query": "door"})
    assert not reply.is_error and reply.text == "The door is red.\nQuery: door"
    [record] = deps.tool_calls
    assert record.name == "recall" and record.args == {"query": "door"}
    assert record.ms is not None and record.ms >= 0 and record.error is None
    assert record.result_preview == "The door is red.\nQuery: door"
    scalar = await host.call("peek", {})
    assert scalar.text == "At the door."
    assert len(deps.tool_calls) == 2


async def test_long_result_is_truncated_in_preview_only():
    async def long_read(deps: TurnDeps) -> str:
        """Read a long passage."""
        return "x" * 500

    deps = _deps()
    reply = await _host(define_tool(long_read), deps=deps).call("long_read", {})
    assert reply.text == "x" * 500
    assert len(deps.tool_calls[0].result_preview) == deps.config.tool_result_preview_chars


async def test_unknown_tool_replies_with_reason_and_records():
    deps = _deps()
    reply = await _host(RECALL, deps=deps).call("shell", {"cmd": "ls"})
    assert reply.is_error and "Unknown tool: shell" in reply.text
    [record] = deps.tool_calls
    assert record.name == "shell" and "Unknown tool" in record.error
    assert (await _host(RECALL, deps=deps).call("recall", {"query": "door"})).is_error is False


async def test_missing_extra_and_wrong_type_arguments_are_named():
    deps = _deps()
    host = _host(RECALL, deps=deps)
    missing = await host.call("recall", {})
    assert missing.is_error and "Missing argument query" in missing.text
    extra = await host.call("recall", {"query": "door", "nope": 1})
    assert extra.is_error and "Unknown argument nope" in extra.text
    wrong = await host.call("recall", {"query": {"x": 1}})
    assert wrong.is_error and "Argument query is invalid" in wrong.text
    assert [r.error for r in deps.tool_calls] == [missing.text, extra.text, wrong.text]


async def test_validation_and_not_found_go_back_to_model():
    async def read_wiki(deps: TurnDeps, id: str) -> str:
        """Read a document."""
        raise ValidationError("Document is outside this world")

    async def open_door(deps: TurnDeps) -> str:
        """Open the door."""
        raise DomainError(ErrorCode.E_NOT_FOUND, "No such door")

    deps = _deps()
    host = _host(define_tool(read_wiki), define_tool(open_door), deps=deps)
    reply = await host.call("read_wiki", {"id": "w1"})
    assert reply.is_error and reply.text == "Document is outside this world"
    assert deps.fatal is None
    reply2 = await host.call("open_door", {})
    assert reply2.is_error and reply2.text == "No such door"
    assert deps.fatal is None
    assert [r.error for r in deps.tool_calls] == [
        "ValidationError: Document is outside this world",
        "DomainError: No such door",
    ]


async def test_per_turn_limit_returns_enough_and_skips_execution():
    ran: list[str] = []
    statuses: list[str] = []

    async def spy(deps: TurnDeps) -> str:
        """Observe the room."""
        ran.append("x")
        return "OK"

    tool = define_tool(spy, status="Looking")
    deps = _deps(max_tool_calls=1)
    host = _host(tool, deps=deps, on_status=statuses.append)
    first = await host.call("spy", {})
    assert first.text == "OK" and not first.is_error
    second = await host.call("spy", {})
    assert second.text == ENOUGH and not second.is_error
    assert ran == ["x"]
    record = deps.tool_calls[1]
    assert record.error == "limit" and record.result_preview == ENOUGH
    assert statuses == ["Looking"]


async def test_status_emitted_only_for_declared_tools_and_only_on_execution():
    statuses: list[str] = []
    deps = _deps()
    host = _host(define_tool(peek, status="Looking"), RECALL, deps=deps, on_status=statuses.append)
    await host.call("recall", {"query": "door"})
    assert statuses == []
    await host.call("peek", {})
    assert statuses == ["Looking"]
    await host.call("peek", {"nope": 1})
    assert statuses == ["Looking"]


async def test_status_callback_none_is_fine():
    reply = await _host(define_tool(peek, status="Looking")).call("peek", {})
    assert reply.text == "At the door."


async def test_provider_error_aborts_run_and_is_recorded():
    boom = ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "Model service unavailable", provider="test")

    async def broken(deps: TurnDeps) -> str:
        """Simulate a failing tool."""
        raise boom

    deps = _deps()
    host = _host(define_tool(broken), deps=deps)
    with pytest.raises(ProviderError) as exc:
        await host.call("broken", {})
    assert exc.value is boom and deps.fatal is boom
    [record] = deps.tool_calls
    assert record.error == "ProviderError: Model service unavailable" and record.ms is not None
    with pytest.raises(ProviderError) as again:
        deps.check_cancel()
    assert again.value is boom


async def test_unexpected_error_aborts_run():
    async def broken(deps: TurnDeps) -> str:
        """Simulate a failing tool."""
        raise RuntimeError("Disk full")

    deps = _deps()
    with pytest.raises(RuntimeError, match="Disk full"):
        await _host(define_tool(broken), deps=deps).call("broken", {})
    assert isinstance(deps.fatal, RuntimeError)


async def test_outer_timeout_aborts_slow_tool_and_records_cancellation():
    async def slow(deps: TurnDeps) -> str:
        """Simulate a slow response."""
        await asyncio.sleep(10)
        return "OK"

    deps = _deps()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await _host(define_tool(slow), deps=deps).call("slow", {})
    assert isinstance(deps.fatal, asyncio.CancelledError) and "CancelledError" in deps.tool_calls[0].error


async def test_cancel_inside_tool_aborts_and_is_recorded():
    cancel = DomainError(ErrorCode.E_CANCELLED, "Cancelled by user")

    async def cancelled(deps: TurnDeps) -> str:
        """Simulate an interrupted tool."""
        raise cancel

    deps = _deps()
    with pytest.raises(DomainError) as exc:
        await _host(define_tool(cancelled), deps=deps).call("cancelled", {})
    assert exc.value is cancel and deps.fatal is cancel
    assert "E_CANCELLED" in deps.tool_calls[0].error or "Cancelled by user" in deps.tool_calls[0].error


async def test_cancel_check_at_entry_raises_without_recording():
    def stop() -> None:
        raise DomainError(ErrorCode.E_CANCELLED, "Cancelled by user")

    deps = _deps(cancel_check=stop)
    with pytest.raises(DomainError):
        await _host(RECALL, deps=deps).call("recall", {"query": "door"})
    assert deps.tool_calls == []


async def test_cancelled_error_inside_tool_aborts():
    async def cancelled(deps: TurnDeps) -> str:
        """Simulate an interrupted tool."""
        raise asyncio.CancelledError

    deps = _deps()
    with pytest.raises(asyncio.CancelledError):
        await _host(define_tool(cancelled), deps=deps).call("cancelled", {})
    assert isinstance(deps.fatal, asyncio.CancelledError)


async def test_for_request_takes_tools_deps_and_status_callback():
    deps = _deps()
    statuses: list[str] = []
    request = LoopRequest(
        purpose="gm_turn",
        name="gm.gam_1",
        prompt="Defend the door.",
        instructions="You direct the scene.",
        output_type=InstructionOut,
        tools=(define_tool(peek, status="Looking"),),
        harness=HarnessSettings(),
        ctx=deps.ctx,
        deps=deps,
        max_tool_calls=4,
        on_tool_status=statuses.append,
    )
    host = ToolHost.for_request(request)
    assert host.deps is deps and [t.name for t in host.tools] == ["peek"]
    reply = await host.call("peek", {})
    assert reply.text == "At the door." and statuses == ["Looking"]


def test_define_tool_rejects_non_compliant_names():
    async def BadName(deps: TurnDeps) -> str:
        """Exercise invalid tool names."""
        return "x"

    with pytest.raises(RuntimeError, match="Invalid tool name"):
        define_tool(BadName)
    assert TOOL_NAME_RULE.fullmatch("recall") and TOOL_NAME_RULE.fullmatch("mcp__fireside_recall")
    assert TOOL_NAME_RULE.fullmatch("X") is None and TOOL_NAME_RULE.fullmatch("a" * 41) is None


def test_check_tool_names_rejects_bad_names_and_duplicates():
    from fireside.agents.tools import check_tool_names

    assert check_tool_names(n for n in ("search_wiki", "read_wiki")) == ("search_wiki", "read_wiki")
    with pytest.raises(RuntimeError, match="[Dd]uplicate"):
        check_tool_names(("search_wiki", "search_wiki"))
    with pytest.raises(RuntimeError, match="Invalid"):
        check_tool_names(("SearchWiki",))
    with pytest.raises(RuntimeError, match="Invalid"):
        check_tool_names(("a" * 41,))


def test_host_refuses_a_catalog_with_duplicate_names():
    with pytest.raises(RuntimeError, match="[Dd]uplicate"):
        ToolHost((RECALL, RECALL), _deps())


async def test_output_budget_never_truncates_repeated_enough_or_errors_to_empty():
    from fireside.agents.tools import ToolOutputBudget

    async def big_page(deps: TurnDeps) -> str:
        """Return a data page sized to consume nearly the whole budget."""
        return "a" * 450

    async def bad_edit(deps: TurnDeps) -> str:
        """Return an actionable validation error."""
        raise ValidationError("Anchor not found; copy verbatim text.")

    budget = ToolOutputBudget(page_chars=500, remaining=600)
    deps = TurnDeps(
        role="authoring_assistant",
        ctx=CallContext(),
        config=AgentsConfig(),
        max_tool_calls=10,
        output_budget=budget,
    )
    host = ToolHost((define_tool(big_page), define_tool(bad_edit)), deps)

    # Errors are never charged against the data budget and stay intact.
    err = await host.call("bad_edit", {})
    assert err.is_error and err.text == "Anchor not found; copy verbatim text."
    assert budget.remaining == 600

    # Consume almost the whole budget with one valid data page.
    ok = await host.call("big_page", {})
    assert not ok.is_error and len(ok.text) == 450
    assert budget.remaining == 150

    # First, second, and third calls after exhaustion all receive the complete ENOUGH notice (never "").
    for _ in range(3):
        notice = await host.call("big_page", {})
        assert notice.text == ENOUGH and not notice.is_error
    assert budget.remaining == 150


async def test_output_budget_caps_oversized_error_to_page_chars_without_draining_budget():
    from fireside.agents.tools import ToolOutputBudget

    async def huge_error(deps: TurnDeps) -> str:
        """Raise an overly long validation error."""
        raise ValidationError("x" * 1000)

    budget = ToolOutputBudget(page_chars=500, remaining=500)
    deps = TurnDeps(
        role="authoring_assistant",
        ctx=CallContext(),
        config=AgentsConfig(),
        max_tool_calls=5,
        output_budget=budget,
    )
    host = ToolHost((define_tool(huge_error),), deps)
    reply = await host.call("huge_error", {})
    assert reply.is_error and len(reply.text) == 500
    assert budget.remaining == 500


async def test_failed_calls_count_toward_per_turn_call_budget_and_halt_error_loops():
    async def bad_tool(deps: TurnDeps) -> str:
        """Always fail with a domain validation error."""
        raise ValidationError("Invalid edit request")

    deps = _deps(max_tool_calls=3)
    host = _host(RECALL, define_tool(bad_tool), deps=deps)

    # 3 distinct failures consume the entire per-turn call budget.
    r1 = await host.call("unknown_tool", {})
    r2 = await host.call("recall", {"wrong": 1})
    r3 = await host.call("bad_tool", {})
    assert r1.is_error and r2.is_error and r3.is_error
    assert len(deps.tool_calls) == 3

    # Once the per-turn call budget is spent, every non-terminal call returns ENOUGH (even unknown or bad args).
    for name, args in (("unknown_tool", {}), ("recall", {"wrong": 1}), ("recall", {"query": "door"})):
        reply = await host.call(name, args)
        assert not reply.is_error and reply.text == ENOUGH
        assert deps.tool_calls[-1].error == "limit"
