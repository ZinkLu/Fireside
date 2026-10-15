# 02 · fireside-llm（模型网关）

## 1. 职责与边界

**职责**：系统中**唯一**一条通往语言模型的路。它负责：
1. 提供方适配（Anthropic / OpenAI / OpenAI 兼容本地端点 / 离线测试模型）；
2. 模型注册表与可用性探测；
3. 路由（用途 → 档位 → 模型，含 channel 级覆盖与命门幕提升）；
4. 受限（结构化）输出、超时、重试、并发限制、取消传播；
5. **账本**：每一次调用必记一条 `UsageRecord`（INV-9）；
6. 报价（Quote）；
7. 密钥管理与日志脱敏；
8. 嵌入与嵌入缓存；
9. 每请求调用计数器（`X-LLM-Calls`），让"0 次调用"可被测试断言。

**边界**：
- 网关**不知道提示词的业务含义**。调用方（rehearsal / memory / curation / import / export）自己组装消息与输出 schema；网关只关心"用哪个模型、花了多少、输出合不合 schema"。
- 网关**不做业务决策**：归属层判定、可见性过滤、导出结构都不经过它（INV-5、INV-1 的零 LLM 路径由此可验证）。
- 只有 `fireside_llm` 与 `fireside_mediagen` 可以 import 提供方 SDK（`10-backend/00-monorepo.md §2` 合同 `only-gateways-talk-to-providers`，V-9a）。图像 / 音频生成不经本包，走 `18-mediagen.md`；但**账本是同一张**：`mediagen` 通过本包的 `UsageRepository` 写入，`UsageLedger.aggregate` 对两者一视同仁。
- 依赖：`fireside_kernel`；持久化通过端口 `UsageRepository` / `EmbeddingCacheRepository`（`14-store.md` 实现）。
- 对 `mediagen` 公开复用的原语：`UsageRecord` / `UsageRepository` / `UsageLedger`、`SecretsStore` / `mask()`、`Availability`、`retry_schedule` / `ProviderLimiter`、`llm_call_count`。

## 2. 领域模型

在 `03-domain-model.md §9` 基础上展开：

```python
class Purpose(StrEnum):
    actor_turn = "actor_turn"; director_instruct = "director_instruct"; narrator = "narrator"
    summary = "summary"; distill = "distill"; monologue = "monologue"
    classify_action = "classify_action"; classify_ooc = "classify_ooc"; conflict_semantic = "conflict_semantic"
    direction_suggest = "direction_suggest"; driver_autopilot = "driver_autopilot"; render_prose = "render_prose"
    embed = "embed"; rulebook_extract = "rulebook_extract"; script_import = "script_import"
    fold_rewrite = "fold_rewrite"          # insight.fold 第三步：断言改写为条件句（P2）
    media_prompt = "media_prompt"          # media：把设定组装的描述改写为图像 / 音乐描述（可选，缺省关）
    image_generate = "image_generate"      # 仅由 mediagen 写账本使用；本包 Gateway 不接受
    audio_generate = "audio_generate"      # 同上

class Tier(StrEnum): strong = "strong"; standard = "standard"; cheap = "cheap"; local = "local"

@dataclass(frozen=True)
class ModelSpec:
    id: str                      # "anthropic:claude-…" 形如 provider:model
    provider: str                # anthropic | openai | openai_compatible:<name> | test
    tier: Tier
    context_window: int
    price_in: UsdMicros          # 每 1M 输入 token
    price_out: UsdMicros         # 每 1M 输出 token
    capabilities: frozenset[str] # {"json_schema", "tools", "streaming", "embeddings", "vision"}
    max_output_tokens: int

@dataclass(frozen=True)
class CallContext:
    channel_id: ChannelId | None = None; branch_id: BranchId | None = None
    act_id: ActId | None = None;        run_id: RunId | None = None;  seat_id: SeatId | None = None
    is_key_act: bool = False
    model_override: str | None = None  # Agent 选的模型（模板 ⊕ 档案，D-057）；None = 按用途落到缺省槽位

@dataclass(frozen=True)
class Message: role: Literal["system", "user", "assistant"]; content: str

@dataclass(frozen=True)
class Usage: tokens_in: int; tokens_out: int; cost_usd_micros: UsdMicros; model: str; latency_ms: int

@dataclass(frozen=True)
class UsageRecord(Usage):        # 03-domain-model.md §9；文本、嵌入、图像、音频共用
    id: UsageId; ts: datetime; purpose: Purpose; provider: str
    outcome: Literal["ok", "repaired", "failed", "cancelled"]
    modality: Literal["text", "embedding", "image", "audio"] = "text"
    units: int = 0; unit_kind: Literal["tokens", "image", "second", "character", "request"] = "tokens"
    cost_unknown: bool = False
    world_id: WorldId | None = None
    channel_id: ChannelId | None; branch_id: BranchId | None; act_id: ActId | None
    run_id: RunId | None; seat_id: SeatId | None; job_id: str | None; trace_id: str | None
    # job_id 归因导入 / 导出 / 自动推进 / 素材生成作业（exp_ / imp_ / gen_）

class ModelDefaults(BaseModel):  # 设置页的缺省模型（settings 表 model_defaults）；空串 = 自动
    default: str = ""; cheap: str = ""; embed: str = ""

@dataclass(frozen=True)
class RoutingPolicy:             # §4.3（D-057）：不再有档位表
    defaults: ModelDefaults
    force_model: str | None      # llm.model / FIRESIDE_MODEL（test 模式 = test:default）

@dataclass(frozen=True)
class QuotePlan:                 # 调用方（rehearsal）描述"打算调几次什么"
    items: tuple[QuoteItem, ...]; parallel_factor: int = 1
@dataclass(frozen=True)
class QuoteItem: purpose: Purpose; count: int; est_tokens_in: int | None = None; is_key_act: bool = False
                 model: str | None = None   # Agent 选的模型；None = 缺省槽位

@dataclass(frozen=True)
class QuoteLine:                 # 字段名与 01-rest-api.md §13 一致
    purpose: Purpose; model: str; count: int
    est_tokens_in: int; est_tokens_out: int; est_usd_micros: UsdMicros

@dataclass(frozen=True)
class Quote:                     # 03-domain-model.md §9 / 01-rest-api.md §13
    calls: tuple[QuoteLine, ...]; total_usd_micros: UsdMicros
    basis: Literal["history", "default"]; parallel_factor: int
```

