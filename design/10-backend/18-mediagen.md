# 18 · fireside-mediagen（生成媒体网关）

> 包：`fireside-mediagen` · 层：与 `memory` `curation` `insight` 同层（依赖 `kernel` `llm`）· 守护：INV-9（账本）、INV-8（无评分）· 里程碑：M9（生成）；`test` 适配器与目录随 M4 的 `media` 包一并落位以便契约稳定

## 1. 职责与边界

**一句话**：系统中**唯一**一条通往图像 / 音频生成提供方的路。它对 `media`（素材库）的地位，等于 `llm` 对 `rehearsal` 的地位。

**负责**

1. 提供方适配（OpenAI Images、OpenRouter 图片/语音、Stability、Replicate、ComfyUI 本地、ElevenLabs、离线 `test`）与第三方发现扩展点 `fireside.media_providers`；
2. 生成模型目录与可用性探测（`MediaModelSpec`）；
3. 路由：用途（画像 / 场景图 / 封面 / 配乐 / 环境音 / 音效 / 配音）→ 模型，含世界级覆盖与本地优先；
4. 参数校验与能力降级（尺寸、张数、时长、负面描述、种子、参考图）；
5. 超时、重试、每提供方并发限制、异步作业轮询与取消传播；
6. **账本**：每次生成必记一条 `UsageRecord`（复用 `llm` 的账本，`modality = image | audio`，INV-9）；
7. 报价（`MediaQuote`，零成本纯计算，D-041 同理）；
8. 每请求调用计数器（复用 `llm_call_count`，让"0 次生成调用"可断言）。

**不负责**

- 素材的持久化、绑定、可见性、提示词的业务组装——那是 `media` 的事。网关收到的是已经组装好的 `GenerationRequest`，返回的是字节与用量，**不落盘、不建资产**。
- 内容审核：提供方拒绝即如实报 `E_PROVIDER_REJECTED(reason=content_policy)`；本包不加一层自己的审查。
- 文本模型调用：提示词润色（`media_prompt`）由 `media` 直接走 `llm.Gateway`，不经本包。

**边界**

- 只有 `fireside_llm` 与 `fireside_mediagen` 可以 import 提供方 SDK（`00-monorepo.md §2` 合同 `only-gateways-talk-to-providers`，V-9a）。
- 依赖 `fireside_llm` 的：`UsageRepository` / `UsageRecord` / `UsageLedger`（同一张账本）、`SecretsStore` / `mask()` / `Redactor` 登记、`Availability`、`retry.py` / `limiter.py` 的原语、`llm_call_count`。**不**依赖 `llm.Gateway`。
- 依赖 `fireside_kernel`：`Clock`、`UsdMicros`、`DomainError`、`EventCollector`（发布 `UsageRecorded`）。

## 2. 领域模型

