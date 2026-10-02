# 后端实现约定（实施期）

本文件把 `design/` 的设计落成**代码层面的统一约定**，并钉死跨包接口，让各包可以并行实现。
设计依据始终是 `design/`；这里只补充"怎么写代码"。

## 0. 布局

- 新设计的 19 个包在 `backend/libs/fireside-<ctx>/src/fireside_<ctx>/`（`backend/packages/` 是旧 MVP 代码，**不是** workspace 成员，不要 import、不要修改）。
- 每个领域包：`domain/`（实体、值对象、纯函数、`ports.py`）、`application/`（用例）、`config.py`（本包配置段的 Pydantic 模型，可选）、`__init__.py`（公开 API）。
- 测试：`backend/libs/fireside-<ctx>/tests/test_*.py`；跨包集成测试在 `backend/tests/`。
- 运行：`cd backend && uv sync && uv run pytest -q`。

## 1. 硬性要求（用户指定）

1. **日志**：每个模块 `logger = logging.getLogger(__name__)`；**不得**配置 handler / level / basicConfig（入口自行配置）。多打日志：用例入口与结果（info，带 id）、降级 / 回退（warning）、细节（debug）、异常（exception）。
2. **配置**：Dynaconf + 多个 YAML 文件 + Pydantic。加载器在 `fireside_kernel.config`（`load_config(model, paths)`）。各包在 `config.py` 定义本包配置段 `XxxConfig(BaseModel)`，**所有字段有缺省值**；根模型 `FiresideConfig` 在 `fireside_server.config` 汇总（键名 = 段名，如 `llm:` `mediagen:` `media:` `memory:` `insight:` `export:` `import_:` → YAML 键 `import`）。领域代码只接收已构造好的配置对象，不自己读文件 / 环境变量。

## 2. 代码约定

- Python ≥ 3.12，`from __future__ import annotations`，类型标注齐全。
- **领域实体 = `@dataclass(frozen=True, kw_only=True)`**；列表字段用 `tuple[...]`；修改用 `dataclasses.replace`。时间是 aware UTC `datetime`（`uow.clock.now()`）。
- pydantic 只用于：配置模型、LLM 受限输出 schema、server DTO。store 用 `fireside_store.codec`（pydantic `TypeAdapter`）做 dataclass ↔ JSON。
- id：`fireside_kernel.ids.new_<x>_id()`；错误：抛 `fireside_kernel.errors` 的 `DomainError` 及子类（`NotFound`、`ValidationError`、`PreconditionFailed(ErrorCode.X, msg, details)`、`VisibilityDenied`、`ProviderError`、`Immutable`）。用户可见文案用中文且避开 `design/00-foundation/06-glossary.md §7` 禁用词。
- 领域事件：`fireside_kernel.events` 中已定义全部事件类；用例内 `uow.collect(Evt(...))`，提交后由 UoW 派发。
- **同步**：整个应用层是同步代码；后台任务由 server 在线程中执行。不要写 async。

## 3. 事务（UoW）约定 —— 最重要

- **用例从不自己开事务**：签名是 `def use_case(uow, ..., *, kw...)`，第一个参数是 UoW；组合根负责 `with uow_factory() as uow: ...; uow.commit()`。这样跨包编排天然在同一事务内。
- `uow` 提供：`uow.clock`、`uow.collect(event)`、以及按属性名懒加载的仓储（完整清单见 `fireside_store/uow.py::REPOSITORIES`）。各包在 `domain/ports.py` 用 `Protocol` 声明自己需要的 uow 属性（结构化子类型）。
- **写事务必须短**：持进程内写锁。**任何模型调用（LLM / 图像 / 音频）都不得发生在写 UoW 内**。需要"读 → 调模型 → 写"的流程：只读 UoW（`uow_factory(readonly=True)`）读数据并关闭 → 调模型 → 新开写 UoW 写结果。账本与缓存由各自的独立短事务写入（见 §5）。
- 仓储实现在 `fireside_store/repos/<ctx>.py`，类名见 `REPOSITORIES`，构造签名 `Cls(conn: sqlite3.Connection, uow)`，继承 `fireside_store.repos.base.SqliteRepo`；不 commit。sqlite 错误会被 UoW 代理翻译成 `DomainError`。
- schema 已全部写在 `fireside_store/migrations/0001_init.sql`（核心表完整列；作业 / 元数据表 = 索引列 + `data_json`）。**需要新表 / 新列时新增 `0002_<name>.sql` 等文件**（多个 agent 并行时用各自唯一的编号段：llm/mediagen 用 0010–0019，curation/adjudication/access 0020–0029，memory/insight 0030–0039，export/import/samples 0040–0049，media 0050–0059，rehearsal/server 0060–0069，agents 0070–0079），不要修改 0001。