`UsageAggregate { calls, tokens_in, tokens_out, cost_usd_micros, by_purpose: [{purpose, calls, cost}] }`。

## 3. 端口

### 3.1 依赖（需要注入）

```python
class UsageRepository(Protocol):                       # store 实现
    def add(self, rec: UsageRecord) -> None: ...
    def aggregate(self, *, channel_id=None, branch_id=None, act_id=None, run_id=None,
                  since: datetime | None = None, until: datetime | None = None) -> UsageAggregate: ...
    def recent_by_purpose(self, purpose: Purpose, channel_id: ChannelId | None, limit: int) -> list[UsageRecord]: ...

class EmbeddingCacheRepository(Protocol):              # store 实现；键 (text_hash, model)
    def get_many(self, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], list[float]]: ...
    def put_many(self, items: Sequence[tuple[str, str, list[float]]]) -> None: ...

class ProviderAdapter(Protocol):                       # 本包内四个实现，对外不可见
    name: str
    async def complete(self, req: CompletionRequest) -> CompletionResult: ...
    def stream(self, req: CompletionRequest) -> AsyncIterator[Delta]: ...
    async def embed(self, model: str, texts: Sequence[str]) -> list[list[float]]: ...
    async def ping(self) -> Availability: ...           # {ok, latency_ms, detail}
    async def list_models(self) -> list[ModelSpec]: ... # 本地端点用它发现模型
```

还依赖 kernel 的 `Clock`、`EventCollector`（发布 `UsageRecorded`）、`Redactor`。

### 3.2 提供（其他包使用）