```python
class Modality(StrEnum): image = "image"; audio = "audio"

class MediaPurpose(StrEnum):                 # 与 media.MediaRole 同名同义；路由表的键
    portrait = "portrait"; scene = "scene"; cover = "cover"          # image
    bgm = "bgm"; ambience = "ambience"; sfx = "sfx"; voice = "voice" # audio

MODALITY_OF: Mapping[MediaPurpose, Modality]  # portrait/scene/cover → image；其余 → audio

class Unit(StrEnum): image = "image"; second = "second"; character = "character"; request = "request"

@dataclass(frozen=True)
class PriceRule:
    unit: Unit
    usd_micros_per_unit: UsdMicros | None            # None = 价格未知 → cost_unknown
    by_option: Mapping[str, UsdMicros] = {}          # 规范化选项串 → 单价，如 "size=1024x1024;quality=high"
    def estimate(self, options: Mapping[str, Any], count: int, duration_s: float | None) -> UsdMicros | None: ...

@dataclass(frozen=True)
class MediaModelSpec:
    id: str                          # "openai:gpt-image-…" / "comfyui:<workflow>" / "replicate:<owner/model>"，形如 provider:model
    provider: str                    # openai | openrouter | stability | replicate | comfyui:<name> | elevenlabs | test
    modality: Modality
    capabilities: frozenset[str]     # image: text_to_image, image_to_image, inpaint, negative_prompt, seed, transparent
                                     # audio: text_to_music, text_to_sfx, text_to_speech, voice_instructions（接受一段风格说明）, duration, seed
    options: Mapping[str, OptionSpec]# 允许的参数及取值域：size/aspect/quality/n/duration_s/voice_id/format …
    price: PriceRule
    local: bool                      # 本地端点（ComfyUI 等）→ 价格 0
    max_count: int                   # 单次最多产出数

@dataclass(frozen=True)
class OptionSpec: kind: Literal["enum", "int", "float", "str"]; values: tuple[Any, ...] | None; min: float | None; max: float | None; default: Any

@dataclass(frozen=True)
class Prompt: text: str; negative: str | None = None; seed: int | None = None

@dataclass(frozen=True)
class MediaCallContext:
    world_id: WorldId | None; job_id: GenerationId          # 账本归因（05-cross-cutting §2；UsageRecord.job_id）
    channel_id: ChannelId | None = None; act_id: ActId | None = None; entity_id: EntityId | None = None
    model_override: str | None = None

@dataclass(frozen=True)
class GenerationRequest:
    purpose: MediaPurpose
    prompt: Prompt
    options: Mapping[str, Any]                       # 经 spec.options 校验后再发
    count: int = 1
    references: tuple[ReferenceInput, ...] = ()     # 参考图 / 风格参考；仅当能力含 image_to_image
    ctx: MediaCallContext
@dataclass(frozen=True)
class ReferenceInput: data: bytes; mime: str; role: Literal["init", "style", "mask"]

@dataclass(frozen=True)
class GeneratedBlob:                                 # 网关的产出单位：字节 + 元数据；不落盘
    data: bytes; mime: str
    width: int | None; height: int | None; duration_ms: int | None
    seed: int | None; provider_meta: Mapping[str, Any]   # 已脱敏；不含提示词以外的用户数据

@dataclass(frozen=True)
class MediaUsage: units: int; unit: Unit; cost_usd_micros: UsdMicros; cost_unknown: bool; model: str; latency_ms: int

@dataclass(frozen=True)
class GenerationResult: outputs: tuple[GeneratedBlob, ...]; usage: MediaUsage

@dataclass(frozen=True)
class Progress: stage: Literal["queued", "submitted", "rendering", "downloading"]; done: int; total: int; eta_s: float | None

@dataclass(frozen=True)
class MediaRoutingPolicy:
    purpose_model: Mapping[MediaPurpose, str]        # 用途 → 模型 id；空串 = 未配置
    prefer_local: bool                               # 本地可用时优先本地（ComfyUI）
    fallbacks: Mapping[str, tuple[str, ...]]

@dataclass(frozen=True)
class MediaQuoteLine: purpose: MediaPurpose; model: str; count: int; unit: Unit; units: int; est_usd_micros: UsdMicros; cost_unknown: bool
@dataclass(frozen=True)
class MediaQuote: lines: tuple[MediaQuoteLine, ...]; total_usd_micros: UsdMicros; cost_unknown: bool
```

账本记录复用 `llm.UsageRecord`（`02-llm.md §2`），本包写入时：`purpose = image_generate | audio_generate`、`modality`、`units` / `unit_kind`、`tokens_in = tokens_out = 0`、`job_id = ctx.job_id`、`world_id`、`outcome ∈ {ok, failed, cancelled}`（无 `repaired`）。

## 3. 端口

### 3.1 依赖（需要注入）

```python
class MediaProviderAdapter(Protocol):                 # 本包内实现，对外不可见（_providers/）
    name: str
    modalities: frozenset[Modality]
    async def generate(self, model: str, req: GenerationRequest,
                       on_progress: Callable[[Progress], None]) -> GenerationResult: ...
    async def ping(self) -> Availability: ...
    async def list_models(self) -> list[MediaModelSpec]: ...   # 本地端点（ComfyUI）用它发现工作流

# 来自 fireside_llm：UsageRepository、SecretsStore、Redactor、Availability、retry_schedule、ProviderLimiter
# 来自 fireside_kernel：Clock、EventCollector
```

### 3.2 提供（其他包使用）

