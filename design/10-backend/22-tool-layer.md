# 22 · 统一工具层：工具只定义一次，所有运行引擎同一机制接入（D-069）

| | |
|---|---|
| **状态** | 已实现（2026-10-15，P0–P5）；§7 保留为回归验收。P5 真实冒烟（AC-TOOL-13）经作者同意于同日完成，结果见实施记录与 [40/06](../40-delivery/06-implementation-audit.md) |
| **决策** | [D-069](../40-delivery/04-decisions.md)：Fireside 的工具只定义一次、只经一个工具宿主执行，所有运行引擎以同一机制接入；本版本移除 Antigravity 引擎 |
| **取代** | 20-agents §3.2 中各引擎的工具绑定方式（pydantic-ai `bind_tool`、Claude 进程内 `SdkMcpTool`、Antigravity `ToolWithSchema`）、Antigravity 条目与 AC-AGT-21；21-authoring「引擎与工具」中的绑定说明；[D-066](../40-delivery/04-decisions.md) |
| **不改** | 工具清单与各工具的业务行为（`inner_monologue` 另起一次模型调用；角色视角工具只经 `SeatLens`，INV-1）；实例层面对的 `AgentLoop.run(request, capture)`；结构化输出与一次修复；计量与账本（INV-9）；各引擎的隔离做法；D-065（Claude Code 与 Codex 经各自 SDK 直连）；创作助手修改世界仍走提案（不加写工具）；REST 与实时契约除 `LoopName` 去掉 `antigravity` 外不变 |
| **更新日期** | 2026-10-15（§0 的行号以 2026-10-14 重构前的代码为准） |

## 实施记录

文中路径：`fireside_xxx/…` 指 `backend/libs/fireside-xxx/src/fireside_xxx/…`；`fireside-xxx/tests/…` 指 `backend/libs/fireside-xxx/tests/…`；`backend/…`、`frontend/…` 从仓库根写起。

| 落点 | 内容 |
|---|---|
| `fireside_agents/tool_host.py` | `ToolHost` / `ToolReply` / `ABORTED`：§3.2 的八步与 §3.5 的失败语义；目录里重名即拒绝 |
| `fireside_agents/tools.py` | 工具函数只做业务；`define_tool(fn, status=…)` 查命名规则；`check_tool_names` 供在实例上现场生成目录的一方（创作工具）做导入期自检；`TurnDeps.fatal` 与 `check_cancel` |
| `fireside_agents/loop.py` | `LoopTool.status`、`LoopRequest.on_tool_status`、`ToolNames` / `PrefixedToolNames`、`AgentLoop.tool_names`（只读属性，实现可以是类属性） |
| `fireside_agents/loops/_mcp_bridge.py` | MCP 传输：只做协议，执行全部转给宿主；宿主判定中止时回 `ABORTED` |
| `fireside_agents/loops/pydantic_ai.py` | 直连传输 `bind_tools(host)`：`Tool.from_schema`，函数体只调 `host.call`，错误以普通结果文本交回 |
| `fireside_agents/loops/_shared.py` | `ToolGuard`（越界、就绪、步数三道兜底）、`tools_not_loaded`、`steps_exceeded`、客户端工具超时（宿主超时 + 30 秒） |
| 四个外部引擎 | Claude 改 stdio 中继；Codex、Kimi Code、OpenCode 换用宿主；全部接 `ToolGuard`；各自的客户端工具超时见 §3.4 |
| `fireside_agents/roles.py`、`fireside_authoring/application/prompts.py` | 提示词里的工具名经 `tool_names.visible()` 渲染；演员提示词只提本回合目录里有的工具 |
| `fireside_authoring/application/service.py` | 存量创作会话的引擎已移除时，列表、详情与续聊改用默认引擎（§4.2） |
| `fireside_authoring/application/tools.py` | 删掉自带的计数、取消与状态；状态文字声明在 `define_tool(..., status=…)` 上；`TOOL_NAMES` 导入期自检 |
| 测试 | `fireside-agents/tests/test_tool_host.py`（宿主契约）、`fireside-agents/tests/test_tool_conformance.py`（五个引擎 × §7）；逐引擎测试只留登记写法与各协议特有的行为 |

**P5 结果**：在隔离的数据目录里，四个已登录的外部引擎各跑一回合角色调用（档案要求先调用 `inner_monologue`，只有演员用该引擎，其余角色用离线模型）和一次创作助手提问。独白内容由文本服务生成，本机没有文本服务密钥，所以独白文字来自离线 `test` 模型；工具调用本身全部来自真实引擎。结果：Claude Code（10.5 秒）、Codex（45.1 秒）、Kimi Code（28.6 秒）的演员回合都经宿主调用 `inner_monologue`（宿主日志可见），调用记录与独白事件齐全；四个引擎的创作助手都经宿主执行 `search_wiki` 后作答。OpenCode（MiniMax-M2.5）第一次演员回合在三次正常的工具调用之后报出不存在的工具 `action`（模型把输出字段当成工具调用），被越界兜底按 AC-TOOL-08 中断（`E_PROVIDER_REJECTED`）；随后两次重跑都成功，其中一次模型连调 6 次独白，宿主在每回合上限 4 次处返回 `ENOUGH`。

