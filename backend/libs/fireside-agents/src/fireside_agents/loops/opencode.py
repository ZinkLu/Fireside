"""OpenCode harness（``loop = "opencode"``，需要本机安装 OpenCode 2.x 的 ``opencode`` 命令行）。

经 ``opencode acp``（ACP over stdio；它在继承来的环境里起一个私有服务，不连用户的后台服务）跑回合，
骨架见 ``_acp_loop``：一次 ``run`` = 一个新会话上的初始回合与至多一次修复回合，进程随回合结束而弃（INV-2）。

- **隔离（INV-1）**：OpenCode 是编码代理，缺省给模型读写文件、shell、联网、子代理、技能、Code Mode 等内置工具，
  并把 ``AGENTS.md``、技能、插件、用户的 MCP 服务器与 ``~/.claude`` / ``~/.agents`` 下的东西带进会话。每次 run：
  - ``HOME`` 指向临时目录、去掉 ``XDG_*`` 与 ``OPENCODE_*``（用户的全局配置、插件、技能、状态都不加载）；
    ``OPENCODE_DB=:memory:``（会话不落盘，也不进用户的数据库）；``OPENCODE_DISABLE_PROJECT_CONFIG``
    （不向上找项目配置与 ``AGENTS.md``）；工作目录是回合即删的空临时目录；
  - 配置整份经 ``OPENCODE_CONFIG_CONTENT`` 给：自定义主 agent ``fireside``，``system`` = 最终系统指令，
    权限先全部拒绝、再只放行工具桥（``fireside_*``）——被拒绝的内置工具不会出现在模型的工具列表里；
    关掉生成标题的隐藏 agent（否则每个会话多一次模型调用）、自动压缩、快照与更新检查；
  - 模型目录用 OpenCode 随包的快照，并照它自己的做法在后台刷新（v2 的目录缓存在它自己的数据库里，
    这里的数据库在内存中，用户的旧版 ``models.json`` 缓存不读——v2 不认它，而且会过期）。
  实际发给模型的请求已用本地假 OpenAI 兼容服务核对：系统指令是我们的内容后接 OpenCode 自带的模型名、日期与
  工作目录说明，工具只有工具桥里的这一回合工具。
- **凭据**：用户在 OpenCode 里存的 API 密钥经 ``opencode auth export`` 读出（与在终端运行它一样，经 OpenCode
  的后台服务），只取 ``key`` 类型——OAuth 登录不带进临时实例（刷新会轮换令牌，原处的会失效）；
  Fireside 设置里的 anthropic / openai / openrouter 密钥在 OpenCode 没有同名凭据时补上。密钥只放进子进程的
  环境变量，配置里以 ``{env:…}`` 引用。OpenCode 账号登录（它自带的免费服务要用）同样不带进来，所以一把密钥都
  没有时不能跑。
- **工具**：工具桥（``_mcp_bridge``）以 stdio MCP 服务器写进配置（``codemode: false``，直接出现在模型的工具列表里，
  名字是 ``fireside_<工具>``；``timeout.execution`` 不短于宿主的单次超时）。OpenCode 在会话建好后才异步连接 MCP，
  所以发提示词前等工具桥收到列表请求，等不到就中断（不带工具照跑等于角色悄悄没有工具）。
- **模型**：``opencode:<提供方>/<模型>`` 或裸的 ``<提供方>/<模型>``；没指定就问用户环境里的 OpenCode 此刻的默认
  （``opencode api model.default``），问不出由临时实例自选。OpenCode 随包的模型目录会过期（免费模型更替很快），
  要的模型不在临时实例的目录里时先等它在后台刷新完目录（``config_option_update``）。
- **计量**：用 ACP 结束回合报的用量（``usage``）与 ``usage_update`` 里的会话累计费用（OpenCode 按模型目录计价）。
- **登录探测**（``probe_auth``）：命令行版本 ≥ 2.0；数一数能带进去的密钥。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

from fireside_kernel.errors import ErrorCode, ProviderError

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import PrefixedToolNames
from fireside_agents.loops._acp import AcpLaunch
from fireside_agents.loops._acp_loop import AcpLoop, AcpPrepared
from fireside_agents.loops._mcp_bridge import SERVER_NAME
from fireside_agents.loops._shared import (
    CliRunner,
    LoopStatus,
    client_tool_timeout_ms,
    find_cli,
    parse_version,
    run_cli,
)

if TYPE_CHECKING:
    from fireside_llm import Gateway

    from fireside_agents.loop import LoopRequest
    from fireside_agents.loops._mcp_bridge import McpBridge

logger = logging.getLogger(__name__)

MIN_VERSION = (2, 0, 0)
AGENT_ID = "fireside"
TOOL_PREFIX = f"{SERVER_NAME}_"
#: Fireside 设置里的密钥 → OpenCode 的提供方 id（OpenCode 自己没有这家凭据时补上）。
FIRESIDE_KEYS = {"anthropic": "anthropic", "openai": "openai", "openrouter": "openrouter"}
KEY_ENV_PREFIX = "FIRESIDE_OPENCODE_KEY_"
_STRIPPED_ENV = re.compile(r"^(OPENCODE_.*|XDG_(CONFIG|DATA|STATE|CACHE)_HOME|XDG_CONFIG_DIRS)$")
_DENY_ALL = {"action": "*", "resource": "*", "effect": "deny"}


def parse_credentials(out: bytes) -> dict[str, str]:
    """``opencode auth export`` 的输出 → {提供方 id: API 密钥}；只取 ``key`` 类型，同一家有多把时取在用的那把。"""
    data = json.loads(out or b"[]")
    if not isinstance(data, list):
        raise ValueError("unexpected auth export shape")
    keys: dict[str, str] = {}
    for entry in sorted((e for e in data if isinstance(e, dict)), key=lambda e: bool(e.get("active"))):
        value = entry.get("value")
        integration = entry.get("integrationID")
        if isinstance(value, dict) and value.get("type") == "key" and isinstance(integration, str):
            key = value.get("key")
            if isinstance(key, str) and key:
                keys[integration] = key
    return keys


async def user_default_model(cli: str, *, runner: CliRunner = run_cli) -> str | None:
    """用户环境里 OpenCode 此刻的默认模型（``opencode api model.default``，``<提供方>/<模型>``）；问不出 → None。"""
    out = await runner((cli, "api", "model.default"))
    if out is None or out.returncode != 0:
        return None
    try:
        data = json.loads(out.stdout).get("data")
    except (ValueError, AttributeError):
        return None
    if isinstance(data, dict) and isinstance(data.get("providerID"), str) and isinstance(data.get("id"), str):
        return f"{data['providerID']}/{data['id']}"
    return None


async def user_credentials(cli: str, *, runner: CliRunner = run_cli) -> tuple[dict[str, str], str | None]:
    """用户在 OpenCode 里存的 API 密钥；读不出来 → ({}, 原因)。"""
    out = await runner((cli, "auth", "export"))
    if out is None:
        return {}, "命令没有响应"
    if out.returncode != 0:
        return {}, out.stderr.decode("utf-8", "replace").strip()[-200:] or f"退出码 {out.returncode}"
    try:
        return parse_credentials(out.stdout), None
    except ValueError:
        return {}, "输出认不出"


def isolated_config(
    instructions: str,
    *,
    keys: dict[str, str],
    relay: tuple[str, ...] | None,
    max_steps: int,
    tool_timeout_ms: int | None = None,
) -> dict[str, Any]:
    """``OPENCODE_CONFIG_CONTENT`` 的内容（``keys``：提供方 id → 存密钥的环境变量名；``tool_timeout_ms``：
    工具桥上单次工具调用的客户端超时，None = OpenCode 的缺省）。"""
    permissions: list[dict[str, str]] = [_DENY_ALL]
    if relay is not None:
        permissions.append({"action": f"{TOOL_PREFIX}*", "resource": "*", "effect": "allow"})
    config: dict[str, Any] = {
        "default_agent": AGENT_ID,
        "agents": {
            AGENT_ID: {
                "mode": "primary",
                "description": "Fireside 角色回合",
                "system": instructions,
                "steps": max_steps,
                "permissions": permissions,
            },
            "title": {"disabled": True},
        },
        "permissions": [_DENY_ALL],
        "providers": {pid: {"settings": {"apiKey": f"{{env:{env}}}"}} for pid, env in keys.items()},
        "compaction": {"auto": False},
        "snapshots": False,
        "update": "disable",
    }
    if relay is not None:
        server: dict[str, Any] = {"type": "local", "command": list(relay), "codemode": False}
        if tool_timeout_ms is not None:
            server["timeout"] = {"execution": tool_timeout_ms}
        config["mcp"] = {"servers": {SERVER_NAME: server}}
    return config


async def probe_auth(gateway: Gateway, *, cli: CliRunner = run_cli) -> LoopStatus:
    """能不能跑（设置页）：OpenCode 2.x 在；数一数能带进临时实例的 API 密钥（一把都没有 → 不能跑：OpenCode 自带的
    免费服务要 OpenCode 账号登录，那不会带进来）；顺带说明没指定时会用哪个。"""
    from fireside_agents.loops import KNOWN_LOOPS

    info = KNOWN_LOOPS["opencode"]
    path = await asyncio.to_thread(find_cli, info.command or "opencode", info.command_paths)
    if path is None:
        return LoopStatus(installed=False, ready=False, detail="找不到本机的 opencode 命令行：先安装 OpenCode 2.x。")
    out = await cli((path, "--version"))
    version = parse_version((out.stdout + out.stderr).decode("utf-8", "replace")) if out is not None else None
    if version is None:
        return LoopStatus(installed=True, ready=None, detail="无法确认本机 OpenCode 的版本。")
    if version < MIN_VERSION:
        return LoopStatus(
            installed=True,
            ready=False,
            detail=f"需要 OpenCode 2.x（本机是 {'.'.join(map(str, version))}）：运行 opencode upgrade。",
        )
    (keys, problem), default = await asyncio.gather(
        user_credentials(path, runner=cli), user_default_model(path, runner=cli)
    )
    carried = set(keys) | {pid for name, pid in FIRESIDE_KEYS.items() if gateway.secrets.get(name)}
    if not carried:
        why = f"读不到本机 OpenCode 的 API 密钥（{problem}）" if problem else "本机 OpenCode 没有存 API 密钥"
        return LoopStatus(
            installed=True,
            ready=False,
            detail=f"{why}：在终端运行 opencode auth login 存一把（OpenCode 账号登录不会带进隔离的运行环境）。",
        )
    source = f"使用本机 OpenCode 存的 {len(keys)} 把 API 密钥" if keys else "使用已配置的 API 密钥"
    return LoopStatus(
        installed=True,
        ready=True,
        auth="login" if keys else "api_key",
        detail=f"{source}，{_default_hint(default, carried)}",
    )


def _default_hint(default: str | None, carried: set[str]) -> str:
    """没在 Agent 设置里指定时会用哪个；OpenCode 的默认用不了带进去的密钥时，提醒去指定一个。"""
    if default is None:
        return "未在 Agent 设置里指定时由 OpenCode 自选。"
    if default.partition("/")[0] in carried:
        return f"未在 Agent 设置里指定时用 OpenCode 的默认（{default}）。"
    example = sorted(carried)[0]
    return f"OpenCode 的默认（{default}）要用的登录不会带进来，请在 Agent 设置里指定，如 opencode:{example}/…。"


class OpenCodeLoop(AcpLoop):
    """``loops`` 注册表里的 ``opencode`` 实现；``command`` 供测试注入假代理，``credentials`` 替换读密钥的办法。"""

    name = "opencode"
    title = "OpenCode"
    model_provider = "opencode"
    tool_names = PrefixedToolNames(TOOL_PREFIX)

    def __init__(
        self,
        gateway: Gateway,
        *,
        config: AgentsConfig | None = None,
        command: str | None = None,
        credentials: CliRunner | None = None,
    ) -> None:
        super().__init__(gateway, config=config, command=command)
        self._runner = credentials or run_cli

    def _cli(self) -> str:
        if self.command:
            return self.command
        from fireside_agents.loops import KNOWN_LOOPS

        info = KNOWN_LOOPS[self.name]
        path = find_cli(info.command or "opencode", info.command_paths)
        if path is None:
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "找不到本机的 opencode 命令行", provider=self.name)
        return path

    @override
    async def _prepare(
        self, scratch: Path, request: LoopRequest[Any], instructions: str, bridge: McpBridge | None
    ) -> AcpPrepared:
        cli = self._cli()
        os_home = scratch / "home"
        cwd = scratch / "cwd"
        await asyncio.to_thread(_make_dirs, os_home, cwd)
        (keys, problem), default = await asyncio.gather(
            user_credentials(cli, runner=self._runner), user_default_model(cli, runner=self._runner)
        )
        if problem:
            logger.warning("opencode credentials unavailable (%s); only keyless models will work", problem)
        for name, pid in FIRESIDE_KEYS.items():
            if pid not in keys and (key := self.gateway.secrets.get(name)):
                keys[pid] = key
        key_env = {pid: f"{KEY_ENV_PREFIX}{i}" for i, pid in enumerate(sorted(keys))}
        relay: tuple[str, ...] | None = None
        env = {k: v for k, v in os.environ.items() if not _STRIPPED_ENV.match(k)}
        if bridge is not None:
            cmd = bridge.stdio_command()
            relay = (cmd.command, *cmd.args)
            env.update(cmd.env)  # 本地 MCP 服务器继承 OpenCode 的环境：令牌经它到中继
        config = isolated_config(
            instructions,
            keys=key_env,
            relay=relay,
            max_steps=request.max_tool_calls + 3,
            tool_timeout_ms=client_tool_timeout_ms(request.deps.config.tool_timeout_s),
        )
        env.update({key_env[pid]: key for pid, key in keys.items()})
        env.update(
            {
                "HOME": str(os_home),
                "OPENCODE_DB": ":memory:",
                "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
                "OPENCODE_DISABLE_AUTOUPDATE": "1",
                "OPENCODE_DISABLE_FILEWATCHER": "1",
                "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
                "OPENCODE_DISABLE_CLAUDE_CODE": "1",
                "OPENCODE_CONFIG_CONTENT": json.dumps(config, ensure_ascii=False),
            }
        )
        return AcpPrepared(
            launch=AcpLaunch(argv=(cli, "acp"), env=env, cwd=str(cwd)),
            wait_for_tools=bridge is not None,
            default_model=default,
        )


def _make_dirs(*paths: Path) -> None:
    for p in paths:
        p.mkdir(mode=0o700, parents=True, exist_ok=True)


__all__ = [
    "OpenCodeLoop",
    "isolated_config",
    "parse_credentials",
    "probe_auth",
    "user_credentials",
    "user_default_model",
]