```python
class MediaGateway(Protocol):
    async def generate(self, req: GenerationRequest, *,
                       on_progress: Callable[[Progress], None] | None = None,
                       timeout_s: float | None = None) -> GenerationResult: ...
    def resolve_model(self, purpose: MediaPurpose, ctx: MediaCallContext) -> MediaModelSpec: ...
    def validate_options(self, spec: MediaModelSpec, options: Mapping[str, Any]) -> Mapping[str, Any]: ...
    #   填缺省、裁掉不支持的键（记 warning）、越界 → E_VALIDATION(details={option, allowed})

class MediaQuoteEstimator(Protocol):
    def quote(self, purpose: MediaPurpose, options: Mapping[str, Any], count: int, ctx: MediaCallContext) -> MediaQuote: ...

class MediaModelCatalog(Protocol):
    def list(self, modality: Modality | None = None) -> list[tuple[MediaModelSpec, Availability]]: ...
    async def refresh_availability(self) -> None: ...

class MediaProviderSettingsService(Protocol):        # server /settings/providers 合并 llm 与本包的视图
    def get_masked(self) -> ProvidersView: ...
    def put(self, cfg: MediaProvidersConfig) -> None: ...
    async def test(self, provider: str) -> Availability: ...
```

## 4. 内部结构与算法

```
fireside_mediagen/
├── purposes.py        Modality、MediaPurpose、MODALITY_OF、Unit
├── models/
│   ├── spec.py        MediaModelSpec、OptionSpec、PriceRule
│   └── catalog.py     内置目录（JSON 数据文件）+ 用户覆盖 + ComfyUI 工作流发现
├── routing.py         MediaRoutingPolicy、resolve()
├── gateway.py         MediaGateway 实现：管线（§4.4）
├── options.py         参数校验与能力降级
├── ledger.py          写 llm.UsageRepository（modality=image|audio）
├── quote.py           MediaQuoteEstimator
├── polling.py         异步作业轮询（Replicate / ComfyUI / ElevenLabs 长任务）
└── _providers/        openai_images.py openrouter.py openrouter_images.py stability.py replicate.py comfyui.py elevenlabs.py test.py（下划线：包外不可 import）
```

### 4.1 提供方适配器

| 适配器 | 模态 | 说明 | 首发 |
|---|---|---|---|
| `openai_images` | image | Images API；`size` / `quality` / `n` / 透明背景；密钥复用 `llm` 的 `openai` 条目 | M9 |
| `openrouter` | image / audio | 图片 `POST /api/v1/images`；语音 `POST /api/v1/audio/speech`，内置 Kokoro 中文声音与 MP3；目录为模型声明了 `speed` / `instructions` 时随请求发送（声线的语速与风格说明）；另登记 `openai/gpt-4o-mini-tts-2025-12-15`（声音 + 语速 + 风格说明，价格未知待回执，**未经真实调用验证**）；共用 `OPENROUTER_API_KEY`。图片费用优先 `usage.cost`，语音用响应生成 ID 单次补查 `total_cost`，缺失时保留目录估算 | 已实现 |
| `stability` | image | Stable Image 系列 REST；负面描述、种子、image-to-image；`STABILITY_API_KEY` | M9 |
| `replicate` | image / audio | 通用托管：任意 `owner/model` 作为模型 id；异步预测 + 轮询；用它覆盖 flux 类图像模型与 musicgen / stable-audio 类音乐模型；`REPLICATE_API_TOKEN` | M9 |
| `comfyui` | image / audio | **本地**：`base_url` + 工作流 JSON 模板（`$FIRESIDE_HOME/comfyui/<name>.json`，模板里以 `{{prompt}}` `{{negative}}` `{{seed}}` `{{width}}` 占位）；`list_models` 列出模板；`local=True`、价格 0；WebSocket / 轮询取结果 | M9 |
| `elevenlabs` | audio | 音效（`text_to_sfx`）与配音（`text_to_speech`，`voice_id`）；`ELEVENLABS_API_KEY` | M9（sfx）/ P2（voice）|
| `test` | image / audio | 离线、确定性：见 §4.8 | M4 |

