# 20 · agents —— Agent 实例、工具与内心独白

| | |
|---|---|
| **包名** | `fireside-agents` / `fireside_agents` |
| **一句话** | 每个 Agent（角色席位、导演、旁白、总结、方向助手、驱动席自动驾驶）都是一个**实例**：持久化的档案（世界观、口吻、工具、内心独白策略）+ 每回合按档案经**可替换的 agent loop**（§3.2，缺省 pydantic-ai）跑一次；内心独白是一个工具，另起一次模型调用 |
| **允许依赖** | `kernel`、`llm`（`Gateway.metered()` 会话提供计量过的 pydantic-ai `Model`）、第三方 `pydantic-ai-slim` 的核心（`pydantic_ai`；**不含** `pydantic_ai.models.anthropic/openai` 与 `pydantic_ai.providers`，那是 `llm` 的事）与 `pydantic-ai-harness`（都只在 `loops/pydantic_ai.py` 里 import；loop 契约与工具目录保持中立） |
| **被依赖** | `rehearsal`（把实例的输出改写成领域对象并落事件）、`server`（档案的 REST、调试调用） |
| **守护的不变式** | INV-1（工具只能经 `SeatLens` 读席位可见的东西；独白事件的受众只有本席位）、INV-2（**运行时实例无状态**：状态只在档案表与事件日志里，每回合重建）、INV-9（每次逻辑调用按业务上下文归因；工具循环聚合记账） |
| **验收** | AC-AGT-01 ～ AC-AGT-20（§7）；工具层的跨引擎验收见 [22](22-tool-layer.md) §7 |

## 1. 为什么要有这一层

`rehearsal/agents/llm_agents.py` 原来是"拼一段提示词 → `gateway.call()` → 解析"的无状态函数。它解决不了三件事：

1. **不同的 Agent 发展不同的故事**：张三与周衡应该有各自的世界观、口吻、可用工具；导演与旁白也应该能单独调。那需要一份**按实例持久化**的配置，而不是写死在提示词里。
2. **内心独白不能靠模型的 thinking**：thinking 是模型的真实推理，可能带着作者视角、带着"我在扮演"的元认知、带着本不该知道的东西。独白必须是**角色的**声音，与 thinking 无关。所以独白是一个**工具**：角色实例在回合中调用 `inner_monologue(about=…)`，工具另起一次模型调用，只用角色可见的上下文生成一段独白，返回给实例，同时作为一条只有本席位能看见的事件落库。
3. **开发时能看清、能单独调用**：每一次实例调用（哪些工具、什么参数、产生了什么独白、花了多少 token）都要有记录；也要能在不推演的情况下对某个席位"试调用"一次。

## 2. 领域模型

```python
StoryRole = Literal["actor", "director", "narrator", "summarizer", "direction_assistant", "driver"]
AgentRole = Literal[StoryRole, "authoring_assistant"]  # 全局模板另含创作助手

@dataclass(frozen=True, kw_only=True)
class MonologuePolicy:
    mode: Literal["off", "on_demand", "every_turn"] = "on_demand"
    #   off        —— 不提供独白工具
    #   on_demand  —— 提供工具，由实例自己决定要不要想一想（缺省）
    #   every_turn —— 回合开始前系统先替它想一次，再把独白交给实例（不依赖模型是否会用工具）
    max_chars: int = 240

@dataclass(frozen=True, kw_only=True)
class AgentProfile:                        # 持久化：agent_profiles 表（结构与元数据类，INV-4）
    id: AgentProfileId
    channel_id: ChannelId
    role: StoryRole                       # 创作助手没有剧本档案
    seat_id: SeatId | None                 # role=actor 时必填；其余角色为 None（每剧本一个）
    worldview: str = ""                    # 这个实例看世界的方式（"人都是为利而来"）；进 system 指令
    style: str = ""                        # 口吻 / 文风
    instructions: str = ""                 # 作者对这个实例的额外要求
    tools: tuple[str, ...] = ()            # 启用的工具名，见 §4；空 = 按角色缺省
    monologue: MonologuePolicy = MonologuePolicy()
    max_tool_calls: int = 4                # 每回合工具调用上限（防循环）
    model: str | None = None               # 覆盖角色模板的模型（D-057）；None = 跟模板
    key_act_model: str | None = None       # 覆盖角色模板的命门幕模型；None = 跟模板
    version: int = 1                       # 每次修改 +1；写进 trace，便于对照
    created_at: datetime; updated_at: datetime

class AgentTemplate(BaseModel):           # 全局、每个角色一份（D-057）：settings 表 agent_template:<role>，设置页编辑
    role: AgentRole
    model: str | None = None               # 这个角色用的模型；None = 设置页的缺省模型（02-llm.md §4.3）
    key_act_model: str | None = None       # 命门幕改用的模型；None = 与平常相同
    system_prompt: str = ""                # 作者为这个角色写的系统提示词
    tools: tuple[str, ...] = ()            # 缺省工具；空 = 内置缺省（§3.1）；档案写了工具则以档案为准
    harness: HarnessSettings = HarnessSettings()   # §4.8；缺省全开
    version: int = 1; updated_at: datetime | None

class EffectiveAgent:                      # 模板 ⊕ 档案 = 一次调用实际用的配置
    model_for(key_act) → 档案.key_act_model ∨ 模板.key_act_model（命门幕）→ 档案.model ∨ 模板.model → None（缺省槽位）
    tools               → 档案.tools ∨ 模板.tools ∨ 内置缺省，再按独白策略增减 inner_monologue
    system_prompt(base) → base（角色基础指令，代码现场组装）→ 模板.system_prompt → 档案的世界观 / 口吻 / 额外要求

@dataclass(frozen=True, kw_only=True)
class AgentTrace:                          # 持久化：agent_traces 表（缓存与支撑类，可清空）
    id: str; profile_id: str | None; profile_version: int | None
    channel_id: str; role: AgentRole; seat_id: str | None
    run_id: str | None; act_id: str | None; purpose: str
    outcome: Literal["ok", "failed", "cancelled"]
    tool_calls: tuple[ToolCallRecord, ...]   # name / args / 结果摘要 / 耗时
    inner_monologues: tuple[str, ...]
    output: dict | None                      # 实例的结构化输出
    messages_json: str                       # pydantic-ai ModelMessagesTypeAdapter 的完整消息（可选保存，见配置）
    requests: int; tokens_in: int; tokens_out: int; cost_usd_micros: int
    error: str | None; started_at; ended_at
```