与原规格的出入：

- **不存在的工具**（AC-TOOL-03 的后半）：pydantic-ai 在引擎内先行拒绝不认识的工具名，调用到不了宿主；外部引擎在流上报出这次调用时，越界兜底已经中断。宿主的「没有这个工具」是 MCP 传输上的最后一道，单独在传输层验收。
- **Codex 的步数兜底**按一个 turn 里的模型响应数计（用量累计每涨一次算一次），越线即中断，错误码与说法沿用内置引擎超出 `request_limit` 时的 `E_MODEL_OUTPUT_INVALID`「没有在限定的步数内得到结果」。
- **Codex 模型看到的工具名**写作 `mcp__fireside.<工具>`（命名空间加函数名）；条目里的 `server` / `tool` 两个字段拼成同样的形状后过守卫。

## 0. 为什么改

本节记录 2026-10-14 重构前的情况，留作背景；「现在」「现状」都指那时的代码。

工具本身已经中立：`LoopTool`（名字、描述、参数 JSON Schema、`async (deps, 参数…)` 函数）由 `define_tool` 从函数签名与 docstring 生成，角色工具与创作工具共用。问题在接入层：同一个工具有四种接法，行为各不相同。

### 0.1 四种接法

| 引擎 | 现在的接法 | 模型看到的名字 | 位置 |
|---|---|---|---|
| pydantic-ai | 重建 `RunContext` 签名后绑成原生 `Tool` | `inner_monologue` | `fireside_agents/loops/pydantic_ai.py:161` |
| Claude Code | SDK 进程内 MCP 服务器（`SdkMcpTool`） | `mcp__fireside__inner_monologue` | `fireside_agents/loops/claude_sdk.py:76`、`:181` |
| Antigravity | SDK `ToolWithSchema`，本进程执行 | `inner_monologue` | `fireside_agents/loops/antigravity.py:97` |
| Codex | 工具桥：thread 级 stdio MCP | 命名空间 `mcp__fireside` 下的 `inner_monologue` | `fireside_agents/loops/codex.py:422` |
| Kimi Code | 工具桥：ACP `session/new` 的 `mcpServers` | `mcp__fireside__inner_monologue` | `fireside_agents/loops/kimi_code.py:283` |
| OpenCode | 工具桥：写进本回合配置 | `fireside_inner_monologue` | `fireside_agents/loops/opencode.py:238` |

### 0.2 同一次调用，不同结果

| 方面 | 现状 | 后果 |
|---|---|---|
| 工具抛错 | pydantic-ai：异常穿出，整个回合失败。工具桥（`fireside_agents/loops/_mcp_bridge.py:212`）与 Claude SDK：一律变成 `isError` 交回模型，回合照常完成 | 文本服务不可用时，外部引擎上的角色**悄悄没有独白**，只在调用记录里留一条失败的工具调用；20-agents §4.2 要求的是本 run 失败回滚 |
| 多行结果 | pydantic-ai 把 `list[str]` 原样交给模型；工具桥与 Claude 按换行拼成文本（`fireside_agents/loops/_mcp_bridge.py:64`） | 同一工具在不同引擎上的结果格式不同 |
| 参数校验 | pydantic-ai 按签名校验；Claude SDK 用 jsonschema；工具桥只捕获 `TypeError` | 错参时的提示文字、以及工具是否执行，因引擎而异 |
| 越界兜底 | Codex（`fireside_agents/loops/codex.py:269`）与 ACP（`fireside_agents/loops/_acp_loop.py:240`）在流里发现非本回合工具即中断；Claude 只靠启动配置，流上没有兜底 | 隔离保证不一致 |
| 工具就绪 | Codex 回合结束后才告警「没拉过工具」（`fireside_agents/loops/codex.py:552`）；OpenCode 等「提示词列表 + 0.25 秒」，超时就不带工具照跑（`fireside_agents/loops/_acp_loop.py:339`）；Claude 与 Kimi 不检查 | 角色可能悄悄没有工具 |
| 上限与记录 | 角色工具经 `_traced` 计数、查取消、写 `ToolCallRecord`（`fireside_agents/tools.py:57`）；创作工具自己计数（`fireside_authoring/application/tools.py:30`），不写调用记录，状态文字由各函数自己发 | 两套上限实现；创作工具的调用没有记录 |
| 步数兜底 | pydantic-ai、Claude、Kimi、OpenCode 各设 `max_tool_calls + 3`；Codex 没有 | — |
| 测试 | 跨引擎的测试只有一条（`fireside-agents/tests/test_loops_sdk.py:1090`：取消，仅 Codex 与 Claude）；绑定行为由各引擎各自的测试覆盖 | 新增工具时，没有测试保证它在所有引擎上都能用 |

