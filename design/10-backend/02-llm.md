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
    model_override: str | None = None  # 席位级 model_tier_override 解析后的模型 id（可选）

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

@dataclass(frozen=True)
class RoutingPolicy:
    purpose_tier: Mapping[Purpose, Tier]            # 缺省表见 §4.3
    tier_model: Mapping[Tier, str]                   # tier → model id
    key_act_upgrade: frozenset[Purpose]              # 命门幕提升到 strong 的用途
    prefer_local: bool                               # 本地可用时 cheap/standard 走本地
    fallbacks: Mapping[str, tuple[str, ...]]         # model id → 备选链（显式配置才生效）

@dataclass(frozen=True)
class QuotePlan:                 # 调用方（rehearsal）描述"打算调几次什么"
    items: tuple[QuoteItem, ...]; parallel_factor: int = 1
@dataclass(frozen=True)
class QuoteItem: purpose: Purpose; count: int; est_tokens_in: int | None = None; is_key_act: bool = False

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

还依赖 kernel 的 `Clock`、`SecretsSource`（本包给出实现，见 §4.9）、`EventCollector`（发布 `UsageRecorded`）、`Redactor`。

### 3.2 提供（其他包使用）

```python
class Gateway(Protocol):
    async def call(self, purpose: Purpose, messages: Sequence[Message], *, ctx: CallContext,
                   output_schema: type[BaseModel] | None = None, max_tokens: int | None = None,
                   temperature: float | None = None, timeout_s: float | None = None) -> tuple[Any, Usage]: ...
    #   output_schema 给出时返回 (schema 实例, usage)；否则返回 (str, usage)
    def stream(self, purpose, messages, *, ctx) -> AsyncIterator[Delta]: ...   # 目前仅供未来 UI 用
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
│   ├── catalog.py     内置目录（JSON 数据文件）+ 用户覆盖 + 本地发现
│   └── tokens.py      估算 token（provider tokenizer 可用则用，否则 chars/2.5 CJK 经验值）
├── routing.py         RoutingPolicy、缺省表、resolve()
├── gateway.py         Gateway 实现：管线（§4.4）
├── structured.py      JSON schema 生成、校验、修复提示
├── retry.py           指数退避、可重试判定
├── limiter.py         每提供方 asyncio.Semaphore（缺省 4）
├── ledger.py          UsageLedger、记账（含失败）
├── quote.py           QuoteEstimator
├── secrets.py         SecretsStore（toml 0600 / keyring / env）、mask()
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

适配器构造只在 `gateway.py` 的工厂中发生（`_providers` 前缀 + 架构测试保证无绕过路径）。

#### 4.1b 补全走 pydantic-ai（D-053）

文本补全（`Gateway.call` 与 `Gateway.model`）一律经 `pydantic-ai-slim` 的模型类发出；上表的 httpx 适配器只保留 `ping` / `list_models` / `embed`。

```
pai.build_model(spec, endpoint, key)        # 本包内唯一构造点（_pai_models.py）
  anthropic         → AnthropicModel(spec.api_model, provider=AnthropicProvider(api_key, base_url))
  openai            → OpenAIChatModel(spec.api_model, provider=OpenAIProvider(api_key, base_url))
  openai_compatible → OpenAIChatModel(spec.api_model, provider=OpenAIProvider(base_url, api_key or "local"))
  test              → FunctionModel(离线脚本生成器)（§4.8；同一个 TestAdapter 产出，确定性不变）

MeteredModel(WrapperModel)                  # Gateway.model(purpose, ctx, output_model?) 的返回值
  request(): llm_call_count+1 → TestProviderControl 闸 → ctx.cancel_check() → 上下文超窗兜底
             → limiter.slot(provider) → 重试（ModelHTTPError 429/5xx、连接错误为 Transient）
             → 每次请求一条 UsageRecord（finally，成败都记；上一条请求含 RetryPromptPart 则 outcome=repaired）
  model_settings 强制 thinking=False（20-agents.md §3）

Gateway.call(purpose, messages, ctx, output_schema?)   # 签名不变，供无工具的单次调用使用
  = pydantic_ai.Agent(model=self.model(...), output_type=ToolOutput|PromptedOutput(schema), output_retries=1)
      .run_sync(最后一条 user 消息, message_history=其余, instructions=system 消息)
  有 tools 能力 → ToolOutput；否则 → PromptedOutput（提示词 + 后校验）；输出校验失败重试一次后 → E_MODEL_OUTPUT_INVALID