**档案缺省**：没有持久化档案的席位 / 角色用 `default_profile(role, seat)`（`persisted=false`），行为与持久化的缺省档案完全相同。作者第一次修改时才写库。没存过的角色模板同理用 `default_template(role)`。

**角色范围**：六种 `StoryRole` 有剧本档案与全局模板；`authoring_assistant` 只有全局模板，配置引擎、模型与系统提示词，工具由创作用例提供，不提供演出工具或命门幕模型，调用由 `fireside-authoring` 编排（`21-authoring.md`）。

**两层配置**（D-057）：全局角色模板管"这一类角色用什么模型、统一的系统提示词、缺省工具、harness 能力"；剧本里的档案管"这一个实例的世界观、口吻、额外要求、独白策略"，并可覆盖模型。llm 层只管提供方与密钥，不选模型。

**档案与分支**：档案是**剧本级**配置，不随分支变化（与权限矩阵同级）。"这个角色在这条线上经历了什么、想过什么"不在档案里——在事件日志里（§5），因此分支、回滚天然正确。

## 3. 运行时：实例 = 档案 + 可替换的 agent loop（缺省 pydantic-ai）

以下是异步调用关系示意，省略容器注入与实际参数类型；现行签名见 `host.py` / `instance.py` / `loop.py`。

```text
AgentHost(gateway, profiles: ProfileSource, templates: TemplateSource, traces: TraceSink, config,
          skill_roots=(内置技能, $FIRESIDE_HOME/skills), loop: AgentLoop | None)
  await host.effective(channel_id, role, seat_id) → EffectiveAgent       # 报价、试调用、界面展示也用它
  await host.actor(channel_id, seat_id)       → ActorInstance
  await host.director(channel_id)             → DirectorInstance
  await host.narrator(channel_id) / host.summarizer(...) / host.direction_assistant(...) / host.driver(...)
  loop 由 build_loop(模板 loop ∨ config.loop, …) 构造（五种实现，§3.2），可整体注入替换

AgentInstance                         # 一次性对象：每次调用前由 host 按模板 + 档案构造，调用后丢弃（INV-2）
  agent: EffectiveAgent; loop: AgentLoop
  run(prompt, *, base_instructions, output_type, deps) → InstanceResult(output, trace, inner_monologues)
      0. ctx = call_context(deps.ctx)   # 模型覆盖：命门幕先看命门幕模型 → 档案 > 模板 > llm 的缺省槽位
      1. request = LoopRequest(purpose, name, prompt, instructions=agent.system_prompt(基础指令),
                               output_type, tools=中立工具目录（§4）, harness=模板.harness（§4.8）,
                               ctx, deps, max_tool_calls=profile.max_tool_calls)
      2. result = await loop.run(request, capture)   # 契约见 §3.2；capture 收失败路径的部分观察
      3. 收集 tool 调用 / 独白 / 用量 → AgentTrace → traces.record(trace)（独立短写事务，失败只记日志）
```

- **thinking 请求侧不开启**（`model_settings["thinking"] = False`，pydantic-ai harness 的行为）。模型若仍返回 `ThinkingPart`，按 `agents.keep_thinking`（缺省 `true`）保留在 trace 的消息里，供作者查看演出过程；**无论开关如何都不写入任何事件或上下文**（独白不靠 thinking，D-055）。
- **工具调用上限**：每回合工具上限只在工具宿主里实现（`ToolHost`，§4）：超限的调用不执行，返回 `ENOUGH`（请实例直接行动），记 `error="limit"`。各引擎另有步数兜底，统一为 `max_tool_calls + 3` 次模型响应：pydantic-ai 用 `UsageLimits(request_limit=…)`，Claude 用 `max_turns`，Kimi Code 用 `max_steps_per_turn`，OpenCode 用 agent 的 `steps`，Codex 没有对应配置、按通知流里的模型响应数兜底；越线以 `E_MODEL_OUTPUT_INVALID`「没有在限定的步数内得到结果」失败（各引擎自己的步数限制按各自的报错）。
- **取消**：`LoopRequest.ctx.cancel_check` 在每次模型请求前、每次工具执行前（工具宿主的第一步）被调用，原样上抛。工具宿主判定要中止时把原异常记进 `TurnDeps.fatal`，`check_cancel` 在下一个检查点原样抛出它（[22](22-tool-layer.md) §3.5）。
- **一次实例调用 = 一次 loop `run`**（pydantic-ai harness 里是一次 `await Agent.run`），可能包含多次模型请求（工具循环、修复与压缩）；整个 metered 会话聚合为一条 `UsageRecord`。`AgentTrace.requests` 记录模型响应数；独白另开调用并单独记账。
- trace 在 metered 退出结算后读取用量，成功、输出修复失败、工具异常和取消都保留已观察到的消费。首次请求前失败仍为零；没有收到供应商用量的情况不能据此认定实际免费。账本持久化失败沿用日志处理，保留原异常与 trace 中已观察用量。

### 3.1 各角色的输出与缺省工具

| 角色 | 输出（pydantic 模型） | 缺省工具 | 读什么 |
|---|---|---|---|
| actor | `TurnOutput`（speech / action / structured / request_sub_channel / check_request） | `inner_monologue` `recall` `what_i_know_about` `look_around` | 只经 `SeatLens`（INV-1） |
| director | `InstructionOut` / `PickOut` | `seat_profile` `search_facts` | 作者视图（`AuthorLens`） |
| narrator | `NarrationOut` | 无 | 驱动席摘要 |
| summarizer | `SummaryOut` | `search_facts` | 作者视图 |
| direction_assistant | `SuggestionsOut` | `search_facts` | 作者视图 |
| driver | `DirectionOut` | `search_facts` | 作者视图 |

工具名是封闭集合（`TOOL_REGISTRY`）；档案里出现未知工具名 → 校验失败（`E_VALIDATION`）；某角色不允许的工具（例如给 actor 开 `search_facts`，那是全知查询）→ 校验失败。**角色视角的工具与作者视角的工具不相交**，这是 INV-1 在工具层的构造保证。

演员 `TurnOutput` 在返回领域层前校验已复现的跨字段串漏：`action` 缺失或空白，且 `speech` 中出现 `</speech>` 后接 `<parameter name="action">`、尾部有内容却没有 `</parameter>` 时，返回校验错误，要求模型保留叙事内容并分别填写台词和动作。沿用实例现有的 **一次输出修复**；再次失败则调用失败，不把非法输出写入事件，也不直接删改原文。

