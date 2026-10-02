# 20 · agents —— Agent 实例、工具与内心独白

| | |
|---|---|
| **包名** | `fireside-agents` / `fireside_agents` |
| **一句话** | 每个 Agent（角色席位、导演、旁白、总结、方向助手、驱动席自动驾驶）都是一个**实例**：持久化的档案（世界观、口吻、工具、内心独白策略）+ 每回合按档案现场组装的 pydantic-ai `Agent`；内心独白是一个工具，另起一次模型调用 |
| **允许依赖** | `kernel`、`llm`（`Gateway.model()` 提供计量过的 pydantic-ai `Model`）、第三方 `pydantic-ai-slim` 的核心（`pydantic_ai`；**不含** `pydantic_ai.models.anthropic/openai` 与 `pydantic_ai.providers`，那是 `llm` 的事） |
| **被依赖** | `rehearsal`（把实例的输出改写成领域对象并落事件）、`server`（档案的 REST、调试调用） |
| **守护的不变式** | INV-1（工具只能经 `SeatLens` 读席位可见的东西；独白事件的受众只有本席位）、INV-2（**运行时实例无状态**：状态只在档案表与事件日志里，每回合重建）、INV-9（每次模型请求带 `run_id` 记账） |
| **验收** | AC-AGT-01 ～ AC-AGT-08（§7） |

## 1. 为什么要有这一层

`rehearsal/agents/llm_agents.py` 原来是"拼一段提示词 → `gateway.call()` → 解析"的无状态函数。它解决不了三件事：

1. **不同的 Agent 发展不同的故事**：张三与周衡应该有各自的世界观、口吻、可用工具；导演与旁白也应该能单独调。那需要一份**按实例持久化**的配置，而不是写死在提示词里。
2. **内心独白不能靠模型的 thinking**：thinking 是模型的真实推理，可能带着作者视角、带着"我在扮演"的元认知、带着本不该知道的东西。独白必须是**角色的**声音，与 thinking 无关。所以独白是一个**工具**：角色实例在回合中调用 `inner_monologue(about=…)`，工具另起一次模型调用，只用角色可见的上下文生成一段独白，返回给实例，同时作为一条只有本席位能看见的事件落库。
3. **开发时能看清、能单独调用**：每一次实例调用（哪些工具、什么参数、产生了什么独白、花了多少 token）都要有记录；也要能在不推演的情况下对某个席位"试调用"一次。

## 2. 领域模型

```python
AgentRole = Literal["actor", "director", "narrator", "summarizer", "direction_assistant", "driver"]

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
    role: AgentRole
    seat_id: SeatId | None                 # role=actor 时必填；其余角色为 None（每剧本一个）
    worldview: str = ""                    # 这个实例看世界的方式（"人都是为利而来"）；进 system 指令
    style: str = ""                        # 口吻 / 文风
    instructions: str = ""                 # 作者对这个实例的额外要求
    tools: tuple[str, ...] = ()            # 启用的工具名，见 §4；空 = 按角色缺省
    monologue: MonologuePolicy = MonologuePolicy()
    max_tool_calls: int = 4                # 每回合工具调用上限（防循环）
    version: int = 1                       # 每次修改 +1；写进 trace，便于对照
    created_at: datetime; updated_at: datetime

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

**档案缺省**：没有持久化档案的席位 / 角色用 `default_profile(role, seat)`（`persisted=false`），行为与持久化的缺省档案完全相同。作者第一次修改时才写库。

**档案与分支**：档案是**剧本级**配置，不随分支变化（与权限矩阵同级）。"这个角色在这条线上经历了什么、想过什么"不在档案里——在事件日志里（§5），因此分支、回滚天然正确。

## 3. 运行时：实例 = 档案 + 现场组装的 pydantic-ai Agent

```
AgentHost(gateway, profiles: ProfileSource, traces: TraceSink, config)
  .actor(seat_id, channel_id)       → ActorInstance
  .director(channel_id)             → DirectorInstance
  .narrator(channel_id) / .summarizer(...) / .direction_assistant(...) / .driver(...)

AgentInstance                         # 一次性对象：每次调用前由 host 按档案构造，调用后丢弃（INV-2）
  profile: AgentProfile
  run(purpose, prompt, *, output_type, deps, ctx) → (output, AgentTrace)
      1. model = gateway.model(purpose, ctx, output_model=output_type)    # 计量、限流、重试、记账都在这里
      2. agent = pydantic_ai.Agent(model, output_type=…, instructions=…, tools=按档案选出的工具,
                                   model_settings={"thinking": False, ...}, retries=…)
      3. agent.run_sync(prompt, deps=deps, usage_limits=UsageLimits(tool_calls_limit=profile.max_tool_calls))
      4. 收集 tool 调用 / 独白 / 用量 → AgentTrace → traces.record(trace)（独立短写事务，失败只记日志）
