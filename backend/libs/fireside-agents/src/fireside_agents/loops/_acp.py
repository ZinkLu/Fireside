"""ACP（Agent Client Protocol）的客户端一侧：经子进程 stdin/stdout 的 JSON-RPC 2.0，一行一条消息。

只覆盖跑一次角色回合用得到的部分：``initialize`` / ``session/new`` / ``session/set_config_option`` /
``session/prompt`` / ``session/cancel``；代理发来的 ``session/update`` 交给回调，
``session/request_permission`` 交给权限回调裁决。客户端不声明文件系统、终端与表单能力，
代理发来的其余请求一律 ``-32601``。

子进程在自己的进程组里启动（POSIX），关闭时先关 stdin 让它自行退出，超时再整组结束——外部代理
还会起自己的子进程（OpenCode 的私有服务、MCP 中继），不能留下孤儿。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

from fireside_kernel.errors import ErrorCode, ProviderError

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = 1
_LINE_LIMIT = 16 * 1024 * 1024
_STDERR_TAIL = 8192

#: ACP 的 JSON-RPC 载荷：协议的开放形状（各方法的参数与结果原样透传，用到的字段在调用处取）。
type JsonObject = dict[str, Any]
type UpdateHandler = Callable[[JsonObject], None]
type PermissionHandler = Callable[[JsonObject], JsonObject]


@dataclass(frozen=True)
class AcpLaunch:
    """ACP 子进程的启动参数（``env`` 是完整环境，不再与本进程合并）。"""

    argv: tuple[str, ...]
    env: dict[str, str]
    cwd: str


class AcpRpcError(Exception):
    """代理对某个请求回了 JSON-RPC 错误。"""

    def __init__(self, code: int, message: str, data: object = None) -> None:
        super().__init__(f"{message} ({code})")
        self.code = code
        self.message = message
        self.data = data


class AcpConnection:
    """一个 ACP 代理子进程及其上的 JSON-RPC 会话（``async with`` 打开，退出时关进程）。"""

    def __init__(
        self,
        proc: asyncio.subprocess.Process,
        *,
        provider: str,
        title: str,
        on_update: UpdateHandler,
        on_permission: PermissionHandler,
    ) -> None:
        self.proc = proc
        self.provider = provider
        self.title = title
        self.on_update = on_update
        self.on_permission = on_permission
        self._pending: dict[int, asyncio.Future[JsonObject]] = {}
        self._next_id = 0
        self._stderr = bytearray()
        self._write_lock = asyncio.Lock()
        self._reader = asyncio.create_task(self._read())
        self._stderr_reader = asyncio.create_task(self._drain_stderr())

    @classmethod
    async def open(
        cls,
        launch: AcpLaunch,
        *,
        provider: str,
        title: str,
        on_update: UpdateHandler,
        on_permission: PermissionHandler,
    ) -> AcpConnection:
        try:
            proc = await asyncio.create_subprocess_exec(
                *launch.argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=launch.cwd,
                env=launch.env,
                limit=_LINE_LIMIT,
                start_new_session=os.name == "posix",
            )
        except OSError as exc:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"无法启动本机的 {title} 命令行",
                provider=provider,
                command=launch.argv[0],
                error=str(exc),
            ) from exc
        return cls(proc, provider=provider, title=title, on_update=on_update, on_permission=on_permission)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self.aclose()

    # ------------------------------------------------------------ 收发
    async def request(self, method: str, params: JsonObject, *, timeout: float | None = None) -> JsonObject:
        if self._reader.done():
            raise self._exit_error()
        self._next_id += 1
        rid = self._next_id
        fut: asyncio.Future[JsonObject] = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            return await (asyncio.wait_for(fut, timeout) if timeout is not None else fut)
        except AcpRpcError as exc:  # 代理回了错误（比如所选的服务已下线）：原话带上，交给上层按提供方错误处理
            raise ProviderError(
                ErrorCode.E_PROVIDER_REJECTED,
                f"{self.title} 没能完成这次请求：{exc.message}",
                provider=self.provider,
                method=method,
                rpc_code=exc.code,
            ) from exc
        except TimeoutError as exc:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"{self.title} 没有及时响应",
                provider=self.provider,
                method=method,
                stderr=self.stderr_tail(),
            ) from exc
        finally:
            self._pending.pop(rid, None)

    async def notify(self, method: str, params: JsonObject) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _send(self, msg: JsonObject) -> None:
        stdin = self.proc.stdin
        if stdin is None or stdin.is_closing():
            raise self._exit_error()
        async with self._write_lock:
            try:
                stdin.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
                await stdin.drain()
            except (ConnectionError, RuntimeError) as exc:
                raise self._exit_error() from exc

    async def _read(self) -> None:
        stdout = self.proc.stdout
        try:
            while stdout is not None and (line := await stdout.readline()):
                try:
                    msg = json.loads(line)
                except ValueError:
                    logger.debug("%s: non-JSON line on the ACP channel", self.provider)
                    continue
                if isinstance(msg, dict):
                    await self._dispatch(msg)
        except (ValueError, asyncio.LimitOverrunError, ConnectionError):
            logger.warning("%s: ACP channel broke", self.provider, exc_info=True)
        finally:
            error = self._exit_error()
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(error)

    async def _dispatch(self, msg: JsonObject) -> None:
        method = msg.get("method")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if method is None:
            fut = self._pending.get(msg.get("id")) if isinstance(msg.get("id"), int) else None
            if fut is None or fut.done():
                return
            error = msg.get("error")
            if isinstance(error, dict):
                fut.set_exception(
                    AcpRpcError(int(error.get("code") or 0), str(error.get("message") or ""), error.get("data"))
                )
            else:
                result = msg.get("result")
                fut.set_result(result if isinstance(result, dict) else {})
            return
        if "id" not in msg:
            if method == "session/update":
                try:
                    self.on_update(params)
                except Exception:  # noqa: BLE001 - 观察出错不能拖垮整条通道
                    logger.warning("%s: session/update handler failed", self.provider, exc_info=True)
            return
        if method == "session/request_permission":
            try:
                reply: JsonObject = {"jsonrpc": "2.0", "id": msg["id"], "result": self.on_permission(params)}
            except Exception:  # noqa: BLE001 - 裁决出错按拒绝处理
                logger.warning("%s: permission handler failed", self.provider, exc_info=True)
                reply = {"jsonrpc": "2.0", "id": msg["id"], "result": {"outcome": {"outcome": "cancelled"}}}
        else:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "not supported"}}
        with contextlib.suppress(ProviderError):
            await self._send(reply)

    async def _drain_stderr(self) -> None:
        stderr = self.proc.stderr
        while stderr is not None and (chunk := await stderr.read(4096)):
            self._stderr.extend(chunk)
            del self._stderr[:-_STDERR_TAIL]

    def stderr_tail(self, n: int = 500) -> str:
        return bytes(self._stderr[-n:]).decode("utf-8", "replace")

    def _exit_error(self) -> ProviderError:
        return ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE,
            f"{self.title} 意外退出",
            provider=self.provider,
            returncode=self.proc.returncode,
            stderr=self.stderr_tail(),
        )

    # ------------------------------------------------------------ 关闭
    async def aclose(self, grace: float = 5.0) -> None:
        """关 stdin 让代理自行退出；超时整组结束。退出后再清一次进程组里的残留。"""
        stdin = self.proc.stdin
        if stdin is not None and not stdin.is_closing():
            stdin.close()
        try:
            await asyncio.wait_for(self.proc.wait(), grace)
        except TimeoutError:
            self._signal_group(signal.SIGTERM)
            try:
                await asyncio.wait_for(self.proc.wait(), 2.0)
            except TimeoutError:
                self._signal_group(signal.SIGKILL if os.name == "posix" else signal.SIGTERM)
                await self.proc.wait()
        self._signal_group(signal.SIGTERM)  # 代理自己起的子进程（私有服务、中继）
        for task in (self._reader, self._stderr_reader):
            if not task.done():
                task.cancel()
            with contextlib.suppress(BaseException):
                await task

    def _signal_group(self, sig: signal.Signals) -> None:
        if os.name == "posix":
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.proc.pid, sig)
        elif self.proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self.proc.kill()


__all__ = ["PROTOCOL_VERSION", "AcpConnection", "AcpLaunch", "AcpRpcError", "JsonObject"]