## 4. 已实现的基础（可直接使用）

- `fireside_kernel`：ids / clock / errors / events / text（`normalize_statement` `statement_hash` `normalize_name` `find_mentions` `act_no_zh` `cn_number`）/ money / paging / triple（`Triple`）/ blobs（`BlobStore` 端口）/ config / redaction / uow 端口。
- `fireside_world`：`domain.model`（World / Entity / CharacterProfile / Fact / FactTermination / Knowledge / Provenance / FactDraft）、`domain.predicates`、`domain.effective`、`domain.graph`；`application.worlds|entities|facts|queries`（如 `facts.create_fact(uow, FactDraft)`、`facts.terminate_fact(uow, fact_id, act_id=, cause=, cause_ref=)`、`facts.revise_fact`、`facts.retract_fact`、`queries.effective_facts_query(uow, world_id, channel_id, act_id)`、`queries.effective_on_lineage(uow, world_id, channel_id, lineage)`、`queries.facts_known_on_lineage(...)`、`queries.module_facts_query(uow, world_id)`、`entities.mention_index(uow, world_id) -> NameTable(.find(text) / .lexicon)`、`entities.is_active_character`）。
- `fireside_timeline`：`application.service`（`ensure_timeline` `open_draft(uow, branch_id, reason=)` `commit_check` `commit_apply` `discard` `branch_from` `redraft` `set_canon` `update_branch` `lineage` `branch_lineage` `fork_point` `act_at_depth` `timeline_structure` `get_act` `get_branch` `head_act_id`）。`uow.acts.lineage_ids(act_id)`、`uow.acts.depth_of(ids)`、`uow.acts.status_of(act_id)`。
- `fireside_channel`：`domain.model`（Channel / ChannelSettings / Seat / Occupant / SubChannel / Event / Author / Content / ActCast）、`domain.permissions`、`domain.rules`；`application.channels|events|queries`（`append_event(uow, cast_provider, channel_id=, act_id=, kind=, author=, content=, sub_channel_id=, run_id=)`、`open_sub_channel`、`ensure_sub_channel`、`close_sub_channel`、`close_all_open_sub_channels`、`delete_run_events`、`purge_draft`、`queries.visible_events(uow, seat_id, act_ids, upto)`、`queries.author_view_events(uow, act_ids)`）。`cast_provider` 实现 `cast(act_id) -> ActCast`（由 rehearsal 提供 `fireside_rehearsal.application.cast.UowCastProvider(uow)`）；`probe` 实现 `EntityProbe`（`fireside_world` 侧：`fireside_rehearsal.application.cast.UowEntityProbe(uow)`）。
- `fireside_store`：`Database`、`UnitOfWorkFactory`、`codec`、`repos/world|timeline|channel`。

## 5. 钉死的跨包接口（各负责人必须按此签名实现）

### 5.1 `fireside_llm`（负责：llm agent）
```python
from fireside_llm import Gateway, Message, CallContext, Purpose, Tier, Usage, ModelSpec, Quote, QuotePlan, QuoteItem
Message(role: Literal["system","user","assistant"], content: str)
CallContext(world_id=None, channel_id=None, branch_id=None, act_id=None, run_id=None, seat_id=None, job_id=None,
            is_key_act=False, model_override: str | None = None, tier_overrides: Mapping[str, str] | None = None)
class Gateway:   # 同步
    def call(self, purpose: Purpose | str, messages: Sequence[Message], *, ctx: CallContext,
             output_schema: type[BaseModel] | None = None, max_tokens: int | None = None,
             temperature: float | None = None, timeout_s: float | None = None) -> tuple[Any, Usage]
             # output_schema 给出 → 返回 schema 实例；否则 str
    def embed(self, texts: Sequence[str], *, ctx: CallContext) -> list[list[float]]
    def resolve_model(self, purpose, ctx) -> ModelSpec
    def estimate_tokens(self, text: str, model_id: str | None = None) -> int
    def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote          # 零模型调用
fireside_llm.counters.llm_call_count: ContextVar[int]
fireside_llm.testing.TestProviderControl  # forbid_all_calls() / allow_all() / fail_on_call(n) / invalid_output_on_call(n) / reset()
fireside_llm.build_gateway(config: LlmConfig, *, uow_factory, clock, secrets: SecretsStore) -> Gateway
```
账本：网关每次调用（成败都记）用 `uow_factory()` 开一个**独立短事务**写 `uow.usage.add(UsageRecord)` 并 `collect(UsageRecorded)`。`uow.usage` 还提供 `aggregate(**filters) -> UsageAggregate`、`sum_by_run(run_id)`、`recent_by_purpose(purpose, channel_id, limit)`。

