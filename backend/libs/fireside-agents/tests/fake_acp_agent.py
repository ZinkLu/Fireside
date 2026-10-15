"""测试用的假 ACP 代理（模拟 kimi acp / opencode acp）：按剧本回话，经工具桥的中继调用工具，并把所见记下来。

剧本是 ``FAKE_ACP_SCENARIO`` 指向的 JSON 文件：

- ``log``：记录文件（一行一条 JSON）；
- ``models``：``{"current": ..., "options": [...]}``，进 ``session/new`` 回复的 configOptions；
- ``mcp``：``"acp"``（工具桥在 session/new 的 mcpServers 里，Kimi 的做法）或 ``"config"``（在
  ``OPENCODE_CONFIG_CONTENT`` 里，OpenCode 的做法，会在回复 session/new 之后才异步连接）；``"none"``：
  不连工具桥（模拟没加载工具的代理）；
- ``refresh``：``{"after": 秒, "current": ..., "options": [...]}``，回复 session/new 之后推送新的模型选项；
- ``turns``：每次 ``session/prompt`` 依次取一组步骤：``text`` / ``thought`` / ``tool``（经工具桥调用）/
  ``foreign``（冒出一个内置工具）/ ``permission``（发权限请求）/ ``sleep`` / ``usage``（回复里的用量）/
  ``cost``（usage_update 里的会话累计费用）/ ``wire``（往 KIMI_CODE_HOME 的 wire.jsonl 写一行）/ ``stop``。
"""

import asyncio
import json
import os
import sys
from pathlib import Path

SCENARIO = json.loads(Path(os.environ["FAKE_ACP_SCENARIO"]).read_text(encoding="utf-8"))
LOG = Path(SCENARIO["log"])


def log(**entry):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def send(msg):
    sys.stdout.buffer.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
    sys.stdout.buffer.flush()


class Mcp:
    """最小的 stdio MCP 客户端（像代理那样启动中继）。"""

    def __init__(self):
        self.proc = None
        self.next_id = 0
        self.ready = asyncio.Event()

    async def connect(self, command, args, env):
        self.proc = await asyncio.create_subprocess_exec(
            command,
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            env={**os.environ, **env},
        )
        init = await self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        self.proc.stdin.write(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\n')
        tools = await self.call("tools/list", {})
        await self.call("prompts/list", {})
        log(event="mcp", init=init, tools=tools)
        self.ready.set()

    async def call(self, method, params):
        self.next_id += 1
        self.proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}).encode() + b"\n"
        )
        await self.proc.stdin.drain()
        line = await self.proc.stdout.readline()
        reply = json.loads(line)
        return reply.get("result", reply.get("error"))

    async def close(self):
        if self.proc is not None:
            self.proc.stdin.close()
            await self.proc.wait()