```python
class Gateway(Protocol):
    async def call(self, purpose: Purpose, messages: Sequence[Message], *, ctx: CallContext,
                   output_schema: type[BaseModel] | None = None, max_tokens: int | None = None,
                   temperature: float | None = None, timeout_s: float | None = None,
                   on_output: Callable[[str], None] | None = None) -> tuple[Any, Usage]: ...
    #   output_schema 给出时返回 (schema 实例, usage)；否则返回 (str, usage)
    #   on_output（D-070）：传了就以流式请求模型，每变一次收到当前响应的累计输出（文本，或结构化输出的原始 JSON），
    #   只观察；与内置 loop 共用 fireside_llm.streaming.forward_output。返回值与计量不变。
    async def embed(self, texts: Sequence[str], *, ctx: CallContext) -> list[list[float]]: ...
    def resolve_model(self, purpose: Purpose, ctx: CallContext) -> ModelSpec: ...
    def estimate_tokens(self, text: str, model: str) -> int: ...                # 供 memory 做预算

class UsageLedger(Protocol):
    def aggregate(...) -> UsageAggregate: ...          # 透传 repository，供 server /usage、/channels/{id}/usage

class QuoteEstimator(Protocol):
    def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote: ...

class ModelCatalog(Protocol):
    def list(self) -> list[tuple[ModelSpec, Availability]]: ...
    async def refresh_availability(self) -> None: ...

class ProviderSettingsService(Protocol):               # server /settings/providers 用
    def get_masked(self) -> ProvidersView: ...
    def put(self, cfg: ProvidersConfig) -> None: ...   # 写 config（端点）与 secrets（key）
    async def test(self, provider: str) -> Availability: ...

llm_call_count: ContextVar[int]                       # server 中间件重置并写入 X-LLM-Calls
```

## 4. 内部结构与算法

```
fireside_llm/
├── purposes.py        Purpose、Tier
├── models/
│   ├── spec.py        ModelSpec、Availability
│   ├── catalog.py     models.dev 资料 + 精选目录（JSON 数据文件）+ 用户覆盖 + 本地发现
│   ├── models_dev.py  models.dev 解析、精简快照 / 缓存、手动拉取、兼容服务匹配
│   └── tokens.py      估算 token（provider tokenizer 可用则用，否则 chars/2.5 CJK 经验值）
├── routing.py         RoutingPolicy、缺省表、resolve()
├── gateway.py         Gateway 实现：管线（§4.4）
├── structured.py      JSON schema 生成、校验、修复提示
├── retry.py           指数退避、可重试判定
├── limiter.py         每提供方 asyncio.Semaphore（缺省 4）
├── ledger.py          UsageLedger、记账（含失败）
├── quote.py           QuoteEstimator
├── secrets.py         SecretsStore（YAML 0600 / env；keyring 待实现）、mask()
├── counters.py        llm_call_count contextvar
├── embedding.py       批量嵌入 + 缓存
└── _providers/        anthropic.py  openai.py  openai_compatible.py  test.py  （下划线：包外不可 import）
```

### 4.1 提供方适配器

| 适配器 | 说明 |
|---|---|
| `anthropic` | Messages API；结构化输出用 tool-use 强制 schema（或原生 JSON schema 能力）；`ping` = 最小 `count_tokens` 或 1-token 调用 |
| `openai` | Chat Completions / Responses；`response_format: json_schema` |
| `openai_compatible` | 任意 `base_url`（Ollama `/v1`、LM Studio、vLLM、llama.cpp server）；`list_models` 发现模型并登记为 `tier=local`、`price=0`；无 JSON schema 能力时用"提示词 + 后校验 + 修复"路径 |
| `test` | 离线、确定性：见 §4.8 |

适配器由 `gateway.py` 的 registry 构造，默认发现 `fireside.providers` entry point；入口是 `ProviderPlugin` 实例或返回该实例的无参工厂，入口名与 `plugin.name` 必须相同。插件提供 `adapter_factory(ProviderContext)` 和 `model_factory(context, spec, metering)`，模型仍经统一 Gateway 调用与记账。`requires_key=false` 支持不需密钥的本地提供方；内建名称、冒号名称或重复插件拒绝，加载失败仅记录日志。`llm.load_entry_points=false` 可关闭发现。OpenAI-compatible 端点可通过 YAML / 设置接入。离线插件回归覆盖真实网关调用和账本；第三方 entry point 插件尚未实测。


