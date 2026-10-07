# 01 · fireside-kernel（共享内核）

## 1. 职责与边界

**职责**：所有后端包共同依赖的最小原语集——标识符、时钟、错误、领域事件总线、分页游标、文本工具、金额类型、配置读取。它让各领域包不必重复造轮，也让横切约定（`00-foundation/05-cross-cutting.md`）有唯一的代码落点。

**边界**：
- **不含任何业务规则**。没有 fact、event、act 的概念；`ActId` 只是一个类型别名，kernel 不知道幕是什么。
- **不依赖任何 fireside 包**；当前第三方依赖是 Dynaconf、PyYAML、Pydantic；ULID 由 `ids.py` 实现。
- 允许极少量 IO：读取配置文件与环境变量（§4.8），因为配置加载本身就是所有包的公共前置。AST 架构测试的"领域包不做 IO"规则不作用于 kernel，但 kernel **不得** import 数据库驱动、HTTP 客户端、模型 SDK（V-9a 合同对 kernel 同样生效）。
- 领域事件的**定义**在 kernel（因为 `store`、`server`、`insight` 都要认识同一组事件类型），领域事件的**发布时机**由 `store` 的事务边界（`@transaction` / `transaction_scope()`，D-056）控制（§4.4）。仓储容器端口 `Repositories`（`fireside_kernel.repositories`，§3）也在 kernel。

包名 `fireside_kernel`，模块清单见 §4。

## 2. 领域模型

kernel 没有领域实体，只有被所有上下文复用的**值类型**：

| 类型 | 定义 | 引用 |
|---|---|---|
| `Id` 家族 | `NewType` 字符串别名：`WorldId` `EntityId` `FactId` `TerminationId` `ChannelId` `SeatId` `SubChannelId` `EventId` `ActId` `BranchId` `RunId` `CandidateId` `ConflictId` `ReminderId` `AnnotationId` `UsageId` `ExportId` `ImportId` `PrincipalId` `InviteId` 等（含素材、任务、Agent、创作会话、作品与版本；完整清单见 `ids.py`） | `03-domain-model.md §2` 的前缀表一一对应 |
| `UsdMicros` | `NewType("UsdMicros", int)`，1 USD = 1_000_000 | `05-cross-cutting.md §2` |
| `ErrorCode` | `StrEnum`，成员 = `30-contracts/04-errors.md` 全部 code | AC-KER-03 |
| `DomainError` | 异常基类 `(code: ErrorCode, message: str, details: Mapping)` | |
| `DomainEvent` | 冻结 dataclass 基类；子类 = `05-cross-cutting.md §4` 事件清单 | |
| `Cursor` / `Page[T]` | 分页 | `05-cross-cutting.md §12` |
| `Mention` | `(entity_id, start, end, surface)` 文本提及 | `03-domain-model.md §11.12` |

## 3. 端口

kernel 只**定义**端口，不实现有外部依赖的版本（除 `SystemClock`、`FrozenClock`、文件配置源这类零依赖实现）。

```python
# fireside_kernel/clock.py
class Clock(Protocol):
    def now(self) -> datetime: ...            # 必须返回 tz=UTC 的 aware datetime

class SystemClock: ...                        # datetime.now(UTC)
class FrozenClock:                            # 测试用；tick(seconds) 可前进
    def __init__(self, at: datetime) -> None: ...
    def tick(self, seconds: float) -> None: ...

# fireside_kernel/events.py
class EventCollector(Protocol):               # 用例内经 repos.collect(e) 调用；store 的 collect_event 实现（事务内暂存）
    def collect(self, event: DomainEvent) -> None: ...

class EventBus(Protocol):                     # 进程内；由 kernel 提供缺省实现 InProcessEventBus
    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> Unsubscribe: ...
    def publish(self, events: Sequence[DomainEvent]) -> None: ...

# fireside_kernel/config.py
def load_config(model: type[M], paths=None, *, home=None, overrides=None) -> M: ...
# M 为 Pydantic BaseModel；各配置段由根 FiresideConfig 汇总。
# 密钥由 fireside_llm.secrets.SecretsStore 提供，使用 secrets.yaml / 环境变量；keyring 待实现。

# fireside_kernel/repositories.py（D-056：取代旧的 UnitOfWork / UnitOfWorkFactory）
class Repositories(Protocol):                 # 进程级单例，store 的 SqlRepositories 实现；Service 通过字段注入端口
    @property
    def clock(self) -> Clock: ...
    def collect(self, event: DomainEvent) -> None: ...   # 当前事务内收集；最外层提交后派发
TransactionScope = Callable[[], AbstractAsyncContextManager[None]]   # 即 fireside_store.transaction_scope；低层包 / 执行器开短写事务用

# fireside_kernel/context.py
write_transaction: ContextVar[bool]           # @transaction 期间为真：引擎据此发 BEGIN IMMEDIATE，网关据此拒绝模型调用
```