class Agent:
    def __init__(self):
        self.turn = 0
        self.mcp = Mcp()
        self.cancelled = asyncio.Event()
        self.pending = {}
        self.next_id = 1000

    async def request(self, method, params):
        self.next_id += 1
        fut = asyncio.get_running_loop().create_future()
        self.pending[self.next_id] = fut
        send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        return await fut

    def update(self, sid, update):
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": update}})

    async def handle(self, msg):
        method = msg.get("method")
        params = msg.get("params") or {}
        if method is None:  # 对我们发出请求的回复
            fut = self.pending.pop(msg["id"], None)
            if fut is not None:
                fut.set_result(msg.get("result"))
            return
        log(event="recv", method=method, params=params)
        if method == "session/cancel":
            self.cancelled.set()
            return
        if "id" not in msg:
            return
        rid = msg["id"]
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": 1, "agentCapabilities": {}}})
        elif method == "session/new":
            await self.new_session(rid, params)
        elif method == "session/set_config_option":
            send({"jsonrpc": "2.0", "id": rid, "result": {"configOptions": []}})
        elif method == "session/prompt":
            asyncio.ensure_future(self.prompt(rid, params))
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "nope"}})

    async def new_session(self, rid, params):
        home = os.environ.get("KIMI_CODE_HOME")
        files = {}
        if home:
            for name in ("SYSTEM.md", "config.toml"):
                p = Path(home) / name
                files[name] = p.read_text(encoding="utf-8") if p.exists() else None
            cred = Path(home) / "credentials"
            files["credentials"] = os.readlink(cred) if cred.is_symlink() else None
        env_keys = (
            "HOME",
            "KIMI_CODE_HOME",
            "KIMI_DISABLE_TELEMETRY",
            "KIMI_MCP_TOOL_TIMEOUT_MS",
            "OPENCODE_DB",
            "OPENCODE_CONFIG_CONTENT",
            "OPENCODE_DISABLE_PROJECT_CONFIG",
            "FIRESIDE_OPENCODE_KEY_0",
            "FIRESIDE_OPENCODE_KEY_1",
            "KIMI_MODEL_NAME",
            "OPENCODE_CONFIG",
            "XDG_CONFIG_HOME",
        )
        log(event="session", cwd=os.getcwd(), env={k: os.environ.get(k) for k in env_keys}, files=files)
        mode = SCENARIO.get("mcp", "acp")
        servers = params.get("mcpServers") or []
        if mode == "acp" and servers:
            s = servers[0]
            await self.mcp.connect(s["command"], s["args"], {e["name"]: e["value"] for e in s.get("env", [])})
        models = SCENARIO.get("models")
        options = []
        if models:
            options.append(
                {
                    "id": "model",
                    "type": "select",
                    "currentValue": models["current"],
                    "options": [{"value": v, "name": v} for v in models["options"]],
                }
            )
        send({"jsonrpc": "2.0", "id": rid, "result": {"sessionId": "ses_fake", "configOptions": options}})
        refresh = SCENARIO.get("refresh")
        if refresh:  # 后台刷新完模型目录后推送新的选项（OpenCode 的 config_option_update）

            async def refreshed():
                await asyncio.sleep(refresh.get("after", 0.3))
                update = {
                    "sessionUpdate": "config_option_update",
                    "configOptions": [
                        {
                            "id": "model",
                            "type": "select",
                            "currentValue": refresh["current"],
                            "options": [{"value": v, "name": v} for v in refresh["options"]],
                        }
                    ],
                }
                send(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {"sessionId": "ses_fake", "update": update},
                    }
                )

            asyncio.ensure_future(refreshed())
        if mode == "config":
            config = json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT") or "{}")
            server = (config.get("mcp") or {}).get("servers", {}).get("fireside")
            if server:

                async def later():
                    await asyncio.sleep(0.2)  # OpenCode 在会话建好后才异步连接
                    await self.mcp.connect(server["command"][0], server["command"][1:], {})

                asyncio.ensure_future(later())

    async def prompt(self, rid, params):
        steps = SCENARIO["turns"][min(self.turn, len(SCENARIO["turns"]) - 1)]
        self.turn += 1
        sid = params["sessionId"]
        result = {"stopReason": "end_turn"}
        for step in steps:
            if "text" in step:
                self.update(
                    sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": step["text"]}}
                )
            elif "thought" in step:
                self.update(
                    sid, {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": step["thought"]}}
                )
            elif "tool" in step:
                call_id = f"call_{self.turn}"
                self.update(
                    sid,
                    {
                        "sessionUpdate": "tool_call",
                        "toolCallId": call_id,
                        "title": step["tool"],
                        "status": "pending",
                        "rawInput": step.get("args", {}),
                    },
                )
                if step.get("permission"):
                    outcome = await self.request(
                        "session/request_permission",
                        {
                            "sessionId": sid,
                            "toolCall": {"toolCallId": call_id, "title": step["tool"]},
                            "options": [
                                {"optionId": "yes", "name": "Approve", "kind": "allow_once"},
                                {"optionId": "no", "name": "Reject", "kind": "reject_once"},
                            ],
                        },
                    )
                    log(event="permission", tool=step["tool"], outcome=outcome)
                if step.get("mcp"):
                    await asyncio.wait_for(self.mcp.ready.wait(), 10)
                    res = await self.mcp.call("tools/call", {"name": step["mcp"], "arguments": step.get("args", {})})
                    log(event="tool_result", result=res)
                    text = res["content"][0]["text"] if isinstance(res, dict) and "content" in res else json.dumps(res)
                    self.update(
                        sid,
                        {
                            "sessionUpdate": "tool_call_update",
                            "toolCallId": call_id,
                            "status": "completed",
                            "content": [{"type": "content", "content": {"type": "text", "text": text}}],
                        },
                    )
            elif "foreign" in step:
                self.update(
                    sid,
                    {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "call_x",
                        "title": step["foreign"],
                        "status": "pending",
                    },
                )
                try:  # 像真代理：工具还在「执行」，客户端发 session/cancel 就收手
                    await asyncio.wait_for(self.cancelled.wait(), 1.5)
                    result = {"stopReason": "cancelled"}
                    break
                except TimeoutError:
                    pass
            elif "sleep" in step:
                try:
                    await asyncio.wait_for(self.cancelled.wait(), step["sleep"])
                    result = {"stopReason": "cancelled"}
                    break
                except TimeoutError:
                    pass
            elif "usage" in step:
                result["usage"] = step["usage"]
            elif "cost" in step:
                self.update(
                    sid,
                    {
                        "sessionUpdate": "usage_update",
                        "used": 1,
                        "size": 2,
                        "cost": {"amount": step["cost"], "currency": "USD"},
                    },
                )
            elif "wire" in step:
                wire = (
                    Path(os.environ["KIMI_CODE_HOME"])
                    / "sessions"
                    / "wd_x"
                    / "session_x"
                    / "agents"
                    / "main"
                    / "wire.jsonl"
                )
                wire.parent.mkdir(parents=True, exist_ok=True)
                with wire.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(step["wire"]) + "\n")
            elif "stop" in step:
                result["stopReason"] = step["stop"]
        send({"jsonrpc": "2.0", "id": rid, "result": result})


async def main():
    agent = Agent()
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=16 * 1024 * 1024)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    log(event="start", argv=sys.argv[1:])
    while line := await reader.readline():
        await agent.handle(json.loads(line))
    await agent.mcp.close()
    log(event="exit")


asyncio.run(main())