### 0.3 实测：工具接得上，但「按需」独白不会出现

2026-10-14 用本地演示剧本的真实角色提示词跑当前代码，独白生成换成桩，只看引擎是否调用工具：

| 引擎 | 默认「按需」模式调用 `inner_monologue` | 档案额外要求写明「先调用 inner_monologue」 |
|---|---|---|
| Codex | 0 / 3 回合 | 1 / 1，独白已收集 |
| Claude Code | 0 / 3 | 1 / 1，独白已收集 |
| 对照：pydantic-ai + DeepSeek（演示数据） | 420 / 440 | — |

工具接入本身可用；外部引擎遇到可选工具时倾向于直接作答。**本重构统一接入机制，不改变模型是否主动调用可选工具**（§1.2）。离线 `test` 模型被写死为必调 `inner_monologue`（`fireside_llm/_pai.py:91`），所以现有测试发现不了这一点。

## 1. 目标、非目标与关键决策

### 1.1 目标

1. **一份定义**：每个工具只用 `define_tool` 定义一次，函数签名与 docstring 是唯一来源。
2. **一个执行点**：所有工具调用都经本次调用的工具宿主 `ToolHost.call` 执行。参数校验、每回合上限、取消、调用记录、结果文本、失败分类只在这里实现一次。
3. **一种接入机制**：外部引擎（Claude Code、Codex、Kimi Code、OpenCode）一律以 MCP 连到宿主；内置 pydantic-ai 在同一进程里直接调用同一个宿主（D1）。引擎之间的差异只剩「怎么登记」和「怎么解析它报上来的工具调用」，集中在各引擎的适配器里。
4. **一套测试**：跨引擎一致性测试覆盖全部引擎和两种传输。以后新增工具，不改引擎代码就能在所有引擎上使用。
5. **移除 Antigravity**。

### 1.2 非目标

- 不改变模型是否主动调用可选工具。外部引擎在「按需」模式下基本不调 `inner_monologue`（§0.3）；是否把外部引擎的默认独白模式改为「每回合」或加强提示，另行决定。
- 不把 pydantic-ai-harness 的能力（技能、工具结果另存、自动压缩）搬到其他引擎。它们带来的 `load_capability`、`read_tool_result` 是 harness 能力，不属于 Fireside 工具。
- 不加写工具。创作助手修改世界仍走「结构化输出 → 提案 → 作者采纳」（21-authoring）。
- 不给创作助手补 `AgentTrace`。宿主的调用记录进现有的角色 trace，创作侧先只进日志。
- 不改 D-065；不处理 40/06 已列出的其他差距（外部引擎的并发与超时限制、`FIRESIDE_MODEL=test` 不拦截外部引擎等）。

### 1.3 关键决策（按推荐一栏实施）

| # | 问题 | 推荐（已实施） | 备选与代价 |
|---|---|---|---|
| D1 | 内置 pydantic-ai 怎么接入宿主 | 同进程直连：按宿主的工具目录用 `Tool.from_schema` 生成工具，函数体只转给 `ToolHost.call` | 也走 MCP：需装 `pydantic-ai-slim[mcp]`（引入 fastmcp 客户端），离线测试每个回合多一个中继子进程；或自写进程内 JSON-RPC 工具集，多一层编解码。三种做法的宿主语义相同 |
| D2 | 工具失败怎么处理 | 模型能改正的错交回模型、回合继续；取消与基础设施失败中止本次 run，原样上抛（§3.5，与 20-agents §4.2 一致） | 一律交回模型继续（外部引擎现状）：独白等结果可能悄悄丢失 |
| D3 | Claude Code 怎么接入 | 改用工具桥的 stdio 中继（SDK 的 `McpStdioServerConfig`），去掉 `SdkMcpTool` 与 `create_sdk_mcp_server` | 保留进程内 SDK 服务器，handler 转给 `ToolHost.call`：省一个中继进程，但 SDK 会再做一遍参数校验与错误编码 |
| D4 | 引擎没加载工具 | 第一次模型响应到达时，本回合有工具而宿主没被拉过工具列表 → 中止（`E_PROVIDER_UNAVAILABLE`） | 告警后继续（现状）：角色悄悄没有工具 |
| D5 | Antigravity | 代码、可选依赖、界面、文档全部移除；存量设置宽容读取（§4.2）；models.dev 快照里的 `google` 保留 | — |

## 2. 分层