各领域包在自己的 `domain/ports.py` 里以 `Protocol` 声明需要的仓储属性（`XxxRepos`，`@property` 仓储），`SqlRepositories` 结构化地同时满足全部。

**提供给其他包的函数与类**：`new_id`、各 `new_<x>_id()`、`parse_id`、`ErrorCode`、`DomainError` 及子类、`HTTP_STATUS_BY_CODE`、`DomainEvent` 及全部子类、`InProcessEventBus`、`encode_cursor` / `decode_cursor` / `Page`、`normalize_statement`、`statement_hash`、`find_mentions`、`UsdMicros` 与 `cost_from_tokens`、`load_config`、`context`（trace / request contextvars）、`Redactor` 与 `RedactingFilter`。

## 4. 内部结构与算法

```
fireside_kernel/
├── ids.py         ULID 生成、前缀、NewType、解析
├── clock.py       Clock 端口与两种实现
├── errors.py      ErrorCode、DomainError、HTTP 状态映射表
├── events.py      DomainEvent 基类、事件清单、InProcessEventBus
├── paging.py      Cursor、Page
├── text.py        normalize_statement、statement_hash、find_mentions
├── money.py       UsdMicros、cost_from_tokens
├── config.py      load_config（Pydantic 缺省 < 多 YAML < env < 显式 overrides）
├── context.py     trace_id / request_id contextvars
└── redaction.py   Redactor / RedactingFilter（密钥脱敏；日志 handler 由入口配置）
```

### 4.1 标识符

- 格式：`<prefix>_<26 位 Crockford base32>`。ULID = 48 位毫秒时间戳 + 80 位随机；同一毫秒内多次生成时对随机部分做 **单调递增**（`ulid.monotonic`），保证字符串排序 = 生成顺序（`05-cross-cutting.md §1`、分页游标依赖此性质）。
- 前缀表以 `Final` 字典登记；`new_id(prefix: str, clock: Clock | None = None) -> str` 校验前缀在表内。
- 类型化工厂：`new_act_id() -> ActId` 等，完整清单以 `ids.py` 为准；领域包**只用类型化工厂**，不直接用 `new_id`。
- `parse_id(value: str, expected: type[Id]) -> Id`：校验前缀与长度，失败抛 `DomainError(E_VALIDATION)`。前缀 ↔ NewType 的映射用于 API 层把路径参数转成类型化 id。
- **类型安全的实现方式**：`ActId = NewType("ActId", str)`。`def commit(act_id: ActId)` 收到 `SeatId` 时应由 Pyrefly 拒绝（AC-KER-01 目标）。当前对应 ID 类型已贯通领域模型、Service、port、仓储与 HTTP 边界；`backend/tests/test_id_type_safety.py` 覆盖跨资源误传负例及正确返回契约，显式全源 Pyrefly 已通过。运行时仍做实体校验，NewType 本身不增加运行时封装。

### 4.2 时钟

所有需要"现在"的地方注入 `Clock`；禁止在领域包直接调用 `datetime.now()`（ruff 自定义规则 `FS001`）。`FrozenClock` 用于属性测试（INV-2：hydration 纯函数测试需要可重复时间戳）。

### 4.3 错误