### 5.2 `fireside_memory`（负责：memory/insight agent）
```python
HydrationService(gateway: Gateway, cache: CacheStore, *, config: MemoryConfig)   # 或注入 Distiller/Monologuer/Compactor 替身
  .hydrate(uow, seat_id, act_id, upto_seq: int | None, budget: Budget, attribution: CallContext) -> HydratedContext
  .estimate(uow, seat_id, act_id, budget: Budget) -> HydrationEstimate        # 零模型调用
  .prewarm(uow, act_id, attribution: CallContext) -> int
HydratedContext.as_text() -> str；字段：profile_block, known_facts, beliefs, memory_segments, recent_raw_events, meta
Budget(model_id: str, context_window: int, reserve_for_output: int = 1024, facts_share: float = 0.25, near_segments: int = 3)
CacheStore: get(key: str) -> str | None; put(key: str, value: str, act_id: str | None = None) -> None
  —— store 实现 fireside_store.repos.caches.SqliteCacheStore(uow_factory, table="distill_cache"|"monologue_cache")，自己开短事务
```
hydrate 可以在**只读** UoW 中调用（缓存写入走 CacheStore 自己的短事务）。

### 5.3 `fireside_curation`（负责：curation agent）
```python
CandidateDraft(statement: str, structured: Triple | None, gate1_reason: str, source_event_ids: tuple[str, ...])
register_candidates(uow, act_id, drafts, *, semantic_enabled=False, judge=None, retrieval=None) -> list[FactCandidate]
materialize_adopted(uow, act_id) -> Materialized(facts=[...], terminations=[...])
clear_act_decisions(uow, act_id, *, keep_picked: bool) -> None
default_layer(author_role) / author_role_of(events) / default_known_by(events, seat_entity_map)   # 纯函数
adopt / discard / resolve / pick / promote / revise / retract / annotations CRUD / list_candidates / list_conflicts
```
供他包读取的仓储方法：`uow.candidates.list_for_act(act_id)`、`uow.annotations.open_threads(channel_id)`、`uow.annotations.for_acts(channel_id, act_ids)`、`uow.conflicts.open_for_lineage(channel_id, act_ids) -> list[str]`、`uow.conflicts.list_for_act(act_id)`。

### 5.4 `fireside_insight`（负责：memory/insight agent）
`pre_act_reminders(uow, act_id)`、`post_act_reminders(uow, act_id)`、`dismiss_reminder` / `use_reminder`、`list_reminders(uow, act_id)`、`compare(uow, channel_id, a, b)`、`diagnostics(uow, channel_id, branch_id, *, ooc_classifier=None)`、`dead_facts(uow, world_id, branch_id)`、`fold(uow, channel_id, branch_ids, *, rewriter=None)`。
读 rehearsal 数据：`uow.act_records.present_seat_ids(act_id) -> list[str]`、`uow.act_records.direction_text(act_id) -> str | None`、`uow.fact_refs.invoked_in(act_ids)`。

### 5.5 `fireside_adjudication`（负责：curation agent）
```python
CheckRequest(actor_seat_id, skill, intent, difficulty: int | str | None = None, modifiers: tuple[Modifier,...] = (), target_entity_id=None)
adjudicate(uow, cast_provider, probe, *, channel_id, act_id, request: CheckRequest, rng: Rng, engine_name=None,
           registry=DEFAULT_ENGINES, reveal="margin_band", run_id=None) -> Adjudication(result, process_event_id, result_event_id)
manual_adjudicate(uow, cast_provider, probe, *, channel_id, act_id, actor_seat_id, intent, success, note, reveal=...) -> Adjudication
SeededRng(seed)
```
矩阵 `adjudication=off` → 抛 `PreconditionFailed(E_PERMISSION_MATRIX)`。