```mermaid
flowchart LR
  RT["角色工具<br/>fireside_agents/tools.py"] --> CAT
  AT["创作工具<br/>fireside_authoring/application/tools.py"] --> CAT
  CAT["本次调用的工具目录<br/>define_tool → LoopTool"] --> HOST["ToolHost<br/>校验 · 上限 · 取消 · 记录 · 结果文本 · 失败分类"]
  HOST --> MCP["MCP 传输<br/>回环端口 + stdio 中继"]
  HOST --> DIRECT["直连传输<br/>同进程"]
  MCP --> CC[Claude Code]
  MCP --> CX[Codex]
  MCP --> KM[Kimi Code]
  MCP --> OC[OpenCode]
  DIRECT --> PAI[pydantic-ai]
```

- 工具函数只做业务：不数上限、不查取消、不写记录、不发状态。
- 宿主不认识任何引擎；传输不含业务逻辑；引擎适配器不执行工具。
- 宿主由 loop 在 `run` 内经共用入口打开（MCP 传输按需开端口），生命周期等于这次调用（INV-2）。`LoopRequest` 只新增 `on_tool_status: Callable[[str], None] | None`，供创作助手接收状态文字。

## 3. 设计

### 3.1 工具定义

- 继续用 `define_tool(fn)` 生成 `LoopTool`（可改名 `ToolSpec`，二选一，全仓统一）。参数 schema 仍由签名推出（`fireside_agents/tools.py:167`），只支持简单标量；更复杂的形状须显式构造。
- 新增可选字段 `status: str | None`：调用开始时给界面的状态文字。创作工具现在在各函数里调用 `on_status`（如「正在查找世界资料…」），改为声明在工具定义上，由宿主发出。
- 命名规则（导入期自检）：`^[a-z][a-z0-9_]{0,39}$`，角色工具与创作工具的名字全局不重复。最长 40 字符，加上 `mcp__fireside__` 前缀仍在各家 64 字符的上限内。角色工具在 `define_tool` 里查（`TOOL_LIBRARY` 导入即生成）；创作工具在实例上现场生成目录，由定义模块在导入时调 `check_tool_names`（合规、彼此不重名、不与角色工具重名）；宿主再拒绝目录里的重名。
- 首参仍是 `TurnDeps`。创作工具保持绑定方法的形式（持有世界、资料与已读引用），但删掉 `AuthoringTools.allowed` 与各函数里的 `on_status` 调用。
- 返回 `str | list[str]`，由宿主统一渲染为文本（列表按换行拼接）。

### 3.2 工具宿主

签名约定（不是可直接粘贴的实现）：

```python
@dataclass(frozen=True)
class ToolReply:
    text: str
    is_error: bool


class ToolHost:
    """一次 loop 调用的工具宿主：唯一执行入口，调用结束即弃。"""

    def __init__(
        self, tools: Sequence[LoopTool], deps: TurnDeps, *, on_status: Callable[[str], None] | None = None
    ) -> None: ...

    @property
    def tools(self) -> tuple[LoopTool, ...]: ...  # 本次目录，顺序稳定

    listed: asyncio.Event  # 有客户端拉过工具列表（直连传输在绑定时置位）

    async def call(self, name: str, arguments: Mapping[str, object]) -> ToolReply: ...
```

`call` 的步骤（顺序即契约）：

1. `deps.check_cancel()`；
2. 名字不在本次目录 → `is_error`（「没有这个工具」）；
3. 按函数签名校验参数（用 pydantic 按签名生成校验，不新增 jsonschema 依赖）；不合规 → `is_error`，附字段说明；
4. 已达 `deps.profile.max_tool_calls` → 返回 `ENOUGH`（不算错误），记 `error="limit"`；
5. 工具声明了 `status` 就发出状态文字；
6. 执行并计时（单次超时见 §3.4 第 5 条）；
7. 渲染结果，写 `ToolCallRecord`（`deps.tool_calls`），失败按 §3.5 分类；
8. 返回 `ToolReply`。需要中止时，把原异常记进 `deps.fatal` 并原样抛出。

`TurnDeps` 新增 `fatal: BaseException | None`，`check_cancel()` 在它非空时原样抛出。各引擎已有的取消检查点（每条通知、每条流消息、ACP 的每次轮询）因此都会在下一个检查点中止。

调用记录只有一个来源，就是宿主：trace 的 `tool_calls` 与 `inner_monologues` 由宿主执行的函数写入，不从引擎的转录里解析。

### 3.3 两种传输