```python
class ErrorCode(StrEnum):
    E_VALIDATION = "E_VALIDATION"; E_NOT_FOUND = "E_NOT_FOUND"; E_VISIBILITY_DENIED = "E_VISIBILITY_DENIED"
    E_AUTH_REQUIRED = "E_AUTH_REQUIRED"; E_ACT_NOT_DRAFT = "E_ACT_NOT_DRAFT"; E_TIP_MOVED = "E_TIP_MOVED"
    E_DRAFT_EXISTS = "E_DRAFT_EXISTS"; E_RUN_ACTIVE = "E_RUN_ACTIVE"; E_RUN_NOT_AWAITING = "E_RUN_NOT_AWAITING"
    E_SUMMARY_REQUIRED = "E_SUMMARY_REQUIRED"; E_PERMISSION_MATRIX = "E_PERMISSION_MATRIX"
    E_PARALLEL_LIMIT = "E_PARALLEL_LIMIT"; E_SEAT_IN_USE = "E_SEAT_IN_USE"; E_CANDIDATE_DECIDED = "E_CANDIDATE_DECIDED"
    E_CONFLICT_RESOLVED = "E_CONFLICT_RESOLVED"; E_FACT_NOT_CHANNEL_LAYER = "E_FACT_NOT_CHANNEL_LAYER"
    E_PROVIDER_UNAVAILABLE = "E_PROVIDER_UNAVAILABLE"; E_PROVIDER_REJECTED = "E_PROVIDER_REJECTED"
    E_MODEL_OUTPUT_INVALID = "E_MODEL_OUTPUT_INVALID"; E_BUDGET_EXCEEDED = "E_BUDGET_EXCEEDED"
    E_INTERRUPTED = "E_INTERRUPTED"; E_CANCELLED = "E_CANCELLED"; E_IMPORT_POLICY = "E_IMPORT_POLICY"
    E_IMPORT_INVALID = "E_IMPORT_INVALID"; E_EXPORT_FAILED = "E_EXPORT_FAILED"; E_WORLD_IN_USE = "E_WORLD_IN_USE"
    E_INTERNAL = "E_INTERNAL"

HTTP_STATUS_BY_CODE: Final[Mapping[ErrorCode, int]] = {...}   # 与 04-errors.md 的 HTTP 列逐条一致
```

- `DomainError(code, message, details={})`；便捷子类：`NotFound(resource, id)`、`ValidationError(errors: list[FieldError])`、`PreconditionFailed(code)`（所有 409 族）、`VisibilityDenied`、`ProviderError(code, provider)`。
- 映射表放在 kernel 而不是 server 的理由：AC-KER-03 要求"枚举与登记一一对应"的测试只在一处比对；server 只消费该表生成 problem+json。
- 单元测试 `T-KER-03`：`set(ErrorCode) == 从 04-errors.md 解析出的 code 集合`（测试读取设计文档的表格，防止文档与代码漂移），且 `HTTP_STATUS_BY_CODE` 键集合 == `set(ErrorCode)`。

### 4.4 领域事件与总线

```python
@dataclass(frozen=True, kw_only=True)
class DomainEvent:
    event_id: str = field(default_factory=lambda: new_id("dev"))   # 前缀 dev 仅内部用，不进 03 的前缀表
    occurred_at: datetime
    name: ClassVar[str]                                            # 与 SSE 事件名同源，如 "act.committed"
```

事件清单（`05-cross-cutting.md §4`），字段用 id 引用，**不携带实体对象**（订阅者按需重查，避免事件成为跨上下文的实体依赖）：

| 事件 | 字段 | 发布者 |
|---|---|---|
| `ActOpened` / `ActCommitted` / `ActDiscarded` | `channel_id, branch_id, act_id` | timeline |
| `RunStarted` / `RunSucceeded` / `RunFailed(error_code)` / `RunCancelled` | `channel_id, branch_id, act_id, run_id` | rehearsal |
| `RunProgressed` | `run_id, phase_index, round, seat_id` | rehearsal |
| `RunAwaitingHuman` | `run_id, seat_id` | rehearsal |
| `EventAppended` | `channel_id, act_id, event_id, sub_channel_id?, audience_seat_ids` | channel |
| `SubChannelOpened` / `SubChannelClosed(summary_event_id?)` | `channel_id, act_id, sub_channel_id, member_seat_ids` | channel |
| `SummaryReady` | `act_id` | rehearsal |
| `CandidateDecided` | `act_id, candidate_id, status` | curation |
| `ConflictResolved` | `channel_id, conflict_id, choice` | curation |
| `FactCreated` / `FactTerminated` | `world_id, fact_id, layer, knowledge_scope, known_by, (termination_id)` | world / curation |
| `BranchCreated` | `channel_id, branch_id, forked_from_act_id` | timeline |
| `CanonChanged` | `channel_id, branch_id` | timeline |
| `ReminderRaised` | `channel_id, act_id, reminder_id` | insight |
| `UsageRecorded` | `channel_id?, branch_id?, act_id?, run_id?, cost_usd_micros` | llm |
| `ExportReady` | `export_id` | export |
| `ImportProgressed` | `import_id, done, total, stage` | import |
| `SeatChanged` | `channel_id, seat_id` | channel |