### 5.6 `fireside_access`（负责：curation agent）
`resolve_view(uow, *, principal, as_seat, channel_id) -> ViewContext`、`capabilities(view)`、`require(view, cap)`、`redaction(view)`、`should_deliver(view, rule)`、`ensure_owner(uow) -> Principal`、`InviteService`（create / claim / revoke）、`startup_guard(bind, token)`。

### 5.7 `fireside_export` / `fireside_import` / `fireside_samples`（负责：transfer agent）
- export 读 rehearsal 数据：`uow.act_records.export_view(act_ids) -> dict[act_id, {"direction": dict|None, "present_seat_ids": list, "summary": dict|None, "usage": dict, "is_key_act": bool, "kind": str}]`。
- export 读素材：`uow.media_assets.assets_for_export(world_id: str, *, act_ids: Sequence[str] = (), channel_id: str | None = None, include: "none"|"uploaded_only"|"all") -> list[dict]`（每项 = `30-contracts/03 §7` 的 asset 条目 + `"blob_ref"`）。
- import 还原素材：端口 `AssetRestorer.restore(uow, world_id, asset: dict, data: bytes | None, *, import_job_id: str, id_remap: Mapping[str,str]) -> str | None`，由 `fireside_media.application.restore.restore_imported_asset` 实现（签名同上，外加首个参数 `blobs: BlobStore`，server 用 functools.partial 绑定）。
- `fireside_export.schema.validate_exchange(doc) -> list[SchemaError]` 是 schema 的唯一发布点；import 通过端口使用（server 注入）。
- `fireside_samples.list_samples() / load(name) -> SampleBundle`。

### 5.8 `fireside_media` / `fireside_mediagen`（负责：media agent / llm agent）
- `fireside_store.files.blobs.LocalFsBlobStore(root)` 实现 `kernel.BlobStore`（media agent）。
- `fireside_mediagen.build_media_gateway(config, *, uow_factory, clock, secrets) -> MediaGateway`（同步 `generate(req, on_progress=None)`、`quote(...)`、`catalog`）。

### 5.9 `fireside_rehearsal` 的仓储（负责：主线）
`uow.act_records`：`get(act_id) -> ActRecord | None`、`save(record)`、`present_seat_ids(act_id)`、`direction_text(act_id)`、`export_view(act_ids)`；`uow.runs`；`uow.advance_tasks`。

## 6. 测试

- 用 `fireside_store.testing.make_env()` / `seed(env, preset=...)`（内存库 + 灰港小世界 + 剧本 + 首幕草稿与 ActRecord），或 `Database(":memory:")` + `migrate()` + `UnitOfWorkFactory(db, clock=FrozenClock())`；模型一律用 `fireside_llm` 的 `test` 提供方（离线、确定性）。在 llm 包完成前，可在测试里用最小的假 Gateway（实现 §5.1 的 `call` 签名）。
- 每个包至少覆盖其设计文档 §7 中的核心验收项（AC-xxx），以集成测试为主。

## 6. Agent 层（design/10-backend/20-agents.md）

- 文本补全一律经 pydantic-ai（`fireside_llm._pai`）；`pydantic_ai.models.*` / `pydantic_ai.providers` 只在 `fireside_llm` 里 import（架构测试）。
- 需要工具 / 多步的调用用 `async with gateway.metered(purpose, ctx, output_model=...) as m:` + `pydantic_ai.Agent(m.model, ...)`；一个会话 = 账本一条。无工具的单次调用继续用 `gateway.call()`（同步）/ `acall()`（异步）。
- 工具一律 `async def`（pydantic-ai 禁止在同步工具里再起同步运行）；只读，数据只经 `SeatLens` / `AuthorLens`。
- 不开模型 thinking（`MeteredModel` 强制 `thinking=False`）；角色的念头走 `inner_monologue` 工具与同名事件。
- 实例一次性：`AgentHost.actor(channel_id, seat_id)` 等每次按档案现场构造，不要缓存实例对象。
