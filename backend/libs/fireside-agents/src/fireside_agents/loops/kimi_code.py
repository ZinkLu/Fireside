"""Kimi Code harness（``loop = "kimi_code"``，需要本机安装 Kimi Code 2.x 的 ``kimi`` 命令行）。

经 ``kimi acp``（ACP over stdio）跑回合，骨架见 ``_acp_loop``：一次 ``run`` = 一个新会话上的初始回合
与至多一次修复回合，进程与会话随回合结束而弃（INV-2）。

- **隔离（INV-1）**：Kimi Code 是编码代理，缺省给模型读写文件、shell、联网、子代理、技能等内置工具，
  并把 ``AGENTS.md``、技能、钩子、插件与用户的 MCP 服务器带进会话。每次 run 因此另起一个临时的
  ``KIMI_CODE_HOME``（``HOME`` 也指向临时目录，``~/.agents`` 下的通用技能与指令不加载）：
  - ``SYSTEM.md`` = 最终系统指令（整体替换内置主提示词，不含 ``${agents_md}`` / ``${skills}`` 等占位）；
  - ``config.toml`` 只从用户配置里带走模型相关的几段（``default_model`` / ``providers`` / ``models`` /
    ``thinking``），钩子、服务、权限、插件、技能目录一概不带；``[tools] enabled`` 只放行工具桥
    （``mcp__fireside__*``）——没有工具时等于零工具；关遥测、关文件监视、关内置的产品技能；
  - 登录：``credentials/`` 与 ``oauth/`` 以符号链接指回用户的 Kimi Code 目录（令牌刷新仍写回原处，不会因为
    临时副本轮换而失效），``region`` 与 ``device_id`` 复制过来；
  - 工作目录是回合即删的空临时目录。
  实际发给模型的请求已用本地假 OpenAI 兼容服务核对：系统指令只有我们的内容，工具只有工具桥里的这一回合工具，
  另附 Kimi 自己的一条日期提醒。
- **工具**：工具桥（``_mcp_bridge``）经 ACP ``session/new`` 的 stdio MCP 服务器交给 Kimi，模型看到的名字是
  ``mcp__fireside__<工具>``；Kimi 对 MCP 工具发权限请求，只放行这些名字。客户端的单次工具超时
  （``KIMI_MCP_TOOL_TIMEOUT_MS``）设为不短于宿主的单次超时。
- **模型**：``kimi:<别名>`` 或裸别名（Kimi 配置里 ``[models]`` 的键，如 ``kimi-code/k3``）；没指定就用用户
  Kimi Code 的 ``default_model``。
- **计量**：ACP 不报逐回合的输入 / 输出用量；进程退出后读临时目录里会话的 ``wire.jsonl``（``usage.record``
  与 ``llm.request``）。Kimi Code 订阅不报价格，费用记为未知。
- **登录探测**（``probe_auth``）：命令行版本 ≥ 2.0；用户配置有默认模型，且它的提供方已登录（OAuth 凭据文件
  存在）或配了密钥。
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import logging
import os
import re
import shutil
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llm import Usage

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import PrefixedToolNames
from fireside_agents.loops._acp import AcpLaunch
from fireside_agents.loops._acp_loop import AcpLoop, AcpObservation, AcpPrepared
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
TOOL_PREFIX = f"mcp__{SERVER_NAME}__"
#: 从用户配置里带进临时家目录的段（只与「用哪个模型、怎么连」有关）。
KEPT_SECTIONS = ("default_model", "providers", "models", "thinking")
#: 每次 run 都写死的隔离项。
ISOLATION_CONFIG: dict[str, object] = {  # 值写成 TOML：标量与表
    "telemetry": False,
    "merge_all_available_skills": False,
    "builtin_product_skills": False,
    "auto_session_title": False,
    "watch": {"enabled": False},
    "tools": {"enabled": [f"{TOOL_PREFIX}*"]},
}
#: 会改变隔离结果的环境变量（模型、实验开关、信任与工作目录覆盖……），子进程里一律去掉。
_STRIPPED_ENV = re.compile(
    r"^(KIMI_MODEL_.*|KIMI_LOOP_.*|KIMI_CODE_EXPERIMENTAL.*|KIMI_CODE_(HOME|TRUST_WORKSPACE|WATCH|"
    r"BUILTIN_PRODUCT_SKILLS|IDENTITY_NAME|IDENTITY_SLUG|DANGEROUS_COMMAND_GUARD))$"
)


def user_home() -> Path:
    """用户的 Kimi Code 数据目录（``KIMI_CODE_HOME`` 或 ``~/.kimi-code``）。"""
    return Path(os.environ.get("KIMI_CODE_HOME") or "~/.kimi-code").expanduser()


def read_user_config(home: Path) -> dict[str, Any]:  # TOML 文档：开放形状，按段取用
    path = home / "config.toml"
    if not path.is_file():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


def isolated_config(user: dict[str, Any], *, max_steps: int) -> dict[str, Any]:
    """临时家目录的 ``config.toml``：用户的模型相关段 + 写死的隔离项。"""
    out: dict[str, Any] = {k: user[k] for k in KEPT_SECTIONS if k in user}
    out.update(ISOLATION_CONFIG)
    out["loop_control"] = {"max_steps_per_turn": max_steps}
    out["permission"] = {"rules": [{"decision": "allow", "pattern": f"{TOOL_PREFIX}*"}]}
    return out


# ------------------------------------------------------------ TOML（只写，覆盖 Kimi 配置用到的形状）
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def _toml_key(key: str) -> str:
    return key if _BARE_KEY.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_toml_key(str(k))} = {_toml_value(v)}" for k, v in value.items()) + " }"
    raise TypeError(f"cannot write {type(value).__name__} as TOML")


def _is_table_array(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def dump_toml(data: dict[str, Any]) -> str:
    """dict → TOML 文本（表、表数组、标量与行内数组；表数组里的子表写成行内表）。"""
    lines: list[str] = []

    def emit(table: dict[str, Any], path: tuple[str, ...]) -> None:
        scalars = [(k, v) for k, v in table.items() if not isinstance(v, dict) and not _is_table_array(v)]
        tables = [(k, v) for k, v in table.items() if isinstance(v, dict)]
        arrays = [(k, v) for k, v in table.items() if _is_table_array(v)]
        if path and (scalars or not (tables or arrays)):
            lines.append(f"\n[{'.'.join(_toml_key(p) for p in path)}]")
        lines.extend(f"{_toml_key(k)} = {_toml_value(v)}" for k, v in scalars)
        for k, v in tables:
            emit(v, (*path, k))
        for k, items in arrays:
            for item in items:
                lines.append(f"\n[[{'.'.join(_toml_key(p) for p in (*path, k))}]]")
                lines.extend(f"{_toml_key(ik)} = {_toml_value(iv)}" for ik, iv in item.items())

    emit(data, ())
    return "\n".join(lines).lstrip("\n") + "\n"


# ------------------------------------------------------------ 用量
def wire_usage(home: Path) -> tuple[Usage | None, int]:
    """临时家目录里本次会话的 ``wire.jsonl`` → (用量合计, 模型请求数)。"""
    tokens_in = tokens_out = requests = 0
    seen = False
    for wire in sorted(home.glob("sessions/*/*/agents/*/wire.jsonl")):
        with wire.open(encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                kind = rec.get("type")
                if kind == "llm.request":
                    requests += 1
                elif kind == "usage.record" and isinstance(rec.get("usage"), dict):
                    u = rec["usage"]
                    seen = True
                    tokens_in += sum(int(u.get(k) or 0) for k in ("inputOther", "inputCacheRead", "inputCacheCreation"))
                    tokens_out += int(u.get("output") or 0)
    usage = Usage(tokens_in=tokens_in, tokens_out=tokens_out, cost_unknown=True) if seen else None
    return usage, requests


# ------------------------------------------------------------ 探测
def _provider_ready(home: Path, config: dict[str, Any]) -> bool:
    """默认模型的提供方能不能用：OAuth 凭据文件在，或配了密钥 / 密钥环境变量。"""
    model = config.get("models", {}).get(config.get("default_model"), {})
    provider = config.get("providers", {}).get(model.get("provider")) if isinstance(model, dict) else None
    if not isinstance(provider, dict):
        return False
    oauth = provider.get("oauth")
    if isinstance(oauth, dict):
        name = str(oauth.get("key") or "").rsplit("/", 1)[-1]
        return bool(name) and (home / "credentials" / f"{name}.json").is_file()
    return bool(provider.get("api_key") or provider.get("api_key_env") or provider.get("env"))


async def probe_auth(gateway: Gateway, *, cli: CliRunner = run_cli) -> LoopStatus:
    """能不能跑（设置页）：Kimi Code 2.x 在、用户配置有默认模型且已登录。只读文件与 ``kimi --version``。"""
    from fireside_agents.loops import KNOWN_LOOPS

    info = KNOWN_LOOPS["kimi_code"]
    path = await asyncio.to_thread(find_cli, info.command or "kimi", info.command_paths)
    if path is None:
        return LoopStatus(installed=False, ready=False, detail="找不到本机的 kimi 命令行：先安装 Kimi Code。")
    out = await cli((path, "--version"))
    version = parse_version((out.stdout + out.stderr).decode("utf-8", "replace")) if out is not None else None
    if version is None:
        return LoopStatus(installed=True, ready=None, detail="无法确认本机 Kimi Code 的版本。")
    if version < MIN_VERSION:
        return LoopStatus(
            installed=True,
            ready=False,
            detail=f"需要 Kimi Code 2.x（本机是 {'.'.join(map(str, version))}）：运行 kimi upgrade。",
        )
    home = user_home()
    try:
        config = await asyncio.to_thread(read_user_config, home)
    except (OSError, tomllib.TOMLDecodeError):
        logger.debug("could not read the kimi config", exc_info=True)
        return LoopStatus(installed=True, ready=None, detail="读不了本机 Kimi Code 的配置文件。")
    default = config.get("default_model")
    if not default or not await asyncio.to_thread(_provider_ready, home, config):
        return LoopStatus(
            installed=True,
            ready=False,
            detail="本机 Kimi Code 尚未登录：在终端运行 kimi login。",
        )
    model = config.get("models", {}).get(default, {})
    label = model.get("display_name") if isinstance(model, dict) else None
    return LoopStatus(
        installed=True,
        ready=True,
        auth="login",
        detail=f"使用本机 Kimi Code 的登录，未在 Agent 设置里指定时用 {label or default}。",
    )


# ------------------------------------------------------------ harness
class KimiCodeLoop(AcpLoop):
    """``loops`` 注册表里的 ``kimi_code`` 实现；``command`` 供测试注入假代理。"""

    name = "kimi_code"
    title = "Kimi Code"
    model_provider = "kimi"
    tool_names = PrefixedToolNames(TOOL_PREFIX)

    def __init__(
        self,
        gateway: Gateway,
        *,
        config: AgentsConfig | None = None,
        command: str | None = None,
        home: Path | None = None,
    ) -> None:
        super().__init__(gateway, config=config, command=command)
        self.home = home  # 用户的 Kimi Code 目录（测试注入；缺省 KIMI_CODE_HOME / ~/.kimi-code）

    def _cli(self) -> str:
        if self.command:
            return self.command
        from fireside_agents.loops import KNOWN_LOOPS

        info = KNOWN_LOOPS[self.name]
        path = find_cli(info.command or "kimi", info.command_paths)
        if path is None:
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "找不到本机的 kimi 命令行", provider=self.name)
        return path

    @override
    async def _prepare(
        self, scratch: Path, request: LoopRequest[Any], instructions: str, bridge: McpBridge | None
    ) -> AcpPrepared:
        source = self.home or user_home()
        home = scratch / "kimi"
        os_home = scratch / "home"
        cwd = scratch / "cwd"
        user_config = await asyncio.to_thread(read_user_config, source)
        config = isolated_config(user_config, max_steps=request.max_tool_calls + 3)
        await asyncio.to_thread(_lay_out, source, home, os_home, cwd, dump_toml(config), instructions)
        env = {k: v for k, v in os.environ.items() if not _STRIPPED_ENV.match(k)}
        env.update(
            {
                "HOME": str(os_home),
                "KIMI_CODE_HOME": str(home),
                "KIMI_DISABLE_TELEMETRY": "1",
                "KIMI_CODE_WATCH": "0",
                # 客户端的单次 MCP 工具超时（毫秒）：不短于宿主的单次超时（22 §3.4 第 5 条）。
                "KIMI_MCP_TOOL_TIMEOUT_MS": str(client_tool_timeout_ms(request.deps.config.tool_timeout_s)),
            }
        )
        servers: list[dict[str, Any]] = []
        if bridge is not None:
            cmd = bridge.stdio_command()
            servers.append(
                {
                    "name": SERVER_NAME,
                    "command": cmd.command,
                    "args": list(cmd.args),
                    "env": [{"name": k, "value": v} for k, v in cmd.env.items()],
                }
            )
        return AcpPrepared(
            launch=AcpLaunch(argv=(self._cli(), "acp"), env=env, cwd=str(cwd)), mcp_servers=servers, home=home
        )

    @override
    async def _collect(self, prepared: AcpPrepared, observation: AcpObservation) -> None:
        if prepared.home is None:
            return
        usage, requests = await asyncio.to_thread(wire_usage, prepared.home)
        if usage is not None:
            observation.usage = usage
        if requests:
            observation.requests = requests


def _lay_out(source: Path, home: Path, os_home: Path, cwd: Path, config: str, instructions: str) -> None:
    """临时家目录：配置、系统指令、指回用户目录的登录凭据。"""
    for d in (home, os_home, cwd):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / "config.toml").write_text(config, encoding="utf-8")
    (home / "SYSTEM.md").write_text(instructions, encoding="utf-8")
    for name in ("credentials", "oauth"):
        target = source / name
        if target.is_dir():
            try:
                (home / name).symlink_to(target.resolve(), target_is_directory=True)
            except OSError:  # 不复制：令牌刷新会轮换，副本里的刷新令牌一旦用掉，原处的就失效了
                logger.warning("could not link the kimi %s directory; the run will not be logged in", name)
    for name in ("region", "device_id"):
        target = source / name
        if target.is_file():
            with contextlib.suppress(OSError):
                shutil.copyfile(target, home / name)


__all__ = ["KimiCodeLoop", "dump_toml", "isolated_config", "probe_auth", "wire_usage"]