适配器构造只在 `gateway.py` 的工厂中发生。默认发现 `fireside.media_providers`；入口是 `MediaProviderPlugin` 实例或返回实例的无参工厂，名称校验与冲突规则同文本插件。插件的 `adapter_factory(MediaProviderContext)` 返回生成适配器；`requires_key=false` 支持本地提供方，`mediagen.load_entry_points=false` 可关闭发现。模型注册、生成路由、计费全部经过现有 Gateway；离线扩展实际产出 PNG 并记统一账本。OpenRouter 已通过真实文生图及中文语音生成、资产保存/绑定与播放链路；图片供应商回执费用与统一账本一致，语音回执补查未取得费用时明确保留目录估算。中文逐字准确和人工听感仍待验收，范围见[实施记录](../40-delivery/06-implementation-audit.md)；其他外部提供方仍需各自实测。ComfyUI 工作流模板扩展已可用（`04-architecture.md §7`）。**模型 id 与价格随发行版更新，文档不写具体数字**（与 `02-llm.md §4.2` 同）。

### 4.2 模型目录

- 内置 `media_catalog.json`：`{id, provider, modality, capabilities, options, price, max_count}`。
- 用户覆盖：`config.yaml` 的 `mediagen.models` 映射（键为模型 id） 可改价格 / 选项域；可新增条目（例如 Replicate 上的新模型）。
- 本地发现：对每个已配置的 `comfyui` 端点 `list_models`，每个工作流模板登记为一条 `comfyui:<name>` 记录（`modality` 由模板元数据声明）。
- 可用性：`Availability{ok, latency_ms, detail, checked_at}`，缓存 60 秒；`/media/models` 与 `/doctor` 读取。

### 4.3 路由

```
resolve(purpose, ctx):
  1. 若 ctx.model_override          → spec(override)（media 把 StylePreset.model 解析到这里）
  2. policy = world_override(ctx.world_id) ⊕ global_policy
  3. model = policy.purpose_model[purpose]；空串 → 按 MODALITY_OF[purpose] 取目录中首个可用模型
  4. 若 policy.prefer_local ∧ ∃ 可用 local 模型（同模态）→ 用它
  5. 不可用且 fallbacks[model] 非空 → 链上首个可用
  6. 无可用 → E_PROVIDER_UNAVAILABLE(details={provider, model, modality})
```

缺省 `purpose_model` 全空；`prefer_local = true`（与 PRD §12.3 "本地模型是一等公民"一致：装了 ComfyUI 就零花费）。

### 4.4 生成管线（`MediaGateway.generate`）

```
generate(req, on_progress, timeout_s):
  a. llm_call_count += 1                                        # 与文本调用共用计数器；测试断言"0 次"
  b. spec = resolve(req.purpose, req.ctx)
     assert spec.modality == MODALITY_OF[req.purpose]
  c. opts = validate_options(spec, req.options)；count = min(req.count, spec.max_count)
     references 非空 ∧ "image_to_image" ∉ capabilities → E_VALIDATION(reason=references_unsupported)
     prompt.negative 非空 ∧ "negative_prompt" ∉ capabilities → 丢弃并 warning（降级，不报错）
  d. async with limiter(spec.provider):                          # 每提供方并发上限，缺省 2
       for attempt in retry_schedule(max_retries=2):              # 生成昂贵，重试少于文本
         t0 = clock.now()
         try:    res = await wait_for(adapter.generate(spec.id, req', on_progress), timeout_s or DEFAULT[modality])
         except Transient: continue
         except ProviderRejected as e: record(outcome=failed); raise E_PROVIDER_REJECTED(details={status, reason, provider_message})
  e. usage = MediaUsage(units=Σ, unit=spec.price.unit, cost=spec.price.estimate(opts, len(outputs), duration), model, latency)
     ledger.record(UsageRecord(purpose=image_generate|audio_generate, modality, units, cost, job_id, world_id, …, outcome=ok))
     collector.collect(UsageRecorded(...))
  f. return GenerationResult(outputs, usage)
```

要点：
- `ledger.record` 在 `finally` 内执行（失败、取消也记；`units` 取已知产出数，取消时通常 0）。
- 缺省超时：image 120 s、audio 300 s；异步提供方的轮询间隔 2 s，`on_progress` 每次轮询回调一次。
- **部分成功**：提供方返回 `n < count` 张（内容策略过滤掉部分）→ 正常返回已得到的，`usage.units = n`，`provider_meta.filtered = count - n`；`media` 决定如何提示。
- 产出字节的 mime 由响应头或魔数判定；未知 → `E_MEDIA_UNSUPPORTED`。