- **MCP 传输**（现 `fireside_agents/loops/_mcp_bridge.py`，改为包在 `ToolHost` 外的薄层）：回环端口 + 随机令牌 + 标准库中继（`fireside_agents/loops/_mcp_relay.py` 不变）。`tools/list` 由 `host.tools` 生成并置位 `listed`；`tools/call` 只调 `host.call`，把 `ToolReply` 编成 `{"content": [{"type": "text", "text": …}], "isError": …}`。`host.call` 抛出（需要中止）时，回一条「本回合已中止」的 `isError`，loop 在下一个检查点抛出原异常。协议方法集合保持现状。
- **直连传输**（pydantic-ai，D1）：按 `host.tools` 逐个用 `Tool.from_schema(function, name, description, json_schema)` 生成工具，函数体只调 `host.call`。`is_error` 以同样的文字交回模型（实现用普通返回，不触发 pydantic-ai 的重试，宿主的每回合上限自然先生效）；需要中止时异常自然穿出。删除 `bind_tool` 的签名重建。压缩时保留 `inner_monologue` 结果（`KEEP_TOOL_RESULTS`）按名字生效，名字不变。
- 两种传输对同一组调用，必须产出相同的模型可见文本与相同的调用记录（AC-TOOL-02）。

### 3.4 引擎适配器

每个引擎只保留两件事：**怎么登记**，**怎么解析它报上来的工具调用**。

```python
class ToolNames(Protocol):
    def visible(self, name: str) -> str: ...  # 规范名 → 模型看到的名字
    def canonical(self, reported: str) -> str | None: ...  # 引擎报上来的名字 → 规范名；不是 Fireside 工具 → None
```

`AgentLoop` 增加属性 `tool_names: ToolNames`。

| 引擎 | 登记 | `visible(x)` | 允许出现的引擎自带工具 |
|---|---|---|---|
| pydantic-ai | 直连传输 | `x` | 输出工具 `final_result`；harness 能力的 `load_capability`、`read_tool_result` |
| Claude Code | `mcp_servers={"fireside": {"type": "stdio", "command": …, "args": […], "env": {…}}}`；`allowed_tools` 只列本回合工具；`tools=[]`、`setting_sources=[]`、`strict_mcp_config` 不变 | `mcp__fireside__x` | `StructuredOutput` |
| Codex | `thread_start(config={"mcp_servers": {"fireside": …}})`，`enabled_tools` 只列本回合工具（现状） | 命名空间 `mcp__fireside` 下的 `x`，提示词里写作 `mcp__fireside.x` | 三个 MCP 资源工具，且只能指向工具桥（现状） |
| Kimi Code | ACP `session/new` 的 `mcpServers`，权限只放行 `mcp__fireside__*`（现状） | `mcp__fireside__x` | 无 |
| OpenCode | 本回合配置里的 MCP 服务器，权限只放行 `fireside_*`（现状） | `fireside_x` | 无 |

外部引擎共同遵守（共用 `_shared.ToolGuard`）：

1. **越界兜底**：协议解析看到的每个工具调用都过同一个守卫。`canonical()` 认得且在本次目录里，或者在该引擎「允许出现」的列表里，才放行；否则中断（`E_PROVIDER_REJECTED`）。Claude 要补上这道守卫（检查 `AssistantMessage` 里的 `tool_use` 块）。
2. **就绪**（D4）：第一次模型响应到达时，本回合有工具而 `host.listed` 未置位 → 中断（`E_PROVIDER_UNAVAILABLE`，文案说明运行引擎没有加载 Fireside 的工具）。OpenCode 现有的提前等待可以保留，但超时后不再不带工具照跑。
3. **步数兜底**统一为 `max_tool_calls + 3`。Codex 有对应配置就用，没有就按模型响应数在通知流里兜底中断。宿主的每回合上限仍是唯一的业务上限。
4. **提示词里的工具名**：实例层提到工具名的地方（如 `fireside_agents/roles.py:93`「可以先用 inner_monologue 在心里想一想」）经 `loop.tool_names.visible()` 渲染，不写死规范名。
5. **超时**：宿主对单次工具调用设超时（`agents.tool_timeout_s`，缺省 300 秒），超时按基础设施失败处理（§3.5）。各引擎客户端的工具超时配置为宿主超时 + 30 秒，避免客户端已放弃而宿主仍写入独白：

   | 引擎 | 客户端缺省（2026-10-15 核对） | 设置方式 |
   |---|---|---|
   | Claude Code | 约 28 小时 | 环境变量 `MCP_TOOL_TIMEOUT`（毫秒） |
   | Codex | 60 秒 | MCP 服务器配置 `tool_timeout_sec` |
   | Kimi Code | 未显式设置时按它的全局缺省 | 环境变量 `KIMI_MCP_TOOL_TIMEOUT_MS` |
   | OpenCode 2.x | 未显式设置时按它的全局缺省 | MCP 服务器配置 `timeout.execution`（毫秒） |
6. 协议解析的其他用途（转录、流式输出过滤、请求计数）不变，但不得把解析结果当作调用记录。

### 3.5 失败语义（D2）