`InProcessEventBus`：
- `subscribe` 按精确类型登记；返回取消函数。
- `publish` 同步逐个调用；**订阅者异常被捕获并记日志，不向发布者传播**（事务已提交，不能因广播失败回滚）。
- 派发时机由 store 的事务边界决定（D-056）：用例内 `repos.collect(e)` → 最外层 `@transaction` / `transaction_scope()` `COMMIT` 成功 → `bus.publish(collected)` → 再跑 post-commit 钩子；事务回滚则丢弃（AC-KER-02）。待派发事件暂存在 store 的 contextvar 里；kernel 仍保留 `BufferedCollector`（list），store 已不用它。

### 4.5 分页

`Cursor` = 末项 id 的 URL-safe base64（含前缀，便于校验）；`decode_cursor(s, expected: type[Id])`。`Page[T] = (items: list[T], next_cursor: str | None)`。ULID 单调 ⇒ `WHERE id > :cursor ORDER BY id LIMIT :limit+1` 即可稳定分页。

### 4.6 文本工具（零 LLM）

`normalize_statement(s: str) -> str`：
1. Unicode NFKC；全角标点 → 半角；
2. 去首尾空白、折叠连续空白为单空格；
3. 去掉句末终止符（`。．.！!？?`）；
4. 拉丁字母小写；CJK 不变。
`statement_hash(s) = sha256(normalize_statement(s)).hexdigest()[:32]`——无结构 fact 参与对照集合差的键（`03-domain-model.md §11.11`）。

`find_mentions(text: str, lexicon: Mapping[str, EntityId]) -> list[Mention]`：
- 词表 = 所有实体的 `name` 与 `aliases`（调用方拼装，kernel 不知实体）。
- 按表面形式**长度降序**构建 Aho-Corasick 自动机（或 ≤ 200 词时直接多模式扫描）；重叠命中取**最长匹配**，同长取先出现。
- CJK 表面形式不要求词边界；纯拉丁 / 数字表面形式要求两侧非字母数字（防 "Ann" 命中 "Anna"）。
- 大小写：拉丁按 casefold 比较；CJK 精确。
- 复杂度 O(len(text) + 命中数)；单幕上千字、几十个实体在毫秒级。
- 单元测试 `T-KER-06`：`「张师傅」` 命中别名；`张三丰` 词表含 `张三` 与 `张三丰` 时只命中 `张三丰`。

### 4.7 金额

`UsdMicros`；`cost_from_tokens(tokens: int, price_per_million: UsdMicros) -> UsdMicros = (tokens * price + 500_000) // 1_000_000`（四舍五入到微单位，整数运算）。汇率换算不在后端做（D-022）。

### 4.8 配置

分层：**Pydantic 字段缺省 < 多个 YAML 文件（按顺序合并）< `FIRESIDE_<SECTION>__<KEY>` 环境变量 < 显式 overrides**。

- `load_config(Model, paths=None, *, home=None, overrides=None) -> Model`：Dynaconf 加载后交给 Pydantic 校验；各包在 `config.py` 定义配置段，组合根 `FiresideConfig` 汇总。
- 显式 `paths` 或 `FIRESIDE_CONFIG` 指定文件 / 目录；否则依次读取 `$FIRESIDE_HOME/config.yaml`、`$FIRESIDE_HOME/config.d/`、`./config/`。目录中的 `.yaml` / `.yml` 按文件名排序。CLI 用 `fireside -c a.yaml -c dir/ …`。
- 嵌套环境变量例如 `FIRESIDE_SERVER__PORT=9000`、`FIRESIDE_SERVER__TOKEN=<token>`；加载 / 类型错误转为 `E_VALIDATION`，包含文件或字段信息。
- `serve` 首次写出的模板来自 `fireside_server.config.write_template`；kernel 只负责读取。密钥存 `$FIRESIDE_HOME/secrets.yaml` 或提供方环境变量，由 `fireside_llm.SecretsStore` 管理（§4.9 见 `02-llm.md`）。

### 4.9 上下文与日志