### 4.5 重试与取消

| 错误类别 | 判定 | 处理 |
|---|---|---|
| Transient | 超时、连接错误、HTTP 408/409/425/429/5xx；异步作业 `status=starting` 超过队列上限 | 指数退避 2s / 4s ± 20%，最多 2 次重试；429 遵守 `retry-after`（上限 60s）|
| Rejected | HTTP 400 / 401 / 403 / 404；内容策略拒绝（各提供方的 `content_policy` / `safety` 字段）| 不重试；`E_PROVIDER_REJECTED(details={status, reason: content_policy \| request \| auth, provider_message})` |
| Unavailable | 无 key / 端点不可达 | `E_PROVIDER_UNAVAILABLE` |
| 取消 | `asyncio.CancelledError` | 中止 HTTP；异步作业调用提供方的 cancel（若有）；记 `outcome=cancelled`；异常向上传播，`media` 标记作业 `cancelled` |

### 4.6 账本与聚合

- 与文本调用**同一张表、同一个 `UsageLedger.aggregate`**：顶栏"累计"（按 channel）不含世界级素材花费；全局设置"本月已花"含全部；`by_purpose` 分组能区分 `image_generate` / `audio_generate`。
- 价格未知（用户新加模型未填价 / Replicate 按硬件秒计费）→ `cost_unknown = true`，界面显示"未知价格"；`MediaQuote.cost_unknown` 同样上抛。

### 4.7 报价

```
quote(purpose, options, count, ctx):
  spec = resolve(purpose, ctx)；opts = validate_options(spec, options)
  units = count × (opts.duration_s if unit == second else 1)
  est = spec.price.estimate(opts, count, opts.duration_s)
  return MediaQuote([line(purpose, spec.id, count, unit, units, est or 0, cost_unknown=est is None)], total, cost_unknown)
```

不依赖历史（图像 / 音频计价是确定的单价表，不像 token 需要估计）；调用零成本，界面可随参数变化防抖重算（D-041）。

### 4.8 离线测试提供方（`test`）

- **image**：用 Pillow 生成 PNG：背景色 = `sha256(prompt.text) % 360` 的色相，中央绘制 `purpose` 与提示词前 24 字，尺寸按 `options.size`；同提示同输出（确定性）。
- **audio**：生成 WAV：正弦波频率 = `220 + sha256(prompt.text) % 440` Hz，时长 = `options.duration_s`（缺省 5 s）。
- **speech**（`test:speech`，`text_to_speech` + `voice_instructions`；`voice` 枚举、`speed` 0.5–2、`instructions` 文本，按字计价 0）：音高由声音名与风格说明决定、时长 ≈ 字数 / 6 / 语速，按音节起伏——开发环境里能听出角色区别与连播节奏。
- 用量：`units` 按产出计；`cost = 0`；账本照常记录。
- 故障注入：复用 `llm.TestProviderControl` 的句柄语义，另加 `MediaTestControl`：`fail_on_call(n)`、`reject_content_on_call(n)`（模拟内容策略拒绝）、`partial_on_call(n, keep)`、`latency_ms(x)`、`forbid_all_calls()`。
- 通过 `FIRESIDE_MODEL=test` 一并启用（`16-cli-and-samples.md §4.3`）；`purpose_model` 全部指向 `test:image` / `test:audio`，配音（`voice`）指向 `test:speech`。

### 4.9 密钥与脱敏

复用 `02-llm.md §4.9`：密钥仍在 `secrets.yaml` 的 `providers` 映射；识别的环境变量增加 `OPENROUTER_API_KEY`、`STABILITY_API_KEY`、`REPLICATE_API_TOKEN`、`ELEVENLABS_API_KEY`；`openai_images` 与 `llm` 的 `openai` 共用一把。设置页的媒体 endpoint 与插件 endpoint 同样原子保存到 `provider-settings.yaml`，重启与环境覆盖行为同文本提供方。`GET /settings/providers` 的每条记录带 `kinds: ["text", "media"]`（同名且同端点的提供方合并显示）。

## 5. 关键流程

### 5.1 一次图像生成