```

`pydantic_ai.models.anthropic/openai` 与 `pydantic_ai.providers` 只允许在 `fireside_llm` 内 import（`only-gateways-talk-to-providers` 合同扩展）；`pydantic_ai` 的核心（`Agent`、`RunContext`、`Tool`、消息类型）允许 `fireside_agents` 使用。

### 4.2 模型目录

- 内置 `catalog.json`：`{id, provider, tier, context_window, price_in, price_out, capabilities}` 列表。**价格与模型 id 随发行版更新；文档不写具体数字**，实施时以提供方公开定价为准，并在 `fireside doctor` 中提示"目录版本"。
- 用户覆盖：`config.toml [llm.models."<id>"]` 可改价格 / 档位 / 上下文窗口；可新增条目。
- 本地发现：启动与 `refresh_availability()` 时对每个已配置的 `openai_compatible` 端点 `list_models`，合并进目录。
- 可用性：`Availability{ok, latency_ms, detail, checked_at}`；无 key → `ok=False, detail="missing_key"`；端点离线 → `detail="unreachable"`。缓存 60 秒；`/models` 与 `/doctor` 读取。

### 4.3 路由

缺省 `purpose_tier`（Q-008：蒸馏 / 独白缺省 cheap）：

| Purpose | Tier | Purpose | Tier |
|---|---|---|---|
| actor_turn | standard | classify_action / classify_ooc | cheap |
| director_instruct | standard | conflict_semantic | standard |
| narrator | standard | direction_suggest | strong |
| summary | strong | driver_autopilot | standard |
| distill / monologue | cheap | render_prose / fold_rewrite | standard |
| embed | cheap（嵌入模型单独配置）| rulebook_extract / script_import | standard |
| media_prompt | cheap | image_generate / audio_generate | 不在此表：路由归 `mediagen` |

`key_act_upgrade` 缺省 `{actor_turn, director_instruct, narrator, summary}`。

```
resolve(purpose, ctx):
  1. 若 ctx.model_override            → spec(override)                       # 席位级 model_tier_override 已由 rehearsal 解析
  2. policy = channel_override(ctx.channel_id) ⊕ global_policy               # channel settings 可覆盖 purpose_tier / tier_model
  3. tier = policy.purpose_tier[purpose]
     若 ctx.is_key_act ∧ purpose ∈ key_act_upgrade → tier = strong
  4. 若 policy.prefer_local ∧ tier ∈ {cheap, standard} ∧ ∃ 可用 local 模型 → tier = local
  5. model = policy.tier_model[tier]；若不可用且 fallbacks[model] 非空 → 依次尝试链上首个可用
  6. 无可用 → raise E_PROVIDER_UNAVAILABLE(details={provider, model, reason})
```

单元测试 `T-LLM-10`：非预设 `is_key_act=True` 的 actor_turn 落到 strong；`prefer_local` 只影响 cheap / standard。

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
- `UsageRecorded` 事件 → server 节流后推 SSE `usage.updated`。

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
- 通过 `FIRESIDE_MODEL=test` 或界面模型选择 `test` 启用；`tier_model` 全部指向 `test:default`。
- **回放模式**（仅 demo 进程，`16-cli-and-samples.md §4.5`）：`TestProviderControl.load_replay(path)` / 配置 `llm.test.replay_path` 加载 `PrerecordedRun`；输出按 `(purpose, ctx.seat_id, 该 run 内序号)` 查表，找不到键时回退到哈希脚本。回放模式不参与任何 INV 测试。

### 4.9 密钥管理

- 存储：`$FIRESIDE_HOME/secrets.toml`，`[providers] anthropic = "sk-…"`；创建时 `chmod 0600`；读取时若权限过宽 → 警告并自动收紧。
- 可选 keyring 后端（`secrets.backend = "keyring"`）：`keyring.get_password("fireside", name)`。
- 环境变量优先：`ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`FIRESIDE_PROVIDER_<NAME>_KEY`。
- `mask(key) = key[:3] + "····" + key[-4:]`（长度 < 8 全掩）。`GET /settings/providers` 只回 `{name, base_url, key_masked, has_key, availability}`。
- 每次加载密钥即 `Redactor.register(value)`，日志与错误 details 中不会出现明文（AC-LLM-07）。
- `E_PROVIDER_REJECTED` 的 `provider_message` 经脱敏后再放入 details。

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
| 架构 | `import-linter` 合同 `only-llm-talks-to-providers`；`_providers` 仅被 `fireside_llm.gateway` import（AST 扫描）|