这项校验仅覆盖上述明确模式。代码围栏/反引号、成对引文中的标记、普通或完整 XML、已有非空 `action` 以及 `[来源请求]` 字样原样保留；后者仍属于质量观察。人类回合使用独立输入模型，不经过此校验。它不保证清除所有格式异常，也不验证动作连续性或道具位置；供应商的实际修复质量需另行验证。正式回归见 `fireside-agents/tests/test_outputs.py` 和 `backend/tests/test_actor_output_validation.py`。

演员原始上下文中的事件带类型与场合标识，区分公开台词、实际动作、导演指令与私下交流（[memory §2.3](06-memory.md#23-hydratedcontext)）。基础指令要求承接最新已发生动作，导演要求是意图和建议；若其与当前局面冲突，保留意图而不重置道具或重演整段动作。此规则不替模型判断一切剧情矛盾，也没有自动删改历史或拒绝正常的重复表达。实际模型能否遵守，仍需长程质量复测。

演员基础输出指令同时明确：`speech` 只写角色实际说出口的内容，未说出口的动作、姿态和舞台说明写入 `action`；同回合的变化按先后写清，起点、经过与结果相容。默认及自定义模板/档案都会收到这段基础指令，但这只是模型提示，不是确定性的语义验证器；不禁止普通括号或引文，不自动拆改文本，不修改人类回合输入及既有schema。

### 3.2 agent loop 的抽象：harness 是第二公民

跑工具循环的东西是一个可替换的 harness。实例层（`instance.py` / `roles.py`）只面对中立契约
（`loop.py`，不 import pydantic-ai）；换 harness 不动实例、角色与提示词。

| 契约件 | 含义 |
|---|---|
| `AgentLoop`（Protocol） | `name: str`；`tool_names: ToolNames`（规范名 ↔ 模型看到的名字，提示词里提到工具名时用 `visible()` 渲染）；`async run(request, capture) -> LoopResult`。成功返回 `LoopResult` 并把同一组观察值留在 `capture` 上；失败**原样上抛**（不包装、不覆盖原异常），抛出前把已观察到的值尽量填进 `capture`（trace 成败都写）。取消检查在每次模型请求前、每次工具执行前触发；工具全部只读；写事务里不得跑 loop |
| `LoopRequest[OutT]` | 一次调用的全部输入：`purpose`（记账）、`name`、`prompt`、`instructions`（最终系统指令）、`output_type`（pydantic 输出模型）、`tools`（中立工具目录，§4）、`harness`（能力开关，各 harness 自行取用、不认识的项忽略）、`ctx`（模型覆盖已解析的调用上下文）、`deps`、`max_tool_calls`、`max_tokens`、`on_output`（累计结构化输出的回调，只观察；创作助手投影 `answer`；演员回合经 `TurnHints.on_draft` 由 `drafts.TurnDrafter` 投影念头、台词与动作，旁白与幕前指令由 `drafts.text_projector` 投影 `text` / `instruction`，D-070；内心独白走网关 `Gateway.call(on_output=…)`）、`on_tool_status`（工具调用开始时的状态文字，由工具宿主发出，供创作助手展示进度） |
| `LoopResult[OutT]` | 成功路径的返回：`output`（结构化输出）、`requests`（模型响应数）、`usage`（tokens / 费用）、`messages_json`（转录，格式归 harness 所有，trace 只存不解析） |
| `LoopCapture` | 失败路径的部分观察：`requests` / `usage` / `messages_json`，实例据此写失败 trace |
| `LoopTool` | 中立工具：名字（`^[a-z][a-z0-9_]{0,39}$`，导入期自检）、描述（docstring 单一来源）、参数 JSON Schema、`async (deps, 参数…) -> 文本或若干行` 的函数、可选的状态文字 `status`；角色工具由 `TOOL_LIBRARY` / `build_loop_tools` 提供，创作工具由 `fireside_authoring` 现场生成 |
| `ToolHost` | 一次调用的工具宿主（`tool_host.py`）：所有引擎的唯一工具执行入口，校验、上限、取消、调用记录、结果文本与失败分类只在这里实现（§4，[22](22-tool-layer.md) §3.2） |

- **计量**归 harness：一次 loop = 账本一条（INV-9）。内置实现走 `Gateway.metered`；别的 harness 走自己的账本路径，归因规则不变，用量经 `LoopResult` / `LoopCapture` 报回。
- **注册与选择**：`build_loop(name, …)` 按名字构造（实现延迟 import），配置 `agents.loop` 选择（缺省 `pydantic_ai`，`Literal` 收紧；未知名字启动即拒绝）；角色模板的 `loop` 可覆盖全局选择，`AgentHost(loop=…)` 可整体注入测试实现。全局选择也可在设置页切换（`PUT /settings/agent-loop`）：写进设置表、改的是 `AgentHost` 共用的那份 `AgentsConfig`，所以下一次调用起生效；启动时存过的值覆盖配置文件。`GET /agent-loops` 返回可选项、安装状态、所需 extra、是否全局引擎，以及 `probe_loop` 的就绪探测（`LoopStatus`）：内置看网关此刻有无可用的缺省模型；Claude 问 SDK 会用的那个 Claude Code 命令行 `claude auth status`；Codex 问随包 CLI 的 `codex login status`；Kimi Code 看 `kimi --version`（≥ 2.0）与用户配置里默认模型的登录凭据；OpenCode 看 `opencode --version`（≥ 2.0）、`opencode auth export` 里能带进隔离环境的 API 密钥数与 `opencode api model.default`。探测只读、不发模型请求，只取是否登录，不回传账号信息；命令行缺失、超时或输出认不出时报「探测不出」（`ready = null`）。驱动本机命令行的 harness 在注册表登记命令名与缺省安装位置（`LoopInfo.command` / `command_paths`），找不到命令行即视为未安装（`missing_requirement` 给出原因，设置页不可选、`build_loop` 拒绝）；自己解析模型名的 harness 登记命名空间（`LoopInfo.model_namespace`：`kimi` / `opencode`），组合根据此让网关目录放行 `kimi:…` / `opencode:…` 这类 id；登记了 models.dev 来源的（`LoopInfo.model_source`）目录按那里的价格与窗口给规格，harness 据此估算费用（`ModelCatalog.allow_external`：可填进 Agent 设置、窗口取注册表登记值，网关调用与报价照旧报不可用，与 Codex / Claude 无网关密钥时一致），设置页按 `LoopInfo.model_format` 提示写法。
- **内置实现**（`loops/pydantic_ai.py`）：`Gateway.metered` 计量会话 + pydantic-ai `Agent` + `pydantic-ai-harness` 能力（§4.8）；工具经直连传输接到工具宿主：`bind_tools(host)` 按目录用 `Tool.from_schema` 生成工具，函数体只调 `ToolHost.call`（schema 与描述以中立目录为准，参数由宿主校验，错误以普通结果文本交回）；转录用 `ModelMessagesTypeAdapter` 序列化（前端按 `kind/parts[].part_kind` 解析），`agents.keep_thinking` 控制思考片段取舍。包里只有本文件 import pydantic-ai / pydantic-ai-harness。
- **Claude Agent SDK**（`loops/claude_sdk.py`，可选 extra `claude`）：关闭 Claude Code 内置工具（`tools=[]`），工具桥经 stdio 中继登记为 MCP 服务器 `fireside`（与 Codex / Kimi Code / OpenCode 同一个），`allowed_tools` 只放行本回合的 `mcp__fireside__*`，`setting_sources=[]` + `strict_mcp_config` 不加载本机设置；关掉工具搜索（`ENABLE_TOOL_SEARCH=false`，否则 MCP 工具会藏到搜索工具后面），`MCP_TOOL_TIMEOUT` 不短于宿主的单次超时。`AssistantMessage` 里的每个 `tool_use` 块过越界兜底（只认本回合工具与结构化输出的 `StructuredOutput`），本回合有工具而第一次模型响应时宿主还没被要过工具列表即中断。结构化输出不合规时在同一 session 修复一次（修复回合不登记工具）。SDK 的用量、费用与转录写入统一账本和 trace。
- **Codex**（`loops/codex.py`，可选 extra `codex`）：每次调用使用一个 ephemeral thread、只读沙箱并拒绝审批请求。通知流只消费一次，同时收集取消、用量、最终条目与转录；结构化输出不合规时在同一 thread 修复一次。
  - **工具**：角色工具经工具桥（`loops/_mcp_bridge.py`，与 ACP harness 同一个）提供：`thread_start(config=…)` 把它登记成 thread 级的 stdio MCP 服务器 `fireside`（令牌随 JSON-RPC 交给 app-server，不进命令行），`enabled_tools` 只列本回合工具，`default_tools_approval_mode = "approve"`（审批策略是 never，不放行的 MCP 调用一律失败），`tool_timeout_sec` 不短于宿主的单次超时（Codex 缺省 60 秒）。模型看到命名空间工具 `mcp__fireside`（提示词里写作 `mcp__fireside.<工具>`），外加 Codex 只要配了 MCP 服务器就附带、关不掉的三个资源工具（`list_mcp_resources` / `list_mcp_resource_templates` / `read_mcp_resource`）：能连上的只有工具桥，桥对资源列表回空。用户的 Codex 配置里若也有叫 `fireside` 的 MCP 服务器，两份配置会合并，带工具的调用拒绝运行。
  - **计量**：用量取 `thread/tokenUsage/updated` 的 thread 累计值：`input_tokens` 已含缓存命中、`output_tokens` 已含推理（真实运行里 `total_tokens` 恒等于两者之和），不再另加；累计值每涨一次计一次模型响应（工具往返各一次）。实际用的模型开 thread 后经 `thread/read` 读回（没指定时由 Codex 自选，`model/rerouted` 改道后跟着换），账本记它；提供方是 `openai` 时按网关目录的价格估算费用（缓存命中按缓存读取价），目录不认识或价格未知 → `cost_unknown`。ChatGPT 登录下这是按 API 价格的估算，与 Claude Code 在订阅登录下报的费用同一口径。
  - **结构化输出**：Codex 以 OpenAI strict 模式发出 `output_schema`，pydantic 的原样 schema 会被 400 拒；发出前改写为 strict 形状（每个对象 `additionalProperties: false`、全部属性必填，去掉 `default` 与长度约束——长度仍由解析时的 pydantic 校验，不合规走修复）。转录不存流式增量通知（全文在 `item/completed` 里）。
  - **上下文预算**：SDK harness 不经网关，用自己的运行时与登录；rehearsal 的导演 / 演员窗口、报价估算与试演预览经 `AgentHost.context_model` 解析——目录认识所用模型就用目录窗口，否则用注册表 `LoopInfo.context_window`（Codex 272k、Claude 200k），不要求网关有可用模型。
  - **隔离（INV-1）**：Codex 缺省给模型 shell、看图、联网搜索、MCP、子代理、代码模式等内置能力，并把工作目录的 `AGENTS.md`、用户技能与钩子拼进上下文；只读沙箱仍可读整个文件系统（含数据库）。每次调用因此：在回合即删的空临时目录里运行；以进程级配置覆盖（`ISOLATION_OVERRIDES`）关掉内置工具与附加指令；逐个停用用户配置里的 MCP 服务器（`codex mcp list --json` 枚举，名字不能安全停用则拒绝运行）；按型号开启的能力（代码模式、子代理协作、`apply_patch`）改写模型目录后经 `model_catalog_json` 交回。沿用本机 Codex 登录（ChatGPT 登录不复制，避免刷新令牌失效）；Claude / Codex 均不再接收 Fireside 文本服务里的密钥。兜底：通知流出现消息 / 推理 / 压缩以外的条目即中断并以 `E_PROVIDER_REJECTED` 失败，只碰得到工具桥的 MCP 调用除外（本回合的桥上工具；不指定服务器或指向工具桥的资源工具）。实际发给模型的请求经本地假 Responses 服务核对：没有任何内置工具，工具只有 `mcp__fireside` 命名空间里的本回合工具与上述资源工具，输入只有系统指令与提示词。
- **ACP harness**（`loops/_acp_loop.py` 骨架 + `loops/_acp.py` 客户端，Kimi Code 与 OpenCode 共用）：外部编码代理以 ACP（Agent Client Protocol，stdio 上一行一条的 JSON-RPC）子进程运行；一次调用 = 一个新会话上的初始回合与至多一次修复回合，进程、会话与临时目录随回合结束而弃（INV-2）。客户端不声明文件系统、终端与表单能力；子进程在自己的进程组里启动，关闭时先关 stdin，超时整组结束（代理自己起的私有服务与中继不留孤儿）。
  - **结构化输出**：代理没有原生的 JSON Schema 约束；系统指令末尾附 schema 与「只输出一个 JSON 对象」（`fireside_llm.structured`），回复取最后一次工具调用之后的文本，抽取并校验，不合规在同一会话修复一次，再失败 `E_MODEL_OUTPUT_INVALID`。
  - **工具**：工具桥（`loops/_mcp_bridge.py`）在本进程开本机回环端口（随机端口 + 随机令牌，回合结束即关），实现 MCP 的最小子集（`initialize` / `ping` / `tools/list` / `tools/call`，外加空的 `prompts/list`、`resources/list` 与 `resources/templates/list`），只暴露本回合的中立工具；代理以 stdio MCP 方式启动标准库中继 `_mcp_relay.py`（`python -I -S`，令牌只经环境变量）。执行、校验与失败语义都在工具宿主里：模型能改正的错以 `isError` 交回，需要中止时回「本回合已中止」，原异常在下一个检查点原样上抛（§4）。
  - **隔离兜底**：流里出现不属于本回合工具的工具调用即中断并 `E_PROVIDER_REJECTED`；权限请求只放行本回合工具；本回合有工具而代理到第一次模型响应时还没要过工具列表即中断并 `E_PROVIDER_UNAVAILABLE`（不带工具照跑等于角色悄悄没有工具）。代理回 JSON-RPC 错误（比如所选的服务已下线）转为 `E_PROVIDER_REJECTED`，原话带上。
  - **取消与计量**：等回复期间每 0.5 秒检查取消，取消时发 `session/cancel` 并原样上抛；一次调用 = 账本一条，用量来源由各实现决定；转录是合并后的更新序列（提示词、文本、思考、工具调用与结果、每回合结束原因与用量），`agents.keep_thinking` 控制剔除思考条目。
  - **模型**：会话回复的模型选项里没有要的模型时，先等代理推送新选项（`config_option_update`，代理在后台刷新模型目录）至多 10 秒；指定的模型仍没有 → `E_VALIDATION` 并列出可选项。
- **Kimi Code**（`loops/kimi_code.py`，需要本机 Kimi Code 2.x 的 `kimi` 命令行）：`kimi acp`。每次调用另起临时 `KIMI_CODE_HOME`（`HOME` 也指向临时目录）：`SYSTEM.md` = 最终系统指令（整体替换内置主提示词，不带 `AGENTS.md`、技能等占位）；`config.toml` 只从用户配置带走 `default_model` / `providers` / `models` / `thinking`，钩子、服务、权限、插件与技能目录一概不带，`[tools] enabled` 只放行工具桥（没有工具时即零工具），关遥测与文件监视；`credentials/` 与 `oauth/` 以符号链接指回用户目录（令牌刷新写回原处，不复制），`region` / `device_id` 复制；会改变隔离结果的 `KIMI_MODEL_*` 等环境变量去掉。工具桥经 `session/new` 的 stdio MCP 服务器交出，模型看到的名字是 `mcp__fireside__<工具>`，客户端工具超时（`KIMI_MCP_TOOL_TIMEOUT_MS`）不短于宿主的单次超时。模型写 `kimi:<别名>`，没指定用用户的 `default_model`。ACP 不报逐回合用量：进程退出后读临时目录里会话的 `wire.jsonl`（`usage.record` 求和、`llm.request` 计数），费用未知。发给模型的请求经本地假 OpenAI 兼容服务核对：系统指令只有我们的内容，工具只有工具桥，另附 Kimi 的一条日期提醒。
- **OpenCode**（`loops/opencode.py`，需要本机 OpenCode 2.x 的 `opencode` 命令行）：`opencode acp`（它在继承来的环境里起私有服务，不连用户的后台服务）。`HOME` 指向临时目录、去掉 `XDG_*_HOME` 与 `OPENCODE_*`，`OPENCODE_DB=:memory:`（会话不落盘，不进用户数据库），`OPENCODE_DISABLE_PROJECT_CONFIG`；配置整份经 `OPENCODE_CONFIG_CONTENT`：自定义主 agent `fireside`（`system` = 最终系统指令，权限先全部拒绝再只放行 `fireside_*`——被拒绝的内置工具不出现在工具列表里，`steps` = 工具上限 + 3），关掉生成标题的隐藏 agent（否则每会话多一次模型调用）、自动压缩、快照与更新检查；工具桥写成 `codemode: false` 的本地 MCP 服务器（`timeout.execution` 不短于宿主的单次超时）。OpenCode 在会话建好后才异步连接 MCP，发提示词前等工具桥收到提示词列表请求（它在登记完工具之后才要）再留 0.25 秒；15 秒内等不到即中断（`E_PROVIDER_UNAVAILABLE`），不再不带工具照跑。凭据：`opencode auth export` 读出用户存的 API 密钥（只取 `key` 类型；OAuth 与 OpenCode 账号登录不带进来，刷新会轮换令牌），Fireside 的 anthropic / openai / openrouter 密钥在 OpenCode 没有同名凭据时补上；密钥只进子进程环境变量，配置里以 `{env:…}` 引用。模型写 `opencode:<提供方>/<模型>`；没指定用 `opencode api model.default` 问到的用户环境默认（它若要 OpenCode 账号登录则跑不了，设置页会提醒去指定）。OpenCode 随包的模型目录会过期（免费模型更替很快），所以不禁用目录刷新，也不读 v1 的 `models.json` 缓存。用量来自 ACP 结束回合的 `usage`，费用来自 `usage_update` 的会话累计金额（OpenCode 按目录计价）。发给模型的请求经本地假服务核对：系统指令是我们的内容后接 OpenCode 的模型名、日期与工作目录说明，工具只有工具桥。
  - **上下文预算**：与 Codex / Claude 同一规则（`AgentHost.context_model`）：注册表窗口 Kimi Code 262 144、OpenCode 128 000。
- **不变式不受影响**：INV-1（工具只经 `SeatLens` / `AuthorLens`）、INV-2（loop 与工具宿主无跨回合状态，外溢存储只活一回合）由工具函数与依赖构造保证，与 harness 无关。

## 4. 工具

工具只定义一次、只经一个工具宿主执行，所有引擎以同一机制接入（D-069，细节与跨引擎验收见 [22-tool-layer.md](22-tool-layer.md)）：

- **定义**：每个工具是一项 `LoopTool`（`define_tool` 从函数签名与 docstring 生成；角色工具在 `tools.py` 的 `TOOL_LIBRARY`，创作工具在 `fireside_authoring`）。工具函数只做业务：不数上限、不查取消、不写调用记录、不发状态文字。
- **执行**：每次 loop 调用的工具宿主 `ToolHost.call` 是唯一执行入口，步骤顺序即契约：取消检查 → 认工具 → 按签名校验参数 → 每回合上限（超限返回 `ENOUGH`）→ 状态文字 → 带超时执行（`agents.tool_timeout_s`）→ 渲染结果（多行按换行拼接）并写 `ToolCallRecord` → 返回或中止。`AgentTrace.tool_calls` 只来自宿主，不从引擎的转录里解析。
- **两种传输**：外部引擎经工具桥（本机回环端口 + 随机令牌 + 标准库 stdio 中继，MCP）连到宿主；pydantic-ai 同进程直连（`Tool.from_schema` 生成的工具，函数体只调宿主）。两种传输对同一组调用产出相同的模型可见文本与调用记录。
- **引擎适配**：每个引擎只负责怎么登记、怎么解析它报上来的工具调用；名字映射是 `AgentLoop.tool_names`，提示词里提到工具名时经 `visible()` 渲染，且只提本回合目录里有的工具（提到目录外的工具会诱使模型调用，外部引擎上即越界中断）。外部引擎共用越界、就绪与步数三道兜底（`loops/_shared.py` 的 `ToolGuard`）。

| 引擎 | 模型看到的名字（以 `recall` 为例） | 允许出现的引擎自带工具 |
|---|---|---|
| pydantic-ai | `recall` | 输出工具 `final_result`；harness 能力的 `load_capability`、`read_tool_result` |
| Claude Code | `mcp__fireside__recall` | `StructuredOutput` |
| Codex | 命名空间 `mcp__fireside` 下的 `recall` | 三个 MCP 资源工具，且只能指向工具桥 |
| Kimi Code | `mcp__fireside__recall` | 无 |
| OpenCode | `fireside_recall` | 无 |

**失败语义**：未知工具、参数不合规、工具抛 `E_VALIDATION` / `E_NOT_FOUND` → 错误文字交回模型，回合继续，记录带原因；达到每回合上限 → `ENOUGH`，记 `error="limit"`；取消与其余一切（如独白调用文本服务失败的 `ProviderError`、单次超时、未预期的异常）→ 中止本次 run，原样上抛，trace 记 `cancelled` / `failed` 并带这条工具记录，rehearsal 按原事务规则回滚本 run 的事件。交回模型的错误文字不带出本席位可见范围以外的内容。

### 4.1 `SeatLens`（角色视角的读端口；`rehearsal` 用 `repos` 的只读查询实现（不开事务））

```python
class SeatLens(Protocol):
    seat_id: str; entity_id: str; name: str
    def recall(self, query: str, limit: int = 6) -> list[str]: ...        # 本席位可见事件中按词法相关度检索（经 channel.visible_events）
    def known_about(self, name: str, limit: int = 8) -> list[str]: ...    # 本角色知晓的、提到该名字的设定（经 world.facts_known）
    def surroundings(self) -> str: ...                                    # 当前交流范围、本幕登记的参与角色；不推断物理位置
    def recent_inner(self, limit: int = 3) -> list[str]: ...              # 本角色在这条线上最近的内心独白
```

实现只允许调用 `visible_events(seat_id, lineage, upto)` 与 `facts_known_on_lineage(…, entity_id)`——与 hydration 同一个入口，所以"工具查出来的"⊆"hydration 能看见的"。

`recall` 的词法检索键包含可见事件的作者姓名与正文，因此第一人称台词不必自报姓名也能按说话人查找。幕号、交流范围等展示标签不进入检索键；返回仍是带作者和场合的原文，台词不自动成为已核实事实。内心独白继续由独立工具读取，受众、分支血统和本回合截止序号先于排序生效。检索沿用二元组重叠、同分先取较早事件、选中后按时间顺序返回；姓名命中不保证长历史中某条原话能进入有限结果，也不保证模型会主动调用工具。

### 4.2 `inner_monologue(about: str) -> str`

```
InnerVoice.speak(profile, seat_context_text, about, moment) → str
  purpose = "inner_monologue"（落到缺省模型的 cheap 槽位，02-llm.md §4.3）
  输入：角色档案 + 档案世界观 / 口吻 + hydrate 出的角色上下文（与本回合相同）+ about + 此刻局面
  不输入：实例本回合的消息历史、模型的 thinking、导演指令原文（导演指令已经在角色可见事件里，按可见性来）
  输出：InnerMonologueOut(text)，空白折叠后不得超过该档案的 max_chars
```

- 工具返回独白文本给实例；同时把文本放进本回合的 `inner_monologues` 列表。
- 长度约束在本次调用独占的输出模型中校验，不共享或缓存角色上限，JSON schema形状保持不变。超长结果进入网关既有一次输出修复，要求在原上限内重写完整念头；仍超长则以`E_MODEL_OUTPUT_INVALID`失败，保留两次请求的用量，不截取前缀冒充完整输出。长度按空白折叠后Python字符串的字符数计算，标点与保留的空格也计入；已有空文本返回`……`的行为保留，不改默认240字符或模型输出token额度。
- 初始提示与修复反馈共用长度说明，明确标点、空格也计数；建议按`max_chars * 3 // 4`的篇幅规划，围绕当前最相关的一两个念头保留关键条件和不确定性，不必复述全部经过。该数值只是软目标，超过它但仍在`max_chars`内的完整文本正常返回，不额外调用模型。默认上限240时建议约180字符。
- `on_demand`失败时本次 run 失败（所有引擎一致，§4 失败语义），演员调用记录及独白账本保留；`every_turn`的预先独白若失败，演员尚未启动，没有虚构的演员trace，失败独白账本仍保留。推演按原事务规则回滚本run事件，先前已有剧情不删除。长度合规只证明没有本地截字，不能保证模型改写保留全部语义。
- 独白区分可见动作、台词、导演指令与思考话题：`about` 和既有独白不是新增事件的证据。角色仍可猜测、误解、使用心理比喻并保留自己的信念；演员可以据念头决定下一步，但不能单凭念头重置已经发生的动作、人物位置或物件状态。两种独白模式都传入该规则，实际承接质量仍需真实演出验证。
- `rehearsal` 在落本回合事件的同一个写事务里，**先**写 `inner_monologue` 事件（作者 = 本席位，受众 = 仅本席位），**再**写 speech / action。
- `every_turn` 模式：回合开始前由实例先调用一次 `InnerVoice`（`about = "此刻"`），独白放进提示词与 `inner_monologues`，不再提供工具。

### 4.3 其余工具

| 工具 | 签名 | 视角 |
|---|---|---|
| `recall` | `(query: str) -> list[str]` | 角色 |
| `what_i_know_about` | `(name: str) -> list[str]` | 角色 |
| `look_around` | `() -> str` | 角色 |
| `seat_profile` | `(name: str) -> str` | 作者 |
| `search_facts` | `(query: str) -> list[str]` | 作者 |

工具全部只读；写入只发生在 `rehearsal` 的写事务里（CONVENTIONS §3：模型调用不在写事务内）。

### 4.8 harness 能力（pydantic-ai-harness，缺省全开）

每回合由 `harness.build_capabilities(模板.harness, …)` 构建，挂到这一回合的 `Agent(capabilities=…)`：

| 能力 | harness 组件 | 行为 | 设置（`HarnessSettings`） |
|---|---|---|---|
| 技能 | `Skills` | `<根>/common/` 与 `<根>/<角色>/` 下的 `SKILL.md`；模型先只看到名字与描述，需要时用 `load_capability` 加载正文。根目录：内置 → `$FIRESIDE_HOME/skills`，同名后者覆盖前者 | `skills`、`skill_names`（只开放其中几个） |
| 工具结果外溢 | `ToolOutputLimits` + `Spill` | 超长工具结果只留预览与句柄，模型用 `read_tool_result` 按需回读。外溢存储**只活在这一回合的内存里**（`TurnSpillStore`）：不落盘、不跨回合、不跨席位（INV-1） | `spill`、`spill_over_chars`、`spill_preview_chars` |
| 自动压缩 | `TieredCompaction`（`ClearToolResults` → `SummarizingCompaction`） | 上下文逼近窗口时先清旧工具结果（`inner_monologue` 除外），仍超再摘要；窗口取模型目录的值（不用 genai-prices 的登记）；摘要调用走本回合的计量模型，记在同一条账本里 | `compact`、`compact_target_fraction`、`compact_keep_tool_pairs`、`compact_keep_messages` |

模型不支持工具调用时只剩自动压缩（技能与回读都靠工具）。跨回合的上下文管理仍归 memory 的 hydration（每回合从头组装提示词），harness 只兜住一回合之内的工具循环。

## 5. 内心独白在事件日志里

- 新事件 kind：`inner_monologue`；允许的 `(kind, scope, author)`：`(inner_monologue, main|private, seat)`。
- 受众规则：`audience(inner_monologue) = (author_seat_id,)`——驱动席也不在受众里；作者视图看全部（作者不是席位）。
- **memory**：`inner_monologue` 事件不进段（不参与按段共享的蒸馏，D-017 不受影响），单独成为 `HydratedContext.inner_thoughts`（本角色最近 N 条，按血统顺序，原文），渲染为"【我心里想过】"。于是"实例发展出自己的故事"：下一回合、下一幕，它记得自己想过什么；换一条分支，就只记得那条线上想过的。
- **统一预算**：`inner_thoughts`与其他块一同参与装填、估算、分块token统计和降级；超出预算时先移除最旧念头，最终上下文使用装填结果。低预算、零调用估算与席位隔离已有回归，详见[统一装填规则](06-memory.md#44-预算装填与降级ac-mem-05)。
- **总结**：总结阶段的事件输入排除 `inner_monologue`（念头不是世界里发生的事，不产生设定候选）。其余事件携带原文、作者身份、场合与实际受众快照；私聊照常参与候选抽取，人物说法、承诺、指令不能自动升级为已发生事实。来源与后处理契约见 [rehearsal §2.5](07-rehearsal.md#25-summary-的产出约束)，模型仍不决定归属层或知晓者。
- **导出**：剧本导出的正文层不含独白；`include_author_notes=true` 时放进作者备注层。
- **回滚 / 重做**：独白事件带 `run_id`，与其他事件一起被回滚删除（既有机制，不加代码）。

## 6. 持久化与接口

- 配置：`agents.loop` 选择 agent loop 的 harness（§3.2；缺省 `pydantic_ai`，未知名字启动即拒绝；设置页存过的全局引擎在启动时覆盖它）。
- 表：`agent_profiles`（结构与元数据类）、`agent_traces`（缓存与支撑类，`agents.keep_messages` 控制是否保存 `messages_json`，缺省 `true`；`agents.keep_thinking` 控制消息里的思考片段是否保留，缺省 `true`；`context_json` 保存这次调用的上下文构建记录（`TraceContext`：区块、检索与缓存统计，由 rehearsal 从 `HydratedContext` 转换，只有 actor 路径传入）；`fireside agents prune --days N` 清理，省略 `--days` 使用 `agents.trace_retention_days`（缺省 30））。
- REST（作者权限）：
  - `GET  /channels/{cid}/agents` → 每个角色 / 席位的有效档案（`persisted` 标明是否已写库）
  - `PUT  /channels/{cid}/agents` → upsert 一份档案（`{role, seat_id?, worldview, style, instructions, tools, monologue, max_tool_calls, model?, key_act_model?}`；模型传空串 = 回到跟模板）。返回体带 `effective_model` 与 `effective_system_prompt`（最终提示词，基础指令处为占位）
  - `GET /agent-loops` → 已登记运行引擎、安装状态、所需 extra、就绪探测（`ready` / `auth` / `detail`）与 `active`
  - `PUT /settings/agent-loop` → 换全局运行引擎（`{loop}`；未安装 → `E_VALIDATION`），返回刷新后的引擎列表
  - `GET /agent-templates`、`PUT /agent-templates/{role}`（部分更新，`loop` 与 `harness` 可配置）、`DELETE /agent-templates/{role}`（回到缺省）；返回体带 `skills_available`
  - 缺省模型：`GET / PUT /settings/model-defaults`（02-llm.md §4.3）
  - `DELETE /channels/{cid}/agents/{profile_id}` → 回到缺省
  - `POST /channels/{cid}/agents/invoke` → **试调用**：`{seat_id, act_id?}` 在当前草稿（或指定幕）上让该席位的 actor 实例跑一回合，**不落事件**，只写 trace，返回输出、独白与 trace
  - `GET  /channels/{cid}/agent-traces?run_id=&act_id=&seat_id=&limit=` / `GET /agent-traces/{id}`（详情带 `context` 上下文构建记录与 `messages` 消息）
- 调用记录、试调用与提示词存档是正式诊断能力；清理历史记录应走保留策略，不把功能代码当一次性调试产物删除。
- CLI：`fireside agents list <channel_id>`、`fireside agents invoke <channel_id> --seat <seat_id>`、`fireside agents traces <channel_id> [--run …]`。

## 7. 验收

| 编号 | 场景 | 断言 |
|---|---|---|
| AC-AGT-01 | 离线模型跑一幕，actor 档案 `monologue=on_demand` | 每个 agent 回合先产生一条 `inner_monologue` 事件，受众 = 仅作者席位 |
| AC-AGT-02 | 同上，另一席位 hydrate | 其上下文文本不含任何他人独白（INV-1） |
| AC-AGT-03 | 下一回合同席位 hydrate | `inner_thoughts` 含上一条独白；切到另一分支则不含 |
| AC-AGT-04 | run 回滚 | 独白事件与其他事件一同消失；trace 保留 |
| AC-AGT-05 | 任意实例调用 | 发给模型的 `model_settings.thinking is False`；返回的 ThinkingPart 不进事件（trace 里按 `agents.keep_thinking` 保留，缺省保留） |
| AC-AGT-06 | 档案设置 `tools=["search_facts"]` 于 actor | `E_VALIDATION`（角色视角与作者视角工具不相交） |
| AC-AGT-07 | 试调用 | 不新增事件；新增一条 trace，含工具调用与独白 |
| AC-AGT-08 | 档案 `monologue=every_turn` 且模型不支持工具 | 仍然产生独白（系统先想），实例照常出手 |
| AC-AGT-09 | 模板选模型、档案覆盖、命门幕 | 档案模型 > 模板模型 > 缺省槽位；命门幕先看命门幕模型；最终提示词按"基础 → 模板 → 档案"组合 |
| AC-AGT-10 | 工具返回超过 `spill_over_chars` 的结果 | 模型看到的是预览 + 句柄，`read_tool_result` 可回读；另一回合读不到该句柄 |
| AC-AGT-11 | `$FIRESIDE_HOME/skills/common/x/SKILL.md` 与内置同名 | 只出现一次，以用户的为准；指令里只有名字与描述，正文要 `load_capability` |
| AC-AGT-12 | actor 试调用或推演一回合后查看 trace 详情 | `context.sections` 按发给模型的上下文顺序列出区块（档案 / 我知道的 / 我以为 / 记忆 / 本幕），首区块文本与首条 user prompt 开头一致；思考片段与工具调用随消息可见 |
| AC-AGT-13 | `AgentHost(loop=中立假实现)` 跑一次实例调用；再让假实现填 `LoopCapture` 后抛错 | 成功：输出与 trace 用 `LoopResult` 的 requests / usage / 转录；失败：原异常原样上抛，trace 仍带 capture 的部分观察。`build_loop` 对未知名字拒绝；`agents.loop` 只接受已登记的 harness |
| AC-AGT-14 | Claude SDK / Codex 假会话分别跑成功、修复、取消与失败路径 | Claude 经工具桥的 stdio 中继只暴露本回合的 Fireside 工具（修复回合不登记）、工具搜索关闭；Codex 经工具桥拿到本回合工具（thread 级 stdio MCP，令牌只在环境变量里；假 Codex 经中继真调到中立工具），通知流只消费一次；两者均在每次模型请求前检查取消，合并同一 loop 的用量，只写一条账本并保留失败路径转录 |
| AC-AGT-15 | Codex 假客户端 / 假 CLI：有密钥、无密钥两种启动；通知流出现命令执行条目、各种 MCP 调用条目（桥上 / 别的服务器 / 资源工具）；用户 MCP 里有 `fireside` | 有密钥：临时 `CODEX_HOME` + 密钥登录、不枚举用户 MCP；无密钥：用户 MCP 逐个停用，无法停用的名字拒绝运行；两者都带隔离覆盖与改写后的模型目录（按型号的工具字段全关），临时目录回合后删除；工具条目出现即中断并 `E_PROVIDER_REJECTED`，只放行本回合的桥上工具与不指定服务器或指向工具桥的资源工具；带工具时用户 MCP 有同名 `fireside` 拒绝运行，不带工具时照常停用 |
| AC-AGT-16 | 网关没有任何可用模型，Agent 选 `codex` / `claude_sdk`；Codex 假会话收到的 `output_schema` | `context_model` 不经网关给出窗口（没配模型 → 注册表窗口，目录认识 → 目录窗口），经网关的 harness 照旧报不可用；发出的 schema 每个对象 `additionalProperties: false` 且全部属性必填 |
| AC-AGT-17 | 工具桥：令牌对 / 错；`initialize`、`tools/list`、`prompts/list`、`resources/list`、`resources/templates/list`、`tools/call`（成功、参数错、未知工具）；经中继脚本往返 | 令牌错直接断开；协议版本按客户端所要协商；资源列表为空；只列本回合工具，调用经工具宿主执行，参数错与未知工具以 `isError` 结果交回（宿主的错误文字），宿主判定中止时回「本回合已中止」；令牌不进中继的命令行 |
| AC-AGT-18 | Kimi Code / OpenCode 假代理（`fake_acp_agent.py`，像真代理那样启动中继调用工具）：成功、修复、两次不合规、内置工具冒出、取消、指定 / 未知 / 外家模型 | Kimi：临时家目录的 `SYSTEM.md` 与只含模型段的 `config.toml`、凭据是指回用户目录的链接、用量取自 `wire.jsonl`、临时目录回合后删除；OpenCode：内存数据库、去掉用户的 `OPENCODE_*` / `XDG_*`、全部拒绝只放行工具桥、密钥只在环境变量里、等到工具登记好才发提示词、费用取自 `usage_update`；两者：修复在同一会话、不合规两次 `E_MODEL_OUTPUT_INVALID`、冒出内置工具即 `E_PROVIDER_REJECTED`、取消发 `session/cancel` 且账本记 `cancelled`、每次一条账本 |
| AC-AGT-19 | OpenCode 默认模型不在临时实例的目录里；探测 | 等代理推送新选项后再切过去；默认等不到 → 用会话当前值，指定的等不到 → `E_VALIDATION`；探测：版本 < 2 不能跑，一把密钥都没有不能跑，默认要的登录带不进来时提醒在 Agent 设置里指定 |
| AC-AGT-20 | Codex 计量：一次工具往返的两次累计用量推送（第二次带缓存命中）、同一值重复推送、改道、目录不认识的模型、非 `openai` 提供方、读不出 thread | 输入 / 输出取累计值（缓存与推理不重复计），模型响应数按累计值增长计；账本记 Codex 实际用的模型，按目录价格估算费用（缓存命中按缓存读取价）；改道后按新模型，目录不认识或提供方不是 `openai` → `cost_unknown`；读不出 thread 按指定的模型记 |

工具层（工具宿主、两种传输、引擎适配与失败语义）的跨引擎验收见 [22](22-tool-layer.md) §7 的 AC-TOOL-01 ～ 13：五个引擎跑同一份目录与同一组调用，模型可见的结果文本与调用记录逐项相同（`fireside-agents/tests/test_tool_conformance.py`）。