| 情形 | 模型看到 | 本次 run | 调用记录 |
|---|---|---|---|
| 未知工具、参数不合规 | 错误文字（说明哪里不对） | 继续 | 记原因 |
| 工具抛 `E_VALIDATION` / `E_NOT_FOUND`（如「资料不在当前世界中」「读取位置不能为负数」） | 错误文字（异常的 message） | 继续 | 记原因 |
| 达到每回合上限 | `ENOUGH` | 继续 | `error="limit"` |
| 取消：`E_CANCELLED` / `E_INTERRUPTED`、`CancelledError` | — | 中止，原样上抛，trace 为 `cancelled` | 记原因 |
| 其余一切：`ProviderError`（如独白调用文本服务失败）、`E_BUDGET_EXCEEDED`、单次超时、未预期的异常 | 外部引擎可能收到「本回合已中止」 | 中止，原样上抛，trace 为 `failed` | 记原因 |

- 交回模型的只有白名单里的几类错误，其余一律中止，不靠猜测分类。
- 中止后，rehearsal 按原事务规则回滚本 run 的事件（20-agents §4.2 不变）。
- 交回模型的错误文字不得带出本席位可见范围以外的内容。工具本身只经 `SeatLens` 读取，INV-1 不变。

## 4. 移除 Antigravity

### 4.1 清单

后端：

- 删除 `fireside_agents/loops/antigravity.py` 与 `fireside-agents/tests/test_loops_antigravity.py`。
- `fireside_agents/loops/__init__.py`：删掉 `KNOWN_LOOPS["antigravity"]`、`_make_antigravity`、`_MAKERS` 与 `_EXTRA_MODULES` 中的项、`probe_loop` 里的分支，以及注释里的 `--extra antigravity`。
- `fireside_agents/model.py:42`：`LoopName` 去掉 `"antigravity"`（导入期自检会要求注册表随之一致）。
- `backend/libs/fireside-agents/pyproject.toml:20` 与 `backend/pyproject.toml:16` 的 `antigravity` extra，`backend/pyproject.toml:86` 的 ruff 单文件豁免；然后在 `backend/` 下重新 `uv lock`。
- `fireside_server/doctor.py:34` 的提示项；`fireside_server/container.py` 中 `_allow_harness_models` 的 docstring 去掉 `google:`（登记来自注册表，删项后自动消失）。
- `fireside_llm/secrets.py:27` 的 `gemini` 别名只给 Antigravity 用，删除（实施时再 `git grep` 确认没有别的使用方）。`fireside_llm/models/models_dev.py:51` 的 `google` 保留在快照里，只改注释。
- `fireside-llm/tests/test_models_dev.py:197` 改用合成的命名空间（`allow_external(source=…)` 这项能力保留）。
- `backend/tests/test_agents.py:236` 的引擎集合。

前端：

- `frontend/packages/web/src/shared/ui/AgentEngineBadge.tsx:3` 名单里的 `antigravity`；`frontend/packages/api-client/src/types.ts:656` 的 `AgentLoopName`。
- 在 `frontend/` 下 `pnpm gen:api`，重新生成 `frontend/openapi.json` 与 `frontend/packages/api-client/src/generated.ts`。

文档：

- 20-agents §3.2 的 Antigravity 条目与 AC-AGT-21；02-llm `:225`（`google:` 命名空间）与 `:348`（`GEMINI_API_KEY`）；20-frontend/05-screens `:153` 的引擎列表；30-contracts/01-rest-api `:301`；16-cli-and-samples `:83`；04-decisions 的 D-066 标注「由 D-069 撤回」；40/06 的审计条目。

完成判据：`git grep -n -i antigravity` 只剩决策记录与审计里的历史说明。

### 4.2 存量数据宽容读取

- **全局设置 `agent_loop` 存的是 `antigravity`**：`SettingsRepo.get_model` 已经对不合法的存量值记 warning 并当作没有（`fireside_store/repos/settings.py:43`），会回到默认引擎。补一条测试即可。
- **角色模板 `agent_template:<role>` 的 `loop` 存的是 `antigravity`**：必须处理。否则整份模板校验失败被丢弃，作者给这个角色设的模型与系统提示词会被悄悄忽略。给 `AgentTemplate.loop` 加 `mode="before"` 的校验：不认识的引擎名 → `None`（跟随全局）并记 warning，下次保存时自然写回。
- **创作助手会话 `authoring_sessions.loop` 存的是 `antigravity`**：读取（列表、详情与续聊）时改用新会话此刻的默认引擎（模板 `loop` → 全局）与模板型号，并记 warning；库里的旧值不改写，这类会话一直跟随默认引擎。否则会话能打开，却每次发送都 400「未知的 agent loop harness」，也没有更换会话引擎的入口。
- **`config.yaml` 写了 `agents.loop: antigravity`**：保持启动即拒绝（未知名字的现有行为），报错文案说明该引擎已移除。
- **`secrets.yaml` 里的 `gemini` 项**：不再使用，不迁移。

## 5. 实施阶段