- `context.py`：`trace_id: ContextVar[str | None]`、`request_id: ContextVar[str | None]`；server 中间件设置，后台任务在启动时拷贝上下文。
- 标准库 `logging.getLogger(__name__)` 不配置 handler / level；`redaction.py` 的 `Redactor.register` 与 `RedactingFilter` 可脱敏已登记密钥。JSON lines 与落盘需由入口配置，示例见 `backend/README.md`，不是 kernel 自动输出。

## 5. 关键流程

### 5.1 用例内发布事件

```mermaid
sequenceDiagram
  participant UC as 用例(application)
  participant TX as store @transaction / transaction_scope()
  participant Col as 待派发事件(contextvar)
  participant Bus as InProcessEventBus
  participant Sub as 订阅者(SSE 广播器 / insight)
  TX->>TX: BEGIN IMMEDIATE（最外层）
  TX->>UC: await use_case(repos, ...)
  UC->>UC: 领域操作
  UC->>Col: repos.collect(ActCommitted)
  UC-->>TX: 返回
  TX->>TX: COMMIT
  TX->>Bus: publish(待派发事件)
  Bus->>Sub: handler(ActCommitted)
  TX->>TX: post-commit 钩子
  Note over Bus,Sub: 订阅者异常只记日志
  Note over TX: 若 COMMIT 失败 / 回滚 → 待派发事件被丢弃
```

### 5.2 配置解析

```mermaid
flowchart LR
  D[内置缺省] --> T[多个 YAML 按序覆盖] --> E[FIRESIDE_* 环境变量覆盖] --> C[Pydantic FiresideConfig]
  C --> S1[ServerConfig]
  C --> S2[LlmConfig]
  C --> S3[PolicyConfig]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 系统时钟回拨 | ULID 用上次时间戳与单调随机递增，字符串序仍单调；`now()` 不受影响 |
| 同毫秒生成 > 2^80 个 id | 不可能；单调递增溢出时抛 `RuntimeError`（理论路径）|
| `parse_id` 前缀不符 | `E_VALIDATION`，details 含 `expected_prefix` |
| 订阅者抛异常 | 记 `error` 日志，继续派发后续订阅者 |
| 配置文件语法错误 | `load_config` 抛 `E_VALIDATION` 并带行号；`fireside doctor` 显示 |
| 环境变量类型不匹配 | 同上 |
| `find_mentions` 词表为空 | 返回空列表，不报错 |
| 词表中有空字符串 / 单字符别名 | 空串丢弃；单字符 CJK 别名允许但由调用方决定是否启用（insight 缺省过滤长度 < 2 的别名以降噪）|
| `HTTP_STATUS_BY_CODE` 缺项 | 启动自检（`T-KER-03` 在导入时也断言）失败 |

## 7. 验收与测试

守护的不变式：**INV-6**（类型化 id 防止跨实体误传）、**INV-9**（V-9a 合同覆盖 kernel）、支撑 **INV-2**（`FrozenClock` 让纯函数测试可重复）。

| 验收 | 测试 |
|---|---|
| AC-KER-01 | `T-KER-01` 前缀、长度（前缀 + 下划线 + 26 位）与单调性；`backend/tests/test_id_type_safety.py` 已提供跨资源 ID 误传负例和正确返回契约，Service / port / 仓储边界与显式全源 Pyrefly 配合守护|
| AC-KER-02 | `T-KER-04` 用临时库（`make_env`）开 `transaction_scope()`：collect 后抛异常回滚 → 订阅者未调用；正常提交 → 调用一次且顺序保持 |
| AC-KER-03 | `T-KER-03` 枚举 ↔ 文档表 ↔ 状态映射三方一致 |
| — | `T-KER-05` `normalize_statement` 幂等、全半角等价、句末标点无关 |
| — | `T-KER-06` `find_mentions` 最长匹配、CJK 无边界、拉丁需边界、重叠处理（属性测试：随机插入词表项到随机文本，命中集合正确）|
| — | `T-KER-07` `cost_from_tokens` 四舍五入与大数不溢出 |
| — | `T-KER-08` 配置分层：env 覆盖 YAML 覆盖缺省；错误类型报 `E_VALIDATION` |
| — | `T-KER-09` `Redactor` 登记后日志全文不含明文 |
| 架构 | AST 架构约束目标：kernel 不 import 任何 `fireside_*`、`sqlite3`、`httpx`、`anthropic`、`openai` |
