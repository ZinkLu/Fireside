"""工具桥：把一次 run 的中立工具（``LoopTool``）以 MCP 服务器的形式交给外部 harness（Kimi Code / OpenCode）。

外部 harness 自带运行时，只能经 MCP 调用宿主提供的工具。这里在 Fireside 进程里开一个本机回环端口
（``127.0.0.1``，随机端口 + 随机令牌，run 结束即关），harness 以 stdio 方式启动 ``_mcp_relay.py``，
中继把标准输入输出原样接到这个端口。线路上是 MCP 的 stdio 帧：一行一个 JSON-RPC 2.0 消息。

只实现工具所需的最小一组方法：``initialize``、``ping``、``tools/list``、``tools/call``，外加空的
``prompts/list``（OpenCode 在登记完工具之后才会来要提示词列表，正好用作「工具已就绪」的信号）与空的
``resources/list`` / ``resources/templates/list``（Codex 总会附带资源工具，模型问到时给空列表）。
工具全部只读，经中立工具函数执行（每回合上限、取消检查与调用记录都在那里）；工具出错以
``isError`` 结果交回模型，不让异常穿过协议边界。
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self

from fireside_kernel.errors import DomainError

from fireside_agents.loops._mcp_relay import TOKEN_ENV

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fireside_agents.loop import LoopTool
    from fireside_agents.tools import TurnDeps

logger = logging.getLogger(__name__)

SERVER_NAME = "fireside"
#: 认得的 MCP 协议版本（新的在前）；客户端要的版本在列表里就照回，否则给最新的。
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
RELAY_SCRIPT = Path(__file__).with_name("_mcp_relay.py")
_LINE_LIMIT = 4 * 1024 * 1024
_HANDSHAKE_TIMEOUT = 10.0

#: JSON-RPC 消息：MCP 协议的开放形状（逐方法的参数与结果原样透传）。
type JsonObject = dict[str, Any]


@dataclass(frozen=True)
class StdioCommand:
    """harness 用来启动中继的 stdio MCP 服务器命令（令牌只放在环境变量里）。"""

    command: str
    args: tuple[str, ...]
    env: dict[str, str]


def negotiate(requested: object) -> str:
    return requested if isinstance(requested, str) and requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]


def _tool_text(result: str | list[str]) -> str:
    return "\n".join(result) if isinstance(result, list) else result


class McpBridge:
    """一次 run 的工具桥（``async with`` 打开，退出即关端口、断开全部连接）。"""

    def __init__(self, tools: Sequence[LoopTool], deps: TurnDeps) -> None:
        self.tools = {t.name: t for t in tools}
        self.deps = deps
        self.token = secrets.token_urlsafe(32)
        self.port = 0
        self.listed = asyncio.Event()  # 有客户端要过工具列表
        self.prompts_listed = asyncio.Event()  # 有客户端要过提示词列表（OpenCode：工具已登记）
        self.calls = 0
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0, limit=_LINE_LIMIT)
        self.port = int(self._server.sockets[0].getsockname()[1])
        logger.debug("mcp bridge listening on 127.0.0.1:%d with %d tool(s)", self.port, len(self.tools))
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._server is not None:
            self._server.close()
        for task in list(self._tasks):
            task.cancel()
        for task in list(self._tasks):
            with contextlib.suppress(BaseException):
                await task
        if self._server is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 2.0)

    def stdio_command(self) -> StdioCommand:
        """harness 启动中继的命令：本进程的解释器、隔离模式、按文件路径跑标准库脚本。"""
        return StdioCommand(
            command=sys.executable,
            args=("-I", "-S", str(RELAY_SCRIPT), str(self.port)),
            env={TOKEN_ENV: self.token},
        )

    async def wait_ready(self, timeout: float, *, grace: float = 0.25) -> bool:
        """等到 harness 把工具登记好：要过提示词列表（OpenCode 在登记工具之后才要）或工具列表，再留一点余量。"""
        prompts = asyncio.ensure_future(self.prompts_listed.wait())
        listed = asyncio.ensure_future(self.listed.wait())
        try:
            done, _ = await asyncio.wait({prompts, listed}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                return False
            if not self.prompts_listed.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.prompts_listed.wait(), grace)
            await asyncio.sleep(grace)
            return True
        finally:
            prompts.cancel()
            listed.cancel()

    # ------------------------------------------------------------ 连接
    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            first = await asyncio.wait_for(reader.readline(), _HANDSHAKE_TIMEOUT)
            if not hmac.compare_digest(first.strip(), self.token.encode()):
                logger.warning("mcp bridge rejected a connection with a wrong token")
                return
            lock = asyncio.Lock()
            pending: set[asyncio.Task[None]] = set()
            while line := await reader.readline():
                if not line.strip():
                    continue
                handler = asyncio.create_task(self._handle_line(line, writer, lock))
                pending.add(handler)
                handler.add_done_callback(pending.discard)
            for handler in list(pending):
                with contextlib.suppress(BaseException):
                    await handler
        except (TimeoutError, ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            logger.debug("mcp bridge connection ended", exc_info=True)
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            if task is not None:
                self._tasks.discard(task)

    async def _handle_line(self, line: bytes, writer: asyncio.StreamWriter, lock: asyncio.Lock) -> None:
        reply = await self.handle(line)
        if reply is None:
            return
        async with lock:
            writer.write(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
            with contextlib.suppress(ConnectionError):
                await writer.drain()

    async def handle(self, line: bytes) -> JsonObject | None:
        """一行 JSON-RPC → 回复（通知没有回复）。"""
        try:
            msg = json.loads(line)
        except ValueError:
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if not isinstance(msg, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
        if "id" not in msg or "method" not in msg:
            return None  # 通知（notifications/initialized、notifications/cancelled……）或孤立的回复
        method = msg.get("method")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        try:
            result = await self._dispatch(str(method), params)
        except _RpcError as err:
            return {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": err.code, "message": err.message}}
        return {"jsonrpc": "2.0", "id": msg["id"], "result": result}

    async def _dispatch(self, method: str, params: JsonObject) -> JsonObject:
        if method == "initialize":
            return {
                "protocolVersion": negotiate(params.get("protocolVersion")),
                "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": "1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            self.listed.set()
            return {
                "tools": [
                    {"name": t.name, "description": t.description, "inputSchema": dict(t.parameters)}
                    for t in self.tools.values()
                ]
            }
        if method == "prompts/list":
            self.prompts_listed.set()
            return {"prompts": []}
        if method == "resources/list":
            return {"resources": []}
        if method == "resources/templates/list":
            return {"resourceTemplates": []}
        if method == "tools/call":
            return await self._call(params)
        raise _RpcError(-32601, f"method not found: {method}")

    async def _call(self, params: JsonObject) -> JsonObject:
        name = params.get("name")
        tool = self.tools.get(name) if isinstance(name, str) else None
        if tool is None:
            raise _RpcError(-32602, f"unknown tool: {name}")
        raw = params.get("arguments")
        if raw is not None and not isinstance(raw, dict):
            raise _RpcError(-32602, "arguments must be an object")
        args: JsonObject = raw or {}
        self.calls += 1
        try:
            text = _tool_text(await tool.func(self.deps, **args))
        except TypeError as exc:
            return _error_result(f"参数不对：{exc}")
        except DomainError as exc:
            return _error_result(exc.message or exc.code.value)
        except Exception as exc:  # noqa: BLE001 - 工具出错交回模型，不穿过协议边界
            logger.warning("bridged tool %s failed", tool.name, exc_info=True)
            return _error_result(f"{type(exc).__name__}: {exc}")
        return {"content": [{"type": "text", "text": text}], "isError": False}


def _error_result(text: str) -> JsonObject:
    return {"content": [{"type": "text", "text": text}], "isError": True}


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


__all__ = ["PROTOCOL_VERSIONS", "RELAY_SCRIPT", "SERVER_NAME", "McpBridge", "StdioCommand", "negotiate"]
