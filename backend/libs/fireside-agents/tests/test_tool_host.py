"""工具宿主契约（22-tool-layer.md §3.2 / §3.5）：一次 loop 调用的唯一工具执行入口。

步骤顺序即契约：取消 → 未知工具 → 参数校验 → 每回合上限 → 状态文字 → 超时计时执行 → 渲染+记录 → 返回/中止。
失败语义：模型能改正的错（未知工具、参数不合规、``E_VALIDATION`` / ``E_NOT_FOUND``）交回模型、回合继续、
记录带原因；取消与其余一切中止本次 run——记录、``deps.fatal`` 记原异常、原样上抛。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest
from fireside_agents import AgentsConfig, LoopRequest, LoopTool
from fireside_agents.model import HarnessSettings, default_profile
from fireside_agents.outputs import InstructionOut
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import ENOUGH, TOOL_NAME_RULE, TurnDeps, define_tool
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_llm import CallContext


def _deps(*, max_tool_calls: int = 4, tool_timeout_s: float = 5.0, cancel_check=None) -> TurnDeps:
    return TurnDeps(
        profile=replace(default_profile("chn_1", "actor", "seat_1"), max_tool_calls=max_tool_calls),
        ctx=CallContext(channel_id="chn_1", seat_id="seat_1", cancel_check=cancel_check),
        config=AgentsConfig(tool_timeout_s=tool_timeout_s),
    )


async def recall(deps: TurnDeps, query: str) -> list[str]:
    """回想与 query 有关的片段。"""
    return ["门是红色的。", f"问的是：{query}"]


async def peek(deps: TurnDeps) -> str:
    """看一眼四周。"""
    return "门边。"


def _host(*tools: LoopTool, deps: TurnDeps | None = None, on_status: Callable[[str], None] | None = None) -> ToolHost:
    return ToolHost(tools, deps or _deps(), on_status=on_status)


RECALL = define_tool(recall)
PEEK = define_tool(peek)


# ---------------------------------------------------------------- 成功路径


async def test_call_runs_tool_and_records_with_ms_and_preview():
    deps = _deps()
    host = _host(RECALL, PEEK, deps=deps)
    reply = await host.call("recall", {"query": "门"})
    assert not reply.is_error and reply.text == "门是红色的。\n问的是：门"  # list[str] 逐行拼接
    [record] = deps.tool_calls
    assert record.name == "recall" and record.args == {"query": "门"}
    assert record.ms is not None and record.ms >= 0 and record.error is None
    assert record.result_preview == "门是红色的。\n问的是：门"
    scalar = await host.call("peek", {})
    assert scalar.text == "门边。"
    assert len(deps.tool_calls) == 2


async def test_long_result_is_truncated_in_preview_only():
    async def long_read(deps: TurnDeps) -> str:
        """读一段长文。"""
        return "x" * 500

    deps = _deps()
    reply = await _host(define_tool(long_read), deps=deps).call("long_read", {})
    assert reply.text == "x" * 500  # 给模型的全文不截断
    assert len(deps.tool_calls[0].result_preview) == deps.config.tool_result_preview_chars


# ---------------------------------------------------------------- 交回模型的错（回合继续）


async def test_unknown_tool_replies_with_reason_and_records():
    deps = _deps()
    reply = await _host(RECALL, deps=deps).call("shell", {"cmd": "ls"})
    assert reply.is_error and "没有这个工具：shell" in reply.text
    [record] = deps.tool_calls
    assert record.name == "shell" and "没有这个工具" in record.error
    # 回合继续：宿主还能用
    assert (await _host(RECALL, deps=deps).call("recall", {"query": "门"})).is_error is False


async def test_missing_extra_and_wrong_type_arguments_are_named():
    deps = _deps()
    host = _host(RECALL, deps=deps)
    missing = await host.call("recall", {})
    assert missing.is_error and "缺少参数 query" in missing.text
    extra = await host.call("recall", {"query": "门", "nope": 1})
    assert extra.is_error and "不认识的参数 nope" in extra.text
    wrong = await host.call("recall", {"query": {"x": 1}})
    assert wrong.is_error and "参数 query 不对" in wrong.text
    assert [r.error for r in deps.tool_calls] == [missing.text, extra.text, wrong.text]  # 记录带原因


async def test_validation_and_not_found_go_back_to_model():
    async def read_wiki(deps: TurnDeps, id: str) -> str:
        """读词条。"""
        raise ValidationError("资料不在当前世界中")

    async def open_door(deps: TurnDeps) -> str:
        """开门。"""
        raise DomainError(ErrorCode.E_NOT_FOUND, "没有这扇门")

    deps = _deps()
    host = _host(define_tool(read_wiki), define_tool(open_door), deps=deps)
    reply = await host.call("read_wiki", {"id": "w1"})
    assert reply.is_error and reply.text == "资料不在当前世界中"
    assert deps.fatal is None  # 回合继续
    reply2 = await host.call("open_door", {})
    assert reply2.is_error and reply2.text == "没有这扇门"
    assert deps.fatal is None
    assert [r.error for r in deps.tool_calls] == ["ValidationError: 资料不在当前世界中", "DomainError: 没有这扇门"]


# ---------------------------------------------------------------- 上限


async def test_per_turn_limit_returns_enough_and_skips_execution():
    ran: list[str] = []
    statuses: list[str] = []

    async def spy(deps: TurnDeps) -> str:
        """看一眼。"""
        ran.append("x")
        return "好"

    tool = define_tool(spy, status="正在看…")
    deps = _deps(max_tool_calls=1)
    host = _host(tool, deps=deps, on_status=statuses.append)
    first = await host.call("spy", {})
    assert first.text == "好" and not first.is_error
    second = await host.call("spy", {})
    assert second.text == ENOUGH and not second.is_error
    assert ran == ["x"]  # 第二次没有真正执行
    record = deps.tool_calls[1]
    assert record.error == "limit" and record.result_preview == ENOUGH
    assert statuses == ["正在看…"]  # 状态文字在上限检查之后，被拦下的调用不发状态


# ---------------------------------------------------------------- 状态文字


async def test_status_emitted_only_for_declared_tools_and_only_on_execution():
    statuses: list[str] = []
    deps = _deps()
    host = _host(define_tool(peek, status="正在看…"), RECALL, deps=deps, on_status=statuses.append)
    await host.call("recall", {"query": "门"})  # 没声明 status → 不发
    assert statuses == []
    await host.call("peek", {})
    assert statuses == ["正在看…"]
    await host.call("peek", {"nope": 1})  # 参数不合规 → 不执行、不发状态
    assert statuses == ["正在看…"]


async def test_status_callback_none_is_fine():
    reply = await _host(define_tool(peek, status="正在看…")).call("peek", {})
    assert reply.text == "门边。"


# ---------------------------------------------------------------- 中止路径


async def test_provider_error_aborts_run_and_is_recorded():
    boom = ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "模型服务不可用", provider="test")

    async def broken(deps: TurnDeps) -> str:
        """会想。"""
        raise boom

    deps = _deps()
    host = _host(define_tool(broken), deps=deps)
    with pytest.raises(ProviderError) as exc:
        await host.call("broken", {})
    assert exc.value is boom and deps.fatal is boom  # 原异常原样上抛，并记进 fatal
    [record] = deps.tool_calls
    assert record.error == "ProviderError: 模型服务不可用" and record.ms is not None
    with pytest.raises(ProviderError) as again:  # 下一个检查点原样上抛
        deps.check_cancel()
    assert again.value is boom


async def test_unexpected_error_aborts_run():
    async def broken(deps: TurnDeps) -> str:
        """会炸。"""
        raise RuntimeError("磁盘满了")

    deps = _deps()
    with pytest.raises(RuntimeError, match="磁盘满了"):
        await _host(define_tool(broken), deps=deps).call("broken", {})
    assert isinstance(deps.fatal, RuntimeError)


async def test_timeout_aborts_run():
    async def slow(deps: TurnDeps) -> str:
        """想得久。"""
        await asyncio.sleep(10)
        return "好"

    deps = _deps(tool_timeout_s=0.05)
    with pytest.raises(TimeoutError):
        await _host(define_tool(slow), deps=deps).call("slow", {})
    assert isinstance(deps.fatal, TimeoutError) and "TimeoutError" in deps.tool_calls[0].error


async def test_cancel_inside_tool_aborts_and_is_recorded():
    cancel = DomainError(ErrorCode.E_CANCELLED, "用户取消")

    async def cancelled(deps: TurnDeps) -> str:
        """会被打断。"""
        raise cancel

    deps = _deps()
    with pytest.raises(DomainError) as exc:
        await _host(define_tool(cancelled), deps=deps).call("cancelled", {})
    assert exc.value is cancel and deps.fatal is cancel
    assert "E_CANCELLED" in deps.tool_calls[0].error or "用户取消" in deps.tool_calls[0].error


async def test_cancel_check_at_entry_raises_without_recording():
    def stop() -> None:
        raise DomainError(ErrorCode.E_CANCELLED, "用户取消")

    deps = _deps(cancel_check=stop)
    with pytest.raises(DomainError):
        await _host(RECALL, deps=deps).call("recall", {"query": "门"})
    assert deps.tool_calls == []  # 第 1 步自身抛出的不记调用记录


async def test_cancelled_error_inside_tool_aborts():
    async def cancelled(deps: TurnDeps) -> str:
        """会被打断。"""
        raise asyncio.CancelledError

    deps = _deps()
    with pytest.raises(asyncio.CancelledError):
        await _host(define_tool(cancelled), deps=deps).call("cancelled", {})
    assert isinstance(deps.fatal, asyncio.CancelledError)


# ---------------------------------------------------------------- 组装与命名自检


async def test_for_request_takes_tools_deps_and_status_callback():
    deps = _deps()
    statuses: list[str] = []
    request = LoopRequest(
        purpose="director_instruct",
        name="director.chn_1",
        prompt="本幕方向：守住门。",
        instructions="你是导演。",
        output_type=InstructionOut,
        tools=(define_tool(peek, status="正在看…"),),
        harness=HarnessSettings(),
        ctx=deps.ctx,
        deps=deps,
        max_tool_calls=4,
        on_tool_status=statuses.append,
    )
    host = ToolHost.for_request(request)
    assert host.deps is deps and [t.name for t in host.tools] == ["peek"]
    reply = await host.call("peek", {})
    assert reply.text == "门边。" and statuses == ["正在看…"]


def test_define_tool_rejects_non_compliant_names():
    async def BadName(deps: TurnDeps) -> str:
        """名字不合规。"""
        return "x"

    with pytest.raises(RuntimeError, match="工具名不合规"):
        define_tool(BadName)
    assert TOOL_NAME_RULE.fullmatch("recall") and TOOL_NAME_RULE.fullmatch("mcp__fireside_recall")
    assert TOOL_NAME_RULE.fullmatch("X") is None and TOOL_NAME_RULE.fullmatch("a" * 41) is None


def test_check_tool_names_rejects_bad_names_duplicates_and_role_tool_clashes():
    """别处定义的工具（如创作工具）在导入期自检：合规、彼此不重名、不与角色工具重名（AC-TOOL-11）。"""
    from fireside_agents.tools import check_tool_names

    assert check_tool_names(n for n in ("search_wiki", "read_wiki")) == ("search_wiki", "read_wiki")
    with pytest.raises(RuntimeError, match="重名"):
        check_tool_names(("search_wiki", "search_wiki"))
    with pytest.raises(RuntimeError, match="重名"):
        check_tool_names(("search_wiki", "recall"))  # recall 是角色工具
    with pytest.raises(RuntimeError, match="不合规"):
        check_tool_names(("SearchWiki",))
    with pytest.raises(RuntimeError, match="不合规"):
        check_tool_names(("a" * 41,))


def test_host_refuses_a_catalog_with_duplicate_names():
    with pytest.raises(RuntimeError, match="重名"):
        ToolHost((RECALL, RECALL), _deps())