P0–P5 已于 2026-10-15 完成（P5 经作者同意，结果见实施记录）。每个阶段结束都要跑齐检查：后端 `uv run pytest -q`、`uv run ruff check .`、仓库根 `prek run pyrefly-backend --all-files`；动了前端或 API 时再跑 `pnpm typecheck && pnpm lint && pnpm test && pnpm check:api`。

| 阶段 | 内容 | 完成判据 |
|---|---|---|
| P0 移除 Antigravity | §4 全部（独立、机械，先做以缩小改动面） | AC-TOOL-12；检查全绿 |
| P1 工具宿主 | 新建宿主模块（建议 `fireside_agents/tool_host.py`），合并 `_traced`（`fireside_agents/tools.py:57`）、工具桥 `_call` 的错误处理（`fireside_agents/loops/_mcp_bridge.py:212`）、`AuthoringTools.allowed` 与 `on_status`；`McpBridge` 改为包在宿主外的 MCP 传输；新增 `TurnDeps.fatal`，改 `check_cancel`；新增 `LoopTool.status` 与命名自检。Claude 的 SDK handler 与 pydantic-ai 的现有绑定先直接转给 `ToolHost.call`，P2 再换传输 | 所有引擎的工具调用都经 `ToolHost.call` 执行；除 §3.5 的失败语义外行为不变；AC-TOOL-03、04、05、06、07、11 通过 |
| P2 引擎接入 | pydantic-ai 改直连传输（删 `bind_tool`）；Claude 改 stdio 中继并补越界守卫；Codex、Kimi、OpenCode 换用宿主，共用守卫、就绪、步数与超时规则；`AgentLoop.tool_names`；`roles.py` 等处经 `visible()` 渲染工具名 | AC-TOOL-01 至 10 |
| P3 一致性测试 | 新增 `fireside-agents/tests/test_tool_conformance.py`：五个引擎 × §7 场景，用各自已有的假会话、假客户端与假 ACP 代理（`fireside-agents/tests/fake_acp_agent.py`），经真实中继连到宿主；pydantic-ai 用离线模型。删掉被覆盖的逐引擎绑定测试（如 `fireside-agents/tests/test_loop.py` 里的 `bind_tool` 用例、`fireside-agents/tests/test_loops_sdk.py` 的 `test_claude_binds_neutral_tools_as_sdk_mcp`），保留检查登记写法（配置形状）的测试 | 覆盖 §7 全部能离线判定的项 |
| P4 文档 | 改写 20-agents §3.2 与 §4（工具宿主、两种传输、适配器表、失败语义）及 §7 验收；21-authoring「引擎与工具」；§4.1 所列的 Antigravity 条目；04-decisions 新增 D-069（§8.1）；40/06 更新，并删掉已过时的「Codex 演员没有角色工具」；design/README 文档地图加本页（§8.2）；本页状态改为「已实现」 | 文档与代码一致 |
| P5 真实冒烟（须作者同意） | 每个已安装且已登录的引擎：一回合角色调用（档案额外要求写明先调用 `inner_monologue`），加一次创作助手提问（会调用 `search_wiki`）；核对调用记录与独白事件 | AC-TOOL-13；结果记入 40/06 |

## 6. 风险与核对项

1. **Claude Code 的 MCP 工具延迟加载**：随包的 Claude Code 在没设 `ENABLE_TOOL_SEARCH` 时缺省开启工具搜索（2026-10-15 核对随包命令行），MCP 工具会藏到搜索工具后面。已在 loop 的环境变量里设 `ENABLE_TOOL_SEARCH=false`；越界守卫仍会把意外出现的搜索工具当作越界。P5 中真实 Claude Code 直接调用了 `mcp__fireside__inner_monologue` 与 `search_wiki`，没有出现搜索工具。
2. **中继进程**：Claude Code 用 Fireside 的解释器启动 `fireside_agents/loops/_mcp_relay.py`（`-I -S`，只用标准库），与 Codex、Kimi、OpenCode 相同；令牌经 stdio 服务器配置的 `env` 交给中继（离线测试经真实中继验证；P5 中真实 Claude Code 经中继调用工具成功）。
3. **客户端工具超时**：已逐个核对并配置（§3.4 第 5 条）。
4. **离线测试耗时**：直连传输不起子进程；新增的一致性测试约 8 秒（其中 ACP 两个引擎各起假代理与中继），删去的逐引擎重复用例抵掉一部分。
5. **pydantic-ai 能力**：`Tool.from_schema` 生成的工具照常受 `ToolOutputLimits` 与 `TieredCompaction(exclude_tools=…)` 约束，现有 harness 测试（`fireside-agents/tests/test_templates_harness.py`）回归通过。
6. **D2 带来的行为变化**：在外部引擎上，独白调用文本服务失败会让本次 run 失败（以前是悄悄没有独白）。没有可用的文本服务时，演员用不了「按需」或「每回合」独白。失败原样上抛文本服务的错误（`ProviderError`，带提供方），调用记录里留下这次失败的 `inner_monologue`。

