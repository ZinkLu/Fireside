"""stdio MCP ↔ 本机回环端口的中继（``_mcp_bridge`` 的另一头）。

外部 harness（Kimi Code、OpenCode）把它当作一个 stdio MCP 服务器启动：标准输入来的每一行原样转给
Fireside 进程里的工具桥，桥的回复原样写回标准输出。只用标准库，按文件路径以 ``python -I -S`` 运行
（不加载 site，也不 import fireside 的任何东西）。

用法：``python -I -S _mcp_relay.py <端口>``；令牌从环境变量 ``FIRESIDE_MCP_TOKEN`` 读（不放进命令行：
进程列表对本机其他用户可见），连上后作为第一行发给工具桥。
"""

from __future__ import annotations

import os
import socket
import sys
import threading

TOKEN_ENV = "FIRESIDE_MCP_TOKEN"  # noqa: S105 - 环境变量名，不是密钥
_CHUNK = 65536


def _pump_stdin(sock: socket.socket) -> None:
    try:
        while chunk := os.read(sys.stdin.fileno(), _CHUNK):
            sock.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def main() -> int:
    if len(sys.argv) != 2:
        sys.stderr.write("usage: _mcp_relay.py <port>\n")
        return 2
    try:
        sock = socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=10)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"fireside mcp relay: cannot reach the tool bridge: {exc}\n")
        return 1
    sock.settimeout(None)
    sock.sendall(os.environ.get(TOKEN_ENV, "").encode() + b"\n")
    threading.Thread(target=_pump_stdin, args=(sock,), daemon=True).start()
    out = sys.stdout.buffer
    try:
        while chunk := sock.recv(_CHUNK):
            out.write(chunk)
            out.flush()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