DeepSeek 的兼容端点支持工具结构化输出（模型能力配置 `tools`，无需打开 `json_schema`）。显式设置 `https://api.deepseek.com/beta` 时，按[官方严格工具模式](https://api-docs.deepseek.com/guides/tool_calls/)将所有普通工具及输出工具设为 strict，封闭对象并要求全部字段。Beta 请求展开可解析的本地 schema 引用，保留可空字段、联合类型及引用处约束；递归引用、动态键映射及不能保真转换的结构在 HTTP 前明确拒绝。服务不支持的字符串/数组长度限制写入描述，原 Pydantic 校验仍执行；展开后的工具 schema 纳入窗口检查。普通 DeepSeek 地址及其他提供方保持原协议，系统不会自动切换到 Beta。真实单次 TurnOutput 输出及账本已验证；完整长程效果见[验收记录](../40-delivery/06-implementation-audit.md)。

#### 4.1b 补全走 pydantic-ai（D-053）

文本补全统一经 `pydantic-ai-slim`；httpx 适配器保留 `ping` / `list_models` / `embed`。现行入口为异步 `Gateway.call` 与 `Gateway.metered`，没有 `Gateway.model()` 或同步 `run_sync` 接口。以下是调用关系示意：

```text
_pai_models.build_model(spec, endpoint, key)  # 本包内构造提供方模型
  anthropic / openai / openai_compatible → 对应 pydantic-ai Model
  test → FunctionModel（离线脚本生成器）

async with gateway.metered(purpose, ctx, output_model=Schema) as m:
  agent = Agent(m.model, output_type=m.output_spec(Schema), ...)
  result = await agent.run(prompt, message_history=history, model_settings=m.settings)
# Metering.finish 在会话退出时写一条 UsageRecord：聚合工具循环、修复及重试可获得的用量，成败都记。

await gateway.call(purpose, messages, ctx=ctx, output_schema=Schema)
  # 内部使用上述 metered + Agent.run，供无工具的一次逻辑调用。
```

每次提供方请求仍执行限流、重试和取消检查，但账本粒度是逻辑调用，不是每个请求一行。`AgentTrace.requests` 记录模型响应数；内心独白另开逻辑调用、单独记账。工具能力存在时用 ToolOutput，否则用 PromptedOutput；校验失败修复一次后仍不合格则 `E_MODEL_OUTPUT_INVALID`。

`pydantic_ai.models.anthropic/openai` 与 `pydantic_ai.providers` 只允许在 `fireside_llm` 内 import（`only-gateways-talk-to-providers` 合同扩展）；`pydantic_ai` 的核心（`Agent`、`RunContext`、`Tool`、消息类型）允许 `fireside_agents` 使用。

### 4.2 模型目录

- **事实来源 models.dev**（[models.dev](https://models.dev)，开源模型资料库）：价格（USD / 每 1M token → 微单位）、上下文与输出上限（有单独输入上限时窗口取 `min(context, input + output)`）、能力（`tool_call → tools`、`structured_output → json_schema`、图片输入 → `vision`、`reasoning`；嵌入模型只有 `embeddings`）以及显示名、发布日期、知识截止、缓存价、状态（`ModelSpec.info: ModelInfo`，只供展示）。只收只产出文字的对话 / 嵌入模型；画图、语音、重排模型不进文字目录。
  - 随发行版附精简快照 `models/models_dev.json`（内建两家 + 常被当兼容服务接入的云端提供方，见 `SNAPSHOT_PROVIDERS`），离线可用；发版前用 `scripts/update_models_snapshot.sh` 重新生成并审阅差异。
  - 外部运行引擎自己解析的命名空间（`ModelCatalog.allow_external`：`kimi:` / `opencode:`）按网关调不了的模型临时登记（窗口取引擎登记的值、价格未知）；登记时给了 models.dev 来源的，那里认得的文字模型改用 models.dev 的价格、窗口与资料，供引擎估算费用。
  - 设置页"从 models.dev 更新"（`POST /settings/model-catalog/refresh`）是**唯一联网取资料的时机**：一次公开 GET `llm.models_dev.url`，不带任何用户数据；全量精简后写 `$FIRESIDE_HOME/cache/models-dev.json`（`llm.models_dev.cache_path` 可改）。启动时只读本地缓存，比快照新才用。拉取 / 解析失败 → `503 E_PROVIDER_UNAVAILABLE`（`reason=unreachable|invalid_data`），目录保持不变。
- 分层（后者压前者）：① models.dev 里内建提供方（anthropic / openai）的全部文字模型，档位 `standard`、`auto=false`；② 精选 `catalog.json`：只定档位并把条目纳入自动挑选（`auto=true`，按文件顺序）；models.dev 没有的条目用文件里写的事实兜底（测试守护每个精选条目都在快照里）；③ 用户覆盖 `config.yaml` 的 `llm.models` 映射（键为模型 id）可改价格 / 档位 / 上下文窗口，可新增条目；给了档位即纳入自动挑选。**价格与模型 id 随快照与精选目录更新；文档不写具体数字。**
- 本地发现：启动与 `refresh_availability()` 时对每个已配置的 `openai_compatible` 端点 `list_models`，合并进目录。端点地址的主机与 models.dev 某个提供方的 `api` 主机相同（其次端点名与提供方 id 相同）且 models.dev 认识该模型时，补上价格、上下文 / 输出上限与资料，`local=false`、档位由 `local` 改为 `standard`；端点配置里显式写的上限优先，能力（输出模式）仍按端点配置与 `llm.models`。本机 / 内网 / 单段主机名地址不匹配，按本地免费处理。手动更新后已发现的模型重新匹配。
- 可用性：`Availability{ok, latency_ms, detail, checked_at}`；无 key → `ok=False, detail="missing_key"`；端点离线 → `detail="unreachable"`。缓存 60 秒；`/models` 与 `/doctor` 读取。

### 4.3 选模型（D-057）

llm 层只管"连得上"：提供方、端点、密钥、限流与重试。**用哪个模型不在 YAML 里配**，由两处决定：

- **Agent**（20-agents.md §4.8）：全局角色模板选模型（可另选命门幕模型），每部剧本的 Agent 档案可再覆盖。
  实例调用时把有效模型放进 `ctx.model_override`。
- **缺省模型**（设置页，settings 表 `model_defaults`）：三个槽位 `default` / `cheap` / `embed`，
  给没有 Agent 指定模型的调用（系统任务：提炼、分类、冲突判定、导入抽取、导出润色……）。
  空槽位 = 自动：从有密钥的提供方里按目录分档挑一个（`cheap` 空而 `default` 有值时，轻活也用 `default`）。
  自动挑选只看 `auto=true` 的条目（精选目录、本地发现、配置给了档位的）；models.dev 补齐的其余模型与目录外临时登记的模型要点名才用。

用途 → 槽位是固定表（`purposes.slot_for`）：`distill / monologue / inner_monologue / classify_action /
classify_ooc / script_split / media_prompt` 走 `cheap`，`embed` 走 `embed`，其余走 `default`。

```
resolve(purpose, ctx):
  1. 若 ctx.model_override（Agent 选的模型）        → spec(override)
  2. 若 强制模型（llm.model / FIRESIDE_MODEL；test 模式） → spec(forced)
  3. slot = slot_for(purpose)；若设置页配了该槽位      → spec(slot model)
  4. 自动：目录里有密钥的提供方，按分档挑第一个可用的
  5. 无可用 → raise E_PROVIDER_UNAVAILABLE(details={provider, model, reason})
```

目录（§4.2）外的模型 id：提供方是 `anthropic` / `openai` 时直接可用（临时登记，价格未知、按缺省窗口与能力），
所以用户可以选任意新模型；OpenAI 兼容端点的模型仍由发现机制登记。

已取消（D-057 之前的设计）：按用途的档位表 `purpose_tier`、档位到模型的 `tier_model`、命门幕自动提升
`key_act_upgrade`、`prefer_local`、回退链 `fallbacks`、剧本级 `tier_overrides` 与席位级 `model_tier_override`。
命门幕换模型改为角色模板 / 档案上的 `key_act_model`。

单元测试 `T-LLM-10`：Agent 选的模型 > 强制模型 > 缺省槽位；轻活落到 `cheap`；只配 `default` 时轻活也用它；
什么都没配且没有钥匙 → `E_PROVIDER_UNAVAILABLE(no_default_model)`。

### 4.4 调用管线（`Gateway.call`）

```
call(purpose, messages, ctx, output_schema?, ...):
  a. llm_call_count += 1                                   # 无论成败都计数
  b. spec = resolve(purpose, ctx)
  c. est_in = estimate_tokens(messages, spec.id)
     若 est_in + (max_tokens or spec.max_output_tokens) > spec.context_window
        → raise E_VALIDATION(details={reason: "context_overflow", est_in, window})   # 预算是 memory 的责任，网关只兜底
  d. req = CompletionRequest(model, messages, schema=json_schema(output_schema)?, max_tokens, temperature, timeout)
  e. async with limiter(spec.provider):                     # 每提供方并发上限，缺省 4
       for attempt in retry_schedule():                    # ≤ 3 次重试；见 §4.5
         t0 = clock.now()
         try:    res = await wait_for(adapter.complete(req), timeout)
         except Transient as e: 记 attempt 日志; continue
         except ProviderRejected as e: usage=partial → record(outcome=failed); raise E_PROVIDER_REJECTED
  f. 若 output_schema:
       parsed = validate(res.text, output_schema)
       若失败: repair_req = req + [assistant: res.text, user: REPAIR_PROMPT(errors)]
               res2 = await adapter.complete(repair_req)   # 一次，同样计入用量
               parsed = validate(res2.text) 或 raise E_MODEL_OUTPUT_INVALID(details={errors, purpose})
               outcome = "repaired"
  g. usage = Usage(tokens_in=Σ, tokens_out=Σ, cost=cost_from_tokens(...), model, latency)
     ledger.record(UsageRecord(..., purpose, ctx, outcome))     # 与调用同一事务边界之外：账本自己一条短事务
     collector.collect(UsageRecorded(...))
  h. return (parsed or res.text, usage)
```

要点：
- **无绕过路径**：`_providers` 只被 gateway 构造；`ledger.record` 在 `finally` 块内执行（失败、取消也记，`outcome` 区分）。
- 修复重试只有一次（AC-LLM-04）；部分结果**不**返回。
- `REPAIR_PROMPT` 固定模板：列出校验错误路径，要求"仅输出符合 schema 的 JSON"。
- 结构化输出 schema 由 pydantic 模型生成（`structured.py`），并对提供方能力降级：有 `json_schema` 能力 → 原生；否则 → 在 system 消息附 schema 文本 + 后校验。

### 4.5 重试与取消

| 错误类别 | 判定 | 处理 |
|---|---|---|
| Transient | 超时、连接错误、HTTP 408/409/425/429/5xx | 指数退避 1s / 2s / 4s ± 20% 抖动，最多 3 次重试；429 若带 `retry-after` 则遵守（上限 30s）|
| Rejected | HTTP 400（请求错误）/ 401 / 403 / 404（模型不存在）| 不重试；`E_PROVIDER_REJECTED(details={status, provider_message})` |
| Unavailable | 无 key / 端点不可达（连接被拒且 ping 失败）| `E_PROVIDER_UNAVAILABLE` |
| 取消 | `asyncio.CancelledError` | 中止 HTTP；记 `outcome=cancelled`（已知用量为 0 则记 0）；异常继续向上传播，由 rehearsal 做回滚 |

### 4.6 账本与聚合

- `UsageRecord` 每次调用一条，含 `outcome`；`cost` 对 test / local 模型为 0。
- 聚合按 `act_id` / `run_id` / `branch_id` / `channel_id` / `world_id` / `job_id` / 月（`since/until`）；`by_purpose` 分组；`by_modality` 分组（文本 / 嵌入 / 图像 / 音频），让"本月已花"能拆出素材生成那一份。素材生成记录没有 `channel_id`，因此顶栏"累计"（按 channel）不含它，全局设置"本月已花"含它。
- **守恒**：`Σ records where run_id = R` 必须等于 `Run.usage`（AC-REH-08，V-9b）——rehearsal 在 run 结束时从账本重算写回，而不是自己累加。
- `UsageRecorded` 事件 → server 节流后推送 `usage.updated`。

### 4.7 报价

```
quote(plan, ctx):
  basis = "history"
  for item in plan.items:
     spec = resolve(item.purpose, ctx with is_key_act=item.is_key_act)
     hist = repo.recent_by_purpose(item.purpose, ctx.channel_id, limit=20)       # 先本 channel
     若 len(hist) < 5: hist = repo.recent_by_purpose(item.purpose, None, 20)       # 再全局
     若 len(hist) >= 5:  avg_in, avg_out = 滑动平均（最近 20 条，剔除 outcome=failed）
     否则:               avg_in, avg_out = DEFAULTS[item.purpose]; basis = "default"
     est_in  = item.est_tokens_in or avg_in                                       # 调用方可给更准的上下文估计
     line = QuoteLine(purpose, spec.id, count, est_tokens_in=est_in, est_tokens_out=avg_out,
                      est_usd_micros = count * (cost_from_tokens(est_in, spec.price_in) + cost_from_tokens(avg_out, spec.price_out)))
  total = Σ line.usd × plan.parallel_factor
  return Quote(lines, total, basis, plan.parallel_factor)
```

`DEFAULTS` 表随发行版给出保守值（例如 actor_turn 4k/300、summary 8k/800、distill 3k/300），实施时由 bench 校准（Q-014 同类）。

### 4.8 离线测试提供方（`test`）

- 输出按 `purpose` 脚本化：`scripts/<purpose>.json` 给出若干候选输出；选择索引 = `sha256(messages 全文) % len`，因此**确定性**且与上下文相关（同输入同输出，INV-2 属性测试依赖）。
- 有 `output_schema` 时：脚本输出按 schema 校验；对未知 schema 用 schema 驱动的通用生成器产出合法占位值（字段名 + 类型）。
- 故障注入（通过 `CallContext` 无法传入，用 `TestProviderControl` 全局句柄，仅测试进程使用）：`fail_on_call(n)`、`fail_always()`、`latency_ms(x)`、`invalid_output_on_call(n)`（用于 AC-LLM-04）。
- **断言零调用模式** `forbid_all_calls()`：任何调用立即抛 `AssertionError("LLM call forbidden in this test")`——V-5b、AC-CUR-01、AC-INS-03、AC-EXP-05 用它。
- 用量：token 用字符估算，`cost = 0`；账本照常记录（AC-LLM-03）。
- 通过 `FIRESIDE_MODEL=test`（或 `llm.model: test`）启用：强制所有调用走 `test:default`（Agent 选的非 test 模型也让位）。
- **回放模式**（仅 demo 进程，`16-cli-and-samples.md §4.5`）：`TestProviderControl.load_replay(path)` / 配置 `llm.test.replay_path` 加载 `PrerecordedRun`；输出按 `(purpose, ctx.seat_id, 该 run 内序号)` 查表，找不到键时回退到哈希脚本。回放模式不参与任何 INV 测试。

### 4.9 密钥管理

- 存储：`$FIRESIDE_HOME/secrets.yaml`，YAML 形如 `providers: {anthropic: "sk-…"}`；创建时 `chmod 0600`；读取时若权限过宽 → 警告并自动收紧。
- OS keyring 是可选后端目标，目前没有实现或有效的 `secrets.backend` 配置；当前使用 YAML 与环境变量。
- 环境变量优先：`ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`FIRESIDE_PROVIDER_<NAME>_KEY`。
- `mask(key) = key[:3] + "····" + key[-4:]`（长度 < 8 全掩）。`GET /settings/providers` 只回 `{name, base_url, key_masked, has_key, availability}`。
- 设置页修改的内建、compatible 或 plugin 端点原子持久化到 `$FIRESIDE_HOME/provider-settings.yaml`，文本与媒体配置分开保存；重启加载，环境变量/显式覆盖仍优先。明文密钥只进入 `secrets.yaml`，不写端点文件。`providers.plugins.<name>.base_url` 由插件上下文读取。
- 每次加载密钥即 `Redactor.register(value)`，日志与错误 details 中不会出现明文（AC-LLM-07）。
- `E_PROVIDER_REJECTED` 的 `provider_message` 经脱敏后再放入 details。

**业务归因已贯通**：行动分类、桌外分类、折叠改写、语义冲突与定稿预热均显式传递 `ModelAttribution` / `CallContext`，网关不从正文猜测业务 ID。`backend/tests/test_model_attribution.py` 覆盖真实 SQLite 账本归因与完整聚合；自动推进在生成方向前检查预算，并计入关联任务的成功、失败调用。估价仍不等于提供方实付硬上限。

### 4.10 嵌入

`embed(texts, ctx)`：`hash = sha256(text)`，先 `cache.get_many([(hash, model)])`，未命中的批量（≤ 64/批）调 `adapter.embed`，`put_many`，账本记 `purpose=embed`。缓存键不含 act_id（嵌入与幕无关，INV-7 允许永不失效）。

## 5. 关键流程

### 5.1 一次结构化调用

```mermaid
sequenceDiagram
  participant R as rehearsal
  participant G as Gateway
  participant RT as routing
  participant L as limiter/retry
  participant P as ProviderAdapter
  participant S as structured
  participant LG as ledger
  R->>G: call(summary, msgs, ctx, output_schema=Summary)
  G->>G: llm_call_count += 1
  G->>RT: resolve(summary, ctx)
  RT-->>G: ModelSpec(strong)
  G->>L: acquire(provider) / retry loop
  L->>P: complete(req)
  P-->>L: text, usage
  G->>S: validate(text, Summary)
  alt 校验失败
    G->>P: complete(repair_req)
    G->>S: validate → ok | E_MODEL_OUTPUT_INVALID
  end
  G->>LG: record(UsageRecord outcome=ok|repaired|failed)
  G-->>R: (Summary, Usage)
```

### 5.2 报价与可用性

```mermaid
flowchart LR
  A[rehearsal 组 QuotePlan] --> B[quote: 逐项 resolve 模型]
  B --> C{历史 ≥ 5?}
  C -- 是 --> D[滑动平均 tokens]
  C -- 否 --> E[缺省表]
  D & E --> F[× 单价 × count]
  F --> G[Σ × parallel_factor → Quote]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 无任何 key 且无本地端点 | `resolve` 抛 `E_PROVIDER_UNAVAILABLE`；`/doctor` 提示"用 test 模型或接本地模型" |
| 本地端点在运行中掉线 | 单次调用 Transient 重试后 `E_PROVIDER_UNAVAILABLE`；可用性缓存标记离线；rehearsal 回滚 |
| 提供方限流持续 | 3 次退避后 `E_PROVIDER_REJECTED(429)`；不自动切换模型（除非配置 fallbacks）|
| 输出不合 schema | 一次修复；仍失败 → `E_MODEL_OUTPUT_INVALID`，details 含错误路径（不含原文全文，避免日志膨胀）|
| 上下文超窗 | 调用前 `E_VALIDATION(context_overflow)`；memory 应在预算装填阶段避免 |
| 价格未知（用户新加模型未填价）| `price=None` → cost 记 0 并在 record 加 `cost_unknown=true`；界面显示"未知价格" |
| 取消 | 记 `outcome=cancelled`；HTTP 中止 |
| 同一提供方并发 > 4 | 排队等待 semaphore；不丢弃 |
| 目录缺失模型 id | `E_VALIDATION(unknown_model)` |
| 密钥文件被他人可读 | 启动警告并 `chmod 0600`；`doctor` 报告 |
| test 模型脚本缺失某 purpose | 使用通用生成器；日志 warning |

## 7. 验收与测试

守护的不变式：**INV-9**（V-9a 合同、V-9b 守恒）、**INV-7**（嵌入缓存）、支撑 **INV-5 / INV-1 的零 LLM 断言**（`forbid_all_calls`、`llm_call_count`）、**INV-2**（test 模型确定性）。

| 验收 | 测试 |
|---|---|
| AC-LLM-01 | `T-LLM-01` 有 key → ping ok；无 key → `E_PROVIDER_UNAVAILABLE(missing_key)`（用假 HTTP 服务器）|
| AC-LLM-02 | `T-LLM-02` 路由表映射 → 请求命中指定模型；账本记录含 ctx 五个 id 与 purpose |
| AC-LLM-03 | `T-LLM-03` test 模型：同消息两次输出相同；不同消息可不同；cost=0 且账本有记录 |
| AC-LLM-04 | `T-LLM-04` `invalid_output_on_call(1)` → 第 2 次修复成功 outcome=repaired；`invalid_output_on_call(1,2)` → `E_MODEL_OUTPUT_INVALID`，返回值不存在 |
| AC-LLM-05 | `T-LLM-05` 假 OpenAI 兼容服务器：`list_models` 登记 local/price 0；关闭服务器 → `E_PROVIDER_UNAVAILABLE(unreachable, provider=…)` |
| AC-LLM-06 | `T-LLM-06` 空账本 → basis=default；写入 5 条历史 → basis=history 且估算 = 滑动平均；parallel_factor=2 总价翻倍 |
| AC-LLM-07 | `T-LLM-07` PUT key → 文件权限 0600；GET 掩码；日志 dump 中 `key not in text` |
| AC-LLM-08 | `T-LLM-08` 假服务器连续 429 → 3 次退避（用 FrozenClock 断言间隔）→ `E_PROVIDER_REJECTED` |
| — | `T-LLM-09` `forbid_all_calls()` 下任何 `call` 抛 AssertionError；`llm_call_count` 在中间件重置后为 0 |
| — | `T-LLM-10` 路由：key_act 提升、prefer_local 范围、channel 覆盖优先于全局、model_override 最优先 |
| — | `T-LLM-11` 取消：`asyncio.cancel` 后 record outcome=cancelled，异常传播 |
| — | `T-LLM-12` 嵌入缓存：同文本第二次 0 次 adapter 调用 |
| — | `T-LLM-13` 上下文超窗 → `E_VALIDATION(context_overflow)`，无 adapter 调用 |
| 架构 | AST 架构约束目标 `only-llm-talks-to-providers`；`_providers` 仅被 `fireside_llm.gateway` import（AST 扫描）|