## 7. 验收

| 编号 | 场景（Given / When） | 判定（Then） |
|---|---|---|
| AC-TOOL-01 | 任一引擎（假会话），本回合目录含角色工具 | 引擎拿到的工具恰为本次目录：名字（经 `visible()`）、描述、参数 schema 与目录一致，不多不少 |
| AC-TOOL-02 | 同一组调用（含返回列表的 `recall`）分别经五个引擎（即两种传输） | 模型可见的结果文本逐字相同；`ToolCallRecord`（名字、参数、结果预览、错误）相同 |
| AC-TOOL-03 | 缺参数、多参数或类型不对；MCP 传输上调用不存在的工具 | 各引擎都把同样的错误文字交回模型，回合继续，记录带原因；不存在的工具交回「没有这个工具」（引擎一侧：pydantic-ai 在引擎内先行拒绝，外部引擎报出即越界中断，见实施记录） |
| AC-TOOL-04 | 工具抛 `ValidationError`（如 `read_wiki` 传入不属于当前世界的 id） | 各引擎都交回同样的错误文字，回合继续；pydantic-ai 不再整回合失败 |
| AC-TOOL-05 | 角色工具与创作工具各自超过每回合上限 | 各引擎都返回 `ENOUGH`，记录 `error="limit"`；两类工具共用同一实现 |
| AC-TOOL-06 | `inner_monologue` 调用文本服务时抛 `ProviderError` | 每个引擎上本次 run 都失败并原样上抛该异常；trace 为 `failed`，含这条失败的工具记录；rehearsal 不写本 run 的事件 |
| AC-TOOL-07 | 工具执行中取消 | 每个引擎上本次 run 都以取消结束，trace 为 `cancelled` |
| AC-TOOL-08 | 外部引擎（含 Claude）报出不在本次目录、也不在允许列表里的工具调用 | 中断，`E_PROVIDER_REJECTED` |
| AC-TOOL-09 | 外部引擎到第一次模型响应时仍没拉过工具列表 | 中断，`E_PROVIDER_UNAVAILABLE`；不再出现不带工具照跑 |
| AC-TOOL-10 | 测试里用 `define_tool` 临时登记一个新工具 | 不改任何引擎代码，五个引擎都能列出并调用它，结果与记录一致 |
| AC-TOOL-11 | 工具名不合规（大写、超过 40 字符），或角色工具与创作工具重名 | 导入期自检失败 |
| AC-TOOL-12 | 移除 Antigravity 后：存量 `agent_loop = antigravity`；存量模板 `loop = antigravity` 且设了模型与系统提示词；存量创作会话 `loop = antigravity` | 前者回到默认引擎并记 warning；模板其余字段照常生效，`loop` 视为跟随全局；创作会话的列表、详情与续聊改用默认引擎；`GET /agent-loops` 不含 antigravity；`git grep -i antigravity` 只剩历史说明 |
| AC-TOOL-13 | 真实冒烟（P5） | 每个已登录引擎上：强制调用的 `inner_monologue` 有调用记录和独白事件；创作助手提问时 `search_wiki` 经宿主执行（宿主日志可见） |

## 8. 登记文字（已登记）

### 8.1 04-decisions 新增一行

```markdown
| D-069 | **Fireside 的工具只定义一次、只经一个工具宿主执行，所有运行引擎以同一机制接入；移除 Antigravity**（已实现，[22](../10-backend/22-tool-layer.md)）。工具宿主 `ToolHost` 是唯一执行入口：参数校验、每回合上限、取消、调用记录、结果文本与失败分类只实现一次。外部引擎（Claude Code、Codex、Kimi Code、OpenCode）一律经 MCP 工具桥连到宿主，Claude Code 由进程内 SDK 服务器改为 stdio 中继；内置 pydantic-ai 同进程直连同一个宿主（不引入 MCP 客户端依赖，离线测试不多起子进程）。模型能改正的错交回模型，取消与基础设施失败中止本次 run；引擎没加载工具即中止，不再不带工具照跑。Antigravity 的代码、可选依赖与界面移除，D-066 撤回。**否决**：经各引擎的插件机制注入工具（插件会同时带入技能、钩子与附加指令，与隔离 INV-1 冲突，且其中的工具部分本身就是 MCP）；pydantic-ai 也走 MCP（要新增依赖、每回合多一个子进程，宿主语义并无差别）。 |
```

### 8.2 design/README 文档地图

在 `10-backend/` 下 `21-authoring.md` 之后加一行，并把 `21-authoring.md` 前的 `└──` 改为 `├──`：

```text
│   └── 22-tool-layer.md               统一工具层：工具宿主、两种传输与引擎适配器（D-069）
```