```mermaid
sequenceDiagram
  participant M as media.RunGeneration
  participant G as MediaGateway
  participant RT as routing
  participant O as options
  participant L as limiter/retry
  participant P as MediaProviderAdapter
  participant LG as ledger(llm.UsageRepository)
  M->>G: generate(req{portrait, prompt, options, count=2, ctx}, on_progress)
  G->>G: llm_call_count += 1
  G->>RT: resolve(portrait, ctx)
  RT-->>G: MediaModelSpec
  G->>O: validate_options(spec, options)
  G->>L: acquire(provider) / retry loop
  L->>P: generate(model, req')
  P-->>G: on_progress(submitted → rendering → downloading)
  P-->>L: GenerationResult(outputs×2, usage)
  G->>LG: record(UsageRecord modality=image units=2 job_id)
  G-->>M: GenerationResult
```

### 5.2 本地优先

```mermaid
flowchart LR
  A[resolve] --> B{StylePreset 钉了模型?}
  B -- 是 --> C[用它]
  B -- 否 --> D{prefer_local ∧ ComfyUI 在线?}
  D -- 是 --> E[comfyui:<workflow>]
  D -- 否 --> F[purpose_model 或目录首个可用]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 无任何生成密钥且无 ComfyUI | `resolve` 抛 `E_PROVIDER_UNAVAILABLE`；`/doctor` 提示"接一个 ComfyUI 或放一把钥匙，或用 test 模型" |
| 提供方内容策略拒绝 | `E_PROVIDER_REJECTED(reason=content_policy)`；不重试；界面文案"对方拒绝画这个描述，换个说法试试" |
| 部分产出被过滤 | 返回已得到的；`provider_meta.filtered` 计数 |
| 异步作业长时间 `starting`（冷启动）| 计入超时；超时后 `E_PROVIDER_UNAVAILABLE(reason=timeout)` |
| ComfyUI 工作流模板占位符缺失 | 目录加载时校验，缺 `{{prompt}}` → 该模板不登记并 warning |
| 返回的字节不是声明的 mime | 魔数校验失败 → `E_MEDIA_UNSUPPORTED`；账本仍记 |
| 参考图超过提供方上限 | `E_VALIDATION(reason=reference_too_large)`，在发出前拦截 |
| 价格未知 | `cost_unknown=true`；不阻塞生成 |
| 取消 | 记 `outcome=cancelled`；HTTP 与远端作业一并中止 |

## 7. 验收与测试

守护的不变式：**INV-9**（V-9a 合同、账本每次必记）、**INV-8**（目录与响应无评分字段）、支撑 **AC-MED-06** 的"0 次生成调用"断言。

| 验收 | 测试 |
|---|---|
| AC-MGN-01 | `T-MGN-01` 路由 `portrait → model-X` → 请求命中 model-X；账本一条 `modality=image`、`job_id`、`world_id` |
| AC-MGN-02 | `T-MGN-02` test 提供方：同提示两次输出字节相同；`cost=0` 且账本有记录 |
| AC-MGN-03 | `T-MGN-03` 假 HTTP 服务器返回内容策略拒绝 → `E_PROVIDER_REJECTED(reason=content_policy)`，无重试 |
| AC-MGN-04 | `T-MGN-04` `validate_options`：越界尺寸 → `E_VALIDATION`；不支持负面描述的模型 → 丢弃并 warning |
| AC-MGN-05 | `T-MGN-05` 假 ComfyUI：`list_models` 登记工作流为 `local`、价格 0；`prefer_local` 时被选中；离线 → 回退到远端或 `E_PROVIDER_UNAVAILABLE` |
| AC-MGN-06 | `T-MGN-06` 报价：单价表 × 张数；`duration_s=30` 的音频按秒计；未知价格 → `cost_unknown` |
| — | `T-MGN-07` 取消：`asyncio.cancel` 后 record `outcome=cancelled`，异常传播 |
| — | `T-MGN-08` 部分产出：`partial_on_call(1, keep=1)` → 返回 1 张，`units=1`，`filtered=1` |
| — | `T-MGN-09` `forbid_all_calls()` 下任何 `generate` 抛 AssertionError |
| 架构 | AST 架构约束目标 `only-gateways-talk-to-providers`；`_providers` 仅被 `fireside_mediagen.gateway` import（AST 扫描）|