```

- **thinking 一律关闭**（`model_settings["thinking"] = False`）。模型若仍返回 `ThinkingPart`，trace 里丢弃，不写入任何事件或上下文。
- **工具调用上限**：`UsageLimits(tool_calls_limit=max_tool_calls)`；超限时实例被要求直接给出结果（`end_strategy="early"`），不报错。
- **取消**：`CallContext.cancel_check` 在每次模型请求前、每次工具执行前被调用（`RunCancelledError` 原样上抛）。
- **一次回合 = 一次 `run_sync`**，可能包含多次模型请求（工具循环）；每次请求单独记账（`purpose` 不变，账本里 `requests` 可数）。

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

## 4. 工具

### 4.1 `SeatLens`（角色视角的读端口；`rehearsal` 用 `repos` 的只读查询实现（不开事务））

```python
class SeatLens(Protocol):
    seat_id: str; entity_id: str; name: str
    def recall(self, query: str, limit: int = 6) -> list[str]: ...        # 本席位可见事件中按词法相关度检索（经 channel.visible_events）
    def known_about(self, name: str, limit: int = 8) -> list[str]: ...    # 本角色知晓的、提到该名字的设定（经 world.facts_known）
    def surroundings(self) -> str: ...                                    # 场次、在场者（在场名单本就是公开信息）
    def recent_inner(self, limit: int = 3) -> list[str]: ...              # 本角色在这条线上最近的内心独白
```

实现只允许调用 `visible_events(seat_id, lineage, upto)` 与 `facts_known_on_lineage(…, entity_id)`——与 hydration 同一个入口，所以"工具查出来的"⊆"hydration 能看见的"。

### 4.2 `inner_monologue(about: str) -> str`

```
InnerVoice.speak(profile, seat_context_text, about, moment) → str
  purpose = "inner_monologue"（缺省 cheap 档，可被 channel tier_overrides 覆盖）
  输入：角色档案 + 档案世界观 / 口吻 + hydrate 出的角色上下文（与本回合相同）+ about + 此刻局面
  不输入：实例本回合的消息历史、模型的 thinking、导演指令原文（导演指令已经在角色可见事件里，按可见性来）
  输出：InnerMonologueOut(text)，截到 max_chars
```

- 工具返回独白文本给实例；同时把文本放进本回合的 `inner_monologues` 列表。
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

## 5. 内心独白在事件日志里

- 新事件 kind：`inner_monologue`；允许的 `(kind, scope, author)`：`(inner_monologue, main|private, seat)`。
- 受众规则：`audience(inner_monologue) = (author_seat_id,)`——驱动席也不在受众里；作者视图看全部（作者不是席位）。
- **memory**：`inner_monologue` 事件不进段（不参与按段共享的蒸馏，D-017 不受影响），单独成为 `HydratedContext.inner_thoughts`（本角色最近 N 条，按血统顺序，原文），渲染为"【我心里想过】"。于是"实例发展出自己的故事"：下一回合、下一幕，它记得自己想过什么；换一条分支，就只记得那条线上想过的。
- **总结**：总结阶段的事件输入排除 `inner_monologue`（念头不是世界里发生的事，不产生设定候选）。
- **导出**：剧本导出的正文层不含独白；`include_author_notes=true` 时放进作者备注层。
- **回滚 / 重做**：独白事件带 `run_id`，与其他事件一起被回滚删除（既有机制，不加代码）。

## 6. 持久化与接口

- 表：`agent_profiles`（结构与元数据类）、`agent_traces`（缓存与支撑类，`llm.keep_traces` 控制是否保存 `messages_json`，缺省保存；`fireside db prune-traces --days N` 清理）。
- REST（作者权限）：
  - `GET  /channels/{cid}/agents` → 每个角色 / 席位的有效档案（`persisted` 标明是否已写库）
  - `PUT  /channels/{cid}/agents` → upsert 一份档案（`{role, seat_id?, worldview, style, instructions, tools, monologue, max_tool_calls}`）
  - `DELETE /channels/{cid}/agents/{profile_id}` → 回到缺省
  - `POST /channels/{cid}/agents/invoke` → **试调用**：`{seat_id, act_id?}` 在当前草稿（或指定幕）上让该席位的 actor 实例跑一回合，**不落事件**，只写 trace，返回输出、独白与 trace
  - `GET  /channels/{cid}/agent-traces?run_id=&act_id=&seat_id=&limit=` / `GET /agent-traces/{id}`
- CLI：`fireside agents list <channel_id>`、`fireside agents invoke <channel_id> --seat <seat_id>`、`fireside agents traces <channel_id> [--run …]`。

## 7. 验收

| 编号 | 场景 | 断言 |
|---|---|---|
| AC-AGT-01 | 离线模型跑一幕，actor 档案 `monologue=on_demand` | 每个 agent 回合先产生一条 `inner_monologue` 事件，受众 = 仅作者席位 |
| AC-AGT-02 | 同上，另一席位 hydrate | 其上下文文本不含任何他人独白（INV-1） |
| AC-AGT-03 | 下一回合同席位 hydrate | `inner_thoughts` 含上一条独白；切到另一分支则不含 |
| AC-AGT-04 | run 回滚 | 独白事件与其他事件一同消失；trace 保留 |
| AC-AGT-05 | 任意实例调用 | 发给模型的 `model_settings.thinking is False`；返回的 ThinkingPart 不进事件 |
| AC-AGT-06 | 档案设置 `tools=["search_facts"]` 于 actor | `E_VALIDATION`（角色视角与作者视角工具不相交） |
| AC-AGT-07 | 试调用 | 不新增事件；新增一条 trace，含工具调用与独白 |
| AC-AGT-08 | 档案 `monologue=every_turn` 且模型不支持工具 | 仍然产生独白（系统先想），实例照常出手 |
