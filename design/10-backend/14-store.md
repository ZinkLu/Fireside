# 14 · fireside-store（持久化）

## 1. 职责与边界

**职责**：全部领域包仓储端口的 SQLite 实现、单一 schema 与迁移（Alembic）、会话与事务边界（contextvar 会话 + `@transaction` / `transaction_scope()`，D-056；取代旧的 UnitOfWork）、跨上下文查询（血统 × 设定 × 可见事件）、全文与向量检索、派生缓存表、启动恢复、备份；以及**本机文件适配器**：`kernel.BlobStore` 的内容寻址实现（素材）与 `export.ArtifactStore`（导出产物）。它是 D-002 "持久化集中一处"、D-021 "不变式下沉到数据库" 与 D-043 "二进制内容寻址落文件、元数据落库" 的落点。

**边界**：
- 依赖所有领域包的 `domain`（实现其 `Protocol`），**不被任何领域包依赖**；`server` / `cli` 通过依赖注入拿到实现。
- 不含业务规则：`commit()` 的前置条件由 `timeline` 判定，store 只保证原子性与不可变约束；效果是双保险——即使应用层有 bug，触发器也拒绝改写定稿内容（INV-6）。
- 单文件 SQLite（`$FIRESIDE_HOME/fireside.db`），WAL 模式；不支持多进程写（D-001）。二进制内容**不进库**：`$FIRESIDE_HOME/blobs/` 按 sha256 内容寻址（§4.13），库里只存 `blob_ref`。
- 缓存表（蒸馏 / 独白 / 嵌入 / 派生）全部可清空重建（INV-7）。

## 2. 领域模型（持久化视角）

存储的是 `03-domain-model.md` 的全部实体，按上下文分组为 40 张表。**资产表只有三张**：`facts`（含终止 `fact_terminations`）与 `events`；其余是结构（acts / branches）、运行态（runs）、决策与元数据（candidates / conflicts / reminders / annotations）、账本、缓存、作业、访问、设置、**素材与附件**（`media_*`，V-4a 白名单的第四类）。

```mermaid
erDiagram
  worlds ||--o{ entities : has
  entities ||--o| character_profiles : profile
  worlds ||--o{ facts : has
  facts ||--o{ fact_knowledge : known_by
  facts ||--o{ fact_terminations : terminated_by
  facts ||--o{ fact_references : referenced_in
  worlds ||--o{ channels : has
  channels ||--o{ seats : has
  channels ||--|| timelines : has
  channels ||--o{ acts : has
  channels ||--o{ branches : has
  acts ||--o{ acts : parent
  acts ||--|| act_records : content
  acts ||--o{ runs : runs
  acts ||--o{ sub_channels : attached
  sub_channels ||--o{ sub_channel_members : members
  acts ||--o{ events : born_in
  events ||--o{ event_audience : audience
  acts ||--o{ fact_candidates : proposes
  fact_candidates ||--o{ conflicts : conflicts_with
  acts ||--o{ reminders : has
  channels ||--o{ annotations : has
  runs ||--o{ llm_usage : consumed
  channels ||--o{ invites : invites
  principals ||--o{ sessions : has
  worlds ||--o{ media_assets : library
  media_assets ||--o{ media_bindings : bound
  worlds ||--o{ media_style_presets : styles
  worlds ||--o{ media_generations : jobs
  media_generations ||--o{ media_assets : produced
```

## 3. 端口

### 3.1 依赖

`fireside_kernel`（`Clock`、`DomainEvent`、`EventBus`、`Repositories`、`ErrorCode`、`context.write_transaction`）；SQLAlchemy 2 异步 ORM + `aiosqlite`（运行期）；Alembic（迁移）；标准库 `sqlite3`（迁移 / 备份 / 体检等维护操作，在线程里跑）；可选扩展 `sqlite-vec` 已通过 `vector` extra 接入。

### 3.2 提供（D-056：SQLAlchemy 2 异步 ORM，照 puzle-apps）

```python
# 会话与事务（fireside_store.orm）
setup_db(engine, *, bus, clock)                 # 进程启动时一次（Database.bind 调用）
get_current_session() -> AsyncSession           # 当前 asyncio 任务的会话（contextvar）；没有就新建，任务结束自动关闭
@transaction / transaction_scope()             # 写事务边界：BEGIN IMMEDIATE；嵌套并入外层；最外层提交后派发领域事件、执行 post-commit 钩子
collect_event(event)                            # 事务内收集领域事件（经 SqlRepositories.collect 调用）

# 仓储容器（进程级单例，作为用例的第一个参数 repos）
class SqlRepositories:
    clock: Clock
    def collect(self, event: DomainEvent) -> None: ...
    worlds: SqlWorldRepository; entities: SqlEntityRepository; facts: SqlFactRepository
    terminations: SqlTerminationRepository; fact_refs: SqlFactReferenceRepository
    channels / seats / sub_channels / events; timelines / acts / branches; act_records / runs / advance_tasks
    candidates / conflicts / annotations; reminders; usage / embedding_cache; distill_cache / monologue_cache / derived_cache
    exports / imports; media_assets / media_bindings / style_presets / generations; principals / sessions / invites
    agent_profiles / agent_traces; settings / sample_installs

# 实体（fireside_store.entities）：MappedAsDataclass + DeclarativeBase；时间列 UtcDateTime，JSON 列 JsonOf(T)（有类型）
# 仓储基类（fireside_store.orm.repository）：BaseEntityRepository[XxxEntity]，只返回领域对象

class Database:
    async def migrate(self) -> MigrationReport: ...        # Alembic（fireside_store/schema）；旧库先补齐再 stamp 基线
    def bind(self, *, bus, clock) -> Database: ...         # 设为进程当前库
    async def backup(self, to=None) -> Path: ...           # 维护操作：同步 sqlite3 在线程里跑
    async def restore(self, source) -> None: ...
    async def integrity_check(self) -> list[str]: ...
    async def clear_caches(self) -> None: ...

class BlobStore(Protocol): ...            # kernel 定义（19-media.md §2.6）；本包 LocalFsBlobStore 实现，不在事务内（文件无事务）
class ImageProbe(Protocol): ...           # Pillow 实现：探测尺寸、缩略图、去 EXIF（在线程里跑）
class AudioProbe(Protocol): ...           # 标准库 wave / mutagen：探测时长与 mime
```

仓储 `Protocol` 的**定义**在各领域包（名字以各模块文档为准）；store 的实现类命名 `Sql<Name>Repository`。若模块文档的端口名与上表不同，以模块文档为准、此处实现类跟随改名（协调点）。

**跨上下文只读查询端口**（数据属于某个上下文、由另一个上下文声明为端口、在此实现，是 A5"跨上下文用 id 与表"的落点）：`LineageProvider` / `LineageQuery`（timeline → 众包）、`EffectiveFactsQuery` `FactsKnownQuery` `ModuleFactsQuery` `EntityQuery` `WorldRevisionQuery`（world 数据）、`VisibleEventsQuery` `AuthorViewEventsQuery` `PermissionQuery` `SeatQuery`（channel 数据）、`ActRecordQuery` `ActDirectionQuery` `ActCastProvider` 的持久化读侧（rehearsal 数据；`ActCastProvider` 本身由 rehearsal 实现）、`FactReferencesQuery` `OpenConflictsQuery` `AnnotationQuery`（rehearsal / curation 数据）、`ArtifactStore`（export 产物落盘）、`AssetQuery`（export 读素材清单与绑定）、`AssetRestorer`（import 还原素材：写 `media_assets` + `BlobStore`）、`ActSceneQuery`（media 组装场景描述：act.scene + 在场 + 方向一句话）、`MediaReferenceQuery`（media 引用扫描：`entities.avatar_ref` / `principals.avatar_ref` / `media_bindings` / `media_style_presets.reference_asset_ids_json`）、`MediaVisibilityQuery`（media 角色视图可见集合，`19-media.md §4.6` 的 SQL 形态）、`CacheStore` `EmbeddingCacheReader`（缓存表）。

## 4. 内部结构与算法

```
fireside_store/
├── orm/               engine.py（异步引擎、PRAGMA、BEGIN IMMEDIATE）· session.py（contextvar 会话、事件暂存、post-commit 钩子）· transaction.py（@transaction / transaction_scope）· repository.py（BaseEntityRepository）· errors.py（DB 异常 → DomainError）· types.py（UtcDateTime / JsonOf）· base.py
├── entities/          每上下文一个模块：MappedAsDataclass 实体（表结构写在 Python 里）
├── schema/            Alembic：env.py · versions/0001_baseline.py（执行 baseline/schema.sql）· 之后的修订只追加
├── database.py        Database：migrate / bind / backup / restore / integrity_check / clear_caches
├── repositories.py    SqlRepositories（进程级仓储容器，用例首参 repos）
├── legacy_migrations.py + migrations/   旧 .sql 迁移器（0001 / 0040 / 0070），只用于把旧库补齐后 stamp 基线；不再新增
├── testing.py         make_env / seed（各包测试共享）
├── repos/             每上下文一个模块：world.py channel.py timeline.py rehearsal.py curation.py insight.py llm.py export.py import_.py media.py access.py settings.py caches.py
├── files/             blobs.py（LocalFsBlobStore）· artifacts.py（ArtifactStore）· probes.py（ImageProbe / AudioProbe）
└── codec.py           dataclass ↔ JSON（frozen dataclass 序列化约定）
```

### 4.1 连接与 PRAGMA

运行期用 SQLAlchemy 异步引擎（`aiosqlite`，连接池由 SQLAlchemy 管理）；每个 asyncio 任务一个会话（contextvar，§4.9），写事务在 SQLite 层天然串行（单写者 + `busy_timeout`）。驱动的隐式事务关掉（`isolation_level=None`），事务由引擎的 `begin` 事件显式发起。迁移、备份、体检等维护操作用同步 `sqlite3` 在线程里跑（`asyncio.to_thread`）。（D-056 之前是同步 `sqlite3` + 每个 UoW 一条连接、固定在线程池的一个线程，已被取代。）

```sql
PRAGMA journal_mode = WAL;  PRAGMA synchronous = NORMAL;  PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000; PRAGMA temp_store = MEMORY;   PRAGMA recursive_triggers = ON;
```

写事务一律 `BEGIN IMMEDIATE`（AC-STO-05：避免读→写锁升级导致 `SQLITE_BUSY` 死锁）；只读路径不开事务（逐语句自动提交，语义同 Postgres 的 READ COMMITTED）。理由：WAL 下 `BEGIN DEFERRED` 在首条 SELECT 时钉住快照，长寿命任务（实时广播器与连接、推演、连推）在会话结束前看不到其他任务的提交。

### 4.2 通用约定

- 主键：`TEXT` 带前缀 ULID；所有表保留隐式 `rowid`（FTS5 外部内容表需要）。
- 时间：`TEXT` ISO-8601 UTC。
- JSON 列：`TEXT` + `CHECK (json_valid(col))`；结构化三元组用 **生成列** 拆出可索引字段。
- 枚举：`TEXT` + `CHECK (col IN (...))`。
- 外键：`ON DELETE RESTRICT` 缺省；显式标注的从表用 `CASCADE`。
- 触发器名：`trg_<table>_<event>_<rule>`；RAISE 消息统一 `ERR:E_IMMUTABLE:<table>`，由 `orm/errors.py` 的 `translate_db_error` 转成 `DomainError(E_ACT_NOT_DRAFT)`（对定稿内容的写尝试在领域语义上就是"不是草稿"）。

### 4.3 表清单（schema v1）

下表列 `列 类型 约束`；`*` 主键；`→` 外键；`gen` 生成列；`idx` 索引。

**元 / 设置**

| 表 | 列 |
|---|---|
| `alembic_version` | `version_num* TEXT`（Alembic 维护；D-056 之前是 `schema_migrations(version* INTEGER, name TEXT, applied_at TEXT)`，旧库升级后保留不再写入）|
| `settings` | `key* TEXT`，`value_json TEXT CHECK json_valid`，`updated_at TEXT`。键：`preferences`、`routing`、`media_routing`、`providers`（历史/扩展键；设置页端点当前写独立 `provider-settings.yaml`）、`policy_overrides`、`catalog_overrides`、`media_catalog_overrides` |

**world**

| 表 | 列 |
|---|---|
| `worlds` | `id*`，`name NOT NULL`，`description`，`origin_kind CHECK IN ('blank','sample','imported','forked')`，`origin_source_ref`，`license_note`，`created_at`，`updated_at` |
| `entities` | `id*`，`world_id → worlds`，`kind CHECK IN ('character','place','item','faction','concept')`，`name NOT NULL`，`aliases_json NOT NULL DEFAULT '[]'`，`summary`，`attributes_json DEFAULT '{}'`，`avatar_ref`，`status CHECK IN ('active','archived')`，`created_at`，`updated_at`。idx `(world_id, kind)`，`(world_id, name)` |
| `character_profiles` | `entity_id* → entities CASCADE`，`persona`，`voice`，`motivation`，`initial_beliefs_json DEFAULT '[]'`，`play_notes`，`sheet_json`，`updated_at` |
| `facts` | `id*`，`world_id → worlds`，`layer CHECK IN ('world','channel')`，`channel_id → channels NULL`，`born_act_id → acts NULL`，`statement NOT NULL`，`statement_hash NOT NULL`，`structured_json`，`subject_id gen json_extract(structured_json,'$.subject')`，`predicate gen …'$.predicate'`，`object_id gen …'$.object'`（仅当为字符串），`object_literal gen …'$.object.literal'`，`qualifier gen`，`knowledge_scope CHECK IN ('common','secret') NOT NULL`，`presentation CHECK IN ('boxed','gm_notes') NOT NULL`，`prov_kind CHECK IN ('import','handwritten','driver','adopted','picked','promoted','revision')`，`prov_author_role CHECK IN ('driver','seat','system','importer')`，`prov_source_event_ids_json DEFAULT '[]'`，`prov_source_fact_id → facts NULL`，`prov_source_candidate_id NULL`，`prov_import_job_id NULL`，`prov_import_source_id NULL`，`revision_of → facts NULL`，`tags_json DEFAULT '[]'`，`created_at`。CHECK `(layer='world' OR channel_id IS NOT NULL)`。idx `(world_id, layer)`，`(channel_id, born_act_id)`，`(subject_id, predicate)`，`(statement_hash)`，`(revision_of)`，`(prov_import_source_id)` |
| `fact_knowledge` | `fact_id → facts CASCADE`，`entity_id → entities`，PK `(fact_id, entity_id)` |
| `fact_terminations` | `id*`，`fact_id → facts`，`act_id → acts NULL`，`cause CHECK IN ('event','resolution','revision','retract')`，`cause_ref`，`note`，`created_at`。idx `(fact_id)`，`(act_id)` |
| `fact_references` | `fact_id → facts`，`act_id → acts`，`source CHECK IN ('summary','mention')`，`event_id → events NULL`，PK `(fact_id, act_id, source)`。idx `(act_id)`。写入方：rehearsal（summary.facts_invoked）与 insight 的提及扫描 |

**channel**

| 表 | 列 |
|---|---|
| `channels` | `id*`，`world_id → worlds`，`title NOT NULL`，`status CHECK IN ('active','completed','archived')`，`permissions_json NOT NULL`，`settings_json NOT NULL DEFAULT '{}'`，`created_at`，`updated_at`。idx `(world_id)` |
| `seats` | `id*`，`channel_id → channels`，`entity_id → entities NULL`，`role CHECK IN ('cast','driver') NOT NULL`，`occupant_kind CHECK IN ('agent','human','vacant')`，`occupant_json NOT NULL DEFAULT '{}'`，`sort_order INTEGER NOT NULL`，`created_at`，`updated_at`。CHECK `(role='driver') = (entity_id IS NULL)`。**部分唯一索引** `UNIQUE(channel_id) WHERE role='driver'`（AC-CHN-09）；idx `(channel_id, sort_order)` |
| `sub_channels` | `id*`，`channel_id → channels`，`act_id → acts`，`kind CHECK IN ('private','director','adjudication','ooc')`，`status CHECK IN ('open','closed')`，`opened_by CHECK IN ('driver','agent_request')`，`cue_level CHECK IN ('none','observable_cue')`，`place_hint`，`summary_event_id → events NULL`，`created_at`，`closed_at`。idx `(act_id, status)` |
| `sub_channel_members` | `sub_channel_id → sub_channels CASCADE`，`seat_id → seats`，PK |
| `events` | `id*`，`channel_id → channels`，`sub_channel_id → sub_channels NULL`，`act_id → acts`，`seq INTEGER NOT NULL`，`kind CHECK IN ('narration','speech','action','direction_note','degraded_summary','adjudication_process','adjudication_result','ooc','system','request')`，`author_kind CHECK IN ('seat','driver','system')`，`author_seat_id → seats NULL`，`text NOT NULL`，`structured_json`，`audience_json NOT NULL CHECK (json_array_length(audience_json) > 0)`，`run_id → runs NULL`，`created_at`。UNIQUE `(act_id, seq)`；idx `(channel_id, act_id, seq)`，`(sub_channel_id)`，`(run_id)`。CHECK `(author_kind='seat') = (author_seat_id IS NOT NULL)` |
| `event_audience` | `event_id → events CASCADE`，`seat_id → seats`，PK。**由触发器从 `audience_json` 派生**（§4.5），只用于 join |

**timeline / rehearsal**

| 表 | 列 |
|---|---|
| `timelines` | `channel_id* → channels`，`canon_branch_id → branches NULL`，`root_act_id → acts NULL` |
| `acts` | `id*`，`channel_id → channels`，`parent_act_id → acts NULL`，`depth INTEGER NOT NULL`，`branch_id → branches`，`status CHECK IN ('draft','committed','discarded')`，`title`，`scene_json`，`created_at`，`committed_at`。idx `(channel_id)`，`(parent_act_id)`，`(branch_id, status)`。**部分唯一** `UNIQUE(branch_id) WHERE status='draft'`（AC-TLN-01 双保险）|
| `branches` | `id*`，`channel_id → channels`，`name NOT NULL`，`tip_act_id → acts NULL`，`forked_from_act_id → acts NULL`，`draft_act_id → acts NULL UNIQUE`，`status CHECK IN ('active','abandoned')`，`created_at`，`updated_at`。idx `(channel_id)` |
| `act_records` | `act_id* → acts`，`direction_json NOT NULL`，`present_seat_ids_json NOT NULL`，`plan_json`，`summary_json`，`usage_json NOT NULL DEFAULT '{}'`，`is_key_act INTEGER NOT NULL DEFAULT 0`，`updated_at` |
| `runs` | `id*`，`act_id → acts`，`channel_id`，`branch_id → branches`，`status CHECK IN ('queued','running','awaiting_human','succeeded','failed','cancelled')`，`plan_json NOT NULL`，`cursor_json`，`awaiting_json`，`first_seq INTEGER`，`last_seq INTEGER`，`usage_json DEFAULT '{}'`，`error_json`，`started_at`，`ended_at`，`created_at`。idx `(branch_id, status)`，`(act_id)`。**部分唯一** `UNIQUE(branch_id) WHERE status IN ('queued','running','awaiting_human')`（D-009：每分支一个活动 run）|
| `fact_candidates` | `id*`，`act_id → acts`，`channel_id`，`statement NOT NULL`，`structured_json`，`gate1_reason`，`source_event_ids_json NOT NULL`，`author_role CHECK IN ('driver','seat','importer')`，`default_layer CHECK IN ('world','channel')`，`default_known_by_json`，`status CHECK IN ('pending','adopted','discarded','conflicted')`，`decision_json`，`created_at`，`decided_at`。idx `(act_id, status)` |

**curation / insight 元数据**

| 表 | 列 |
|---|---|
| `conflicts` | `id*`，`channel_id`，`act_id → acts`，`candidate_id → fact_candidates`，`existing_fact_id → facts`，`kind CHECK IN ('structural','semantic')`，`status CHECK IN ('open','resolved')`，`resolution_json`，`created_at`，`resolved_at`。idx `(channel_id, status)` |
| `reminders` | `id*`，`channel_id`，`act_id → acts`，`timing CHECK IN ('pre','post')`，`kind CHECK IN ('co_presence_relation','suspended_item','open_thread','related_history')`，`text NOT NULL`，`fact_ids_json DEFAULT '[]'`，`entity_ids_json DEFAULT '[]'`，`annotation_id → annotations NULL`，`status CHECK IN ('shown','dismissed','used')`，`created_at`。idx `(act_id)` |
| `annotations` | `id*`，`channel_id`，`act_id → acts`，`kind CHECK IN ('thread','note')`，`text NOT NULL`，`refs_json DEFAULT '{}'`，`status CHECK IN ('open','resolved')`，`resolved_act_id → acts NULL`，`created_at`，`updated_at`。idx `(channel_id, status)` |

**llm / 缓存**

| 表 | 列 |
|---|---|
| `llm_usage` | `id*`，`ts`，`purpose`，`provider`，`model`，`modality CHECK IN ('text','embedding','image','audio') NOT NULL DEFAULT 'text'`，`tokens_in INTEGER`，`tokens_out INTEGER`，`units INTEGER NOT NULL DEFAULT 0`，`unit_kind CHECK IN ('tokens','image','second','character','request') NOT NULL DEFAULT 'tokens'`，`cost_usd_micros INTEGER`，`cost_unknown INTEGER DEFAULT 0`，`outcome CHECK IN ('ok','repaired','failed','cancelled')`，`latency_ms INTEGER`，`world_id`，`channel_id`，`branch_id`，`act_id`，`run_id`，`seat_id`，`job_id`，`trace_id`。idx `(channel_id, ts)`，`(world_id, ts)`，`(act_id)`，`(run_id)`，`(job_id)`，`(purpose, ts)`。**无外键**（账本在被引用对象删除后仍保留，AC-REH-04 "账本保留"）。文本与素材生成**同一张表**（INV-9）|
| `distill_cache` | `segment_key*`（`act_id|sub|model|prompt_version|content_hash?`），`act_id`，`sub_channel_id`，`model`，`prompt_version`，`content_hash`，`text`，`tokens INTEGER`，`created_at`。idx `(act_id)` |
| `monologue_cache` | `segment_key`，`entity_id`，`text`，`tokens`，`created_at`，PK `(segment_key, entity_id)` |
| `embedding_cache` | `text_hash`，`model`，`dim INTEGER`，`vector BLOB`（float32 LE），`created_at`，PK `(text_hash, model)` |
| `temp.known_vectors`（仅临时连接） | sqlite-vec `vec0` 表；只装本次已知候选，在线程内创建并随连接销毁，不属于持久 schema |
| `derived_cache` | `cache_key*`，`kind CHECK IN ('graph','compare','diagnostics','fold')`，`tip_act_id`，`payload_json`，`created_at`。idx `(kind, tip_act_id)` |

**素材与附件**（V-4a 第四类；不含叙事真值，`19-media.md`）

| 表 | 列 |
|---|---|
| `media_assets` | `id*`，`world_id → worlds NULL`（NULL = 全局素材，仅主体头像），`kind CHECK IN ('image','audio')`，`role CHECK IN ('portrait','scene','cover','bgm','ambience','sfx','voice','reference','other')`，`blob_ref NOT NULL`（sha256 hex），`mime NOT NULL`，`size_bytes INTEGER NOT NULL`，`width INTEGER`，`height INTEGER`，`duration_ms INTEGER`，`title NOT NULL`，`caption`，`tags_json DEFAULT '[]'`，`prov_kind CHECK IN ('uploaded','generated','imported','sample') NOT NULL`，`prov_generation_id → media_generations NULL`，`prov_model`，`prov_provider`，`prov_prompt_json`，`prov_import_job_id`，`prov_origin_json`，`license_note`，`status CHECK IN ('active','archived')`，`created_at`，`updated_at`。CHECK `(prov_kind='generated') = (prov_generation_id IS NOT NULL)`。idx `(world_id, kind, status)`，`(world_id, blob_ref)`，`(blob_ref)`，`(prov_generation_id)`。`ON DELETE CASCADE` 随世界 |
| `media_bindings` | `id*`，`asset_id → media_assets CASCADE`，`world_id → worlds CASCADE`，`target_kind CHECK IN ('world','entity','channel','act','fact')`，`target_id NOT NULL`，`slot CHECK IN ('cover','scene','bgm','ambience','gallery','illustration')`，`knowledge_scope CHECK IN ('common','secret')`（`fact` 目标为 NULL），`sort_order INTEGER NOT NULL DEFAULT 0`，`created_at`，`updated_at`。CHECK `(target_kind='fact') = (knowledge_scope IS NULL)`；CHECK `(slot='illustration') = (target_kind='fact')`。**部分唯一** `UNIQUE(target_kind, target_id, slot) WHERE slot NOT IN ('gallery','illustration')`（单槽位）；idx `(target_kind, target_id)`，`(asset_id)`。**无外键到 acts / entities / facts**（目标可归档；绑定是元数据，不触发 INV-6 触发器）|
| `media_binding_knowledge` | `binding_id → media_bindings CASCADE`，`entity_id → entities`，PK。与 `fact_knowledge` 同形，供 `MediaVisibilityQuery` join |
| `media_style_presets` | `id*`，`world_id → worlds CASCADE`，`name NOT NULL`，`prompt_prefix DEFAULT ''`，`prompt_suffix DEFAULT ''`，`negative`，`model`，`options_json DEFAULT '{}'`，`reference_asset_ids_json DEFAULT '[]'`，`is_default INTEGER NOT NULL DEFAULT 0`，`created_at`，`updated_at`。**部分唯一** `UNIQUE(world_id) WHERE is_default=1` |
| `media_generations` | `id*`，`world_id → worlds CASCADE`，`purpose CHECK IN ('portrait','scene','cover','bgm','ambience','sfx','voice')`，`prompt_json NOT NULL`，`draft_json`，`style_preset_id → media_style_presets NULL`，`model`，`options_json DEFAULT '{}'`，`count INTEGER NOT NULL DEFAULT 1`，`bind_to_json`，`status CHECK IN ('queued','running','succeeded','failed','cancelled')`，`progress_json`，`output_asset_ids_json DEFAULT '[]'`，`usage_json`，`quote_json NOT NULL`，`error_json`，`created_at`，`started_at`，`ended_at`。idx `(world_id, status)`，`(world_id, created_at)` |
| `media_voice_profiles` | `id*`，`world_id → worlds CASCADE`，`target_key NOT NULL`（= `coalesce(entity_id, 'narrator')`，CHECK），`entity_id → entities CASCADE NULL`，`sample_asset_id → media_assets SET NULL`，`data_json`，`created_at`，`updated_at`。**唯一** `(world_id, target_key)`（迁移 0008）|
| `media_voice_lines` | `event_id* → events CASCADE`（草稿回滚删记录时随之删除），`world_id → worlds CASCADE`，`channel_id`，`act_id`，`status CHECK IN ('idle','queued','running','failed')`，`asset_id → media_assets SET NULL`，`data_json`，`created_at`，`updated_at`。idx `(channel_id, status)`，`(act_id)`（迁移 0008）|

**作业 / 访问**

| 表 | 列 |
|---|---|
| `exports` | `id*`，`kind CHECK IN ('module','script')`，`target_json NOT NULL`，`format CHECK IN ('json','bundle','markdown','html','pdf','foundry')`，`options_json`，`status CHECK IN ('queued','rendering','ready','failed')`，`artifact_ref`，`error_json`，`created_at`，`ended_at` |
| `imports` | `id*`，`kind CHECK IN ('module','rulebook','script')`，`source_json NOT NULL`，`status CHECK IN ('uploaded','parsing','proposed','accepting','done','failed')`，`world_id → worlds NULL`，`stats_json DEFAULT '{}'`，`error_json`，`created_at`，`ended_at` |
| `import_items` | `id*`，`job_id → imports CASCADE`，`payload_kind CHECK IN ('entity','fact')`，`payload_json NOT NULL`，`source_id`，`status CHECK IN ('proposed','accepted','rejected','conflicted')`，`conflict_fact_id → facts NULL`，`created_at`。idx `(job_id, status)` |
| `principals` | `id*`，`kind CHECK IN ('owner','guest')`，`display_name`，`avatar_ref`，`created_at`。**部分唯一** `UNIQUE(kind) WHERE kind='owner'` |
| `sessions` | `token_hash*`，`principal_id → principals`，`bound_seat_id → seats NULL`，`expires_at`，`created_at`。idx `(principal_id)` |
| `invites` | `id*`，`channel_id → channels`，`seat_id → seats`，`token_hash UNIQUE`，`expires_at`，`claimed_by → principals NULL`，`claimed_at`，`created_at` |

### 4.4 不可变触发器（INV-6、AC-STO-02）

辅助视图：`v_act_committed(act_id)` = `SELECT id FROM acts WHERE status='committed'`。

| 触发器 | 规则 |
|---|---|
| `trg_events_bu_immutable` | `BEFORE UPDATE ON events` → **总是** RAISE（事件永不改写；草稿期只允许删除）|
| `trg_events_bd_committed` | `BEFORE DELETE ON events WHEN OLD.act_id IN v_act_committed` → RAISE |
| `trg_event_audience_bu` / `_bd_committed` | 同上 |
| `trg_act_records_bu_committed` | `BEFORE UPDATE ON act_records WHEN act committed` → RAISE |
| `trg_acts_bu_structure` | `BEFORE UPDATE OF parent_act_id, depth, channel_id ON acts` → RAISE（结构永不改）|
| `trg_acts_bu_committed` | `BEFORE UPDATE ON acts WHEN OLD.status='committed'` → RAISE（含 title / scene；定稿即全部冻结）|
| `trg_acts_bd_committed` | `BEFORE DELETE ON acts WHEN OLD.status='committed'` → RAISE |
| `trg_sub_channels_bu_committed` / `_bd_committed`、`trg_sub_channel_members_*` | act 已定稿 → RAISE |
| `trg_facts_bu_content` | `BEFORE UPDATE OF statement, statement_hash, structured_json, layer, channel_id, born_act_id, prov_* , revision_of ON facts` → RAISE（AC-WLD-05：只有 `knowledge_scope` / `presentation` / `tags_json` 可改）|
| `trg_facts_bd` | `BEFORE DELETE ON facts WHEN born_act_id IS NULL OR born_act_id IN v_act_committed` → RAISE（fact 一旦出生就不删；只能终止）|
| `trg_fact_terminations_bu` | 总是 RAISE |
| `trg_fact_terminations_bd` | `BEFORE DELETE WHEN OLD.act_id IS NULL OR OLD.act_id IN v_act_committed` → RAISE（草稿幕内的 revise 终止可随弃稿删除）|
| `trg_media_assets_bu_provenance` | `BEFORE UPDATE OF blob_ref, mime, size_bytes, kind, prov_kind, prov_generation_id, prov_model, prov_provider, prov_prompt_json, prov_import_job_id, prov_origin_json ON media_assets` → RAISE `ERR:E_IMMUTABLE:media_assets`（出处与内容不可改；只有 title / caption / tags / role / status / license_note 可改，`19-media.md` 规则 2）|
| `trg_branches_bu_tip_backward` | `BEFORE UPDATE OF tip_act_id ON branches WHEN NEW.tip_act_id IS NOT NULL AND (SELECT parent_act_id FROM acts WHERE id=NEW.tip_act_id) IS NOT OLD.tip_act_id AND OLD.tip_act_id IS NOT NULL` → RAISE（tip 只能前移到 parent==tip 的幕，AC-TLN-02 的数据库侧保证）|

草稿回滚 / 弃稿的删除顺序（应用层）：`fact_terminations(act) → fact_candidates → conflicts → reminders → event_audience → events → sub_channel_members → sub_channels → act_records → acts`；`recursive_triggers=ON` 使级联删除也经过触发器检查。

### 4.5 受众快照与非空约束（INV-1、AC-STO-03）

- 规范数据是 `events.audience_json`（不可变、`json_array_length > 0` CHECK）——这满足"至少一个受众"的约束，SQLite 无法对从表行数做 CHECK。
- `trg_events_ai_audience`：`AFTER INSERT ON events` → `INSERT INTO event_audience SELECT NEW.id, value FROM json_each(NEW.audience_json)`。应用层不直接写 `event_audience`。
- 一致性测试 `T-STO-03`：随机事件插入后 `event_audience` 行数 == json 长度。

### 4.6 FTS5

```sql
CREATE VIRTUAL TABLE facts_fts  USING fts5(statement, tags, content='facts',  content_rowid='rowid', tokenize='trigram');
CREATE VIRTUAL TABLE events_fts USING fts5(text,             content='events', content_rowid='rowid', tokenize='trigram');
```

`trigram` 分词对中文无需分词器即可子串检索。同步触发器：`AFTER INSERT / AFTER DELETE`（facts 的 statement 不可更新，无需 UPDATE 触发器；events 亦然）。`SearchQuery.facts(world_id, q, limit)` / `.events(channel_id, branch_id, q)`——后者先取血统再 `rowid IN (…)` 过滤。

### 4.7 索引检索与回退（AC-STO-04）

`SqlFactRetrievalIndex` 已实现真实 FTS5/BM25 与可选 sqlite-vec KNN。memory 先按世界、血统和知晓范围筛选候选，再传入索引；未知秘密不能占据 Top-k 名额。

- 词法路径使用 `facts_fts`，候选 ID 条件放在 `LIMIT` 之前；中文 trigram / Latin 词项按字面量引用并先去重，最多 128 个唯一词项。FTS 无命中或失效时回退词项重合。
- 向量先批量读取 `embedding_cache`，只生成缺失项。安装 `fireside[vector]` 时，工作线程在独立内存连接建立仅含本次候选的 `temp.known_vectors`，执行 cosine KNN 后销毁连接；不持久化视角索引，不修改主库迁移。
- 扩展未安装或加载/查询失败时由 memory 回退 Python 余弦；嵌入不可用时回退 FTS。回退仍只接收已过滤候选。
- `fireside-memory/tests/test_retrieval_index.py` 覆盖真实 BM25/native KNN、候选隔离及 5000 fact 完整 hydration。该规模的冷/热时间与内存观测见 `06-memory.md §4.3`，不把本机结果泛化为数万条数据或真实嵌入服务的性能承诺。

### 4.8 迁移与备份（AC-STO-01）

- Alembic（`fireside_store/schema/`），`alembic_version` 记录当前修订；基线 `0001_baseline` 执行 `schema/baseline/schema.sql`；`migrate()` 只应用缺失修订，重复执行无变化。迁移用同步引擎在线程里跑，不占事件循环。
- 旧库（D-056 之前由 `.sql` 迁移器建、带 `schema_migrations` 表、无 `alembic_version`）：先备份，再用 `legacy_migrations` 补齐到 0070，然后 `stamp 0001_baseline`。新的 schema 变化一律写 Alembic 修订，不再往 `migrations/` 加 `.sql`。
- 迁移前：若存在未应用版本 → `VACUUM INTO '<db>.bak-<ts>'`；保留最近 5 个备份。
- 基线 `schema.sql` = §4.3–4.6 全部（等于旧 `0001_init.sql` + `0040` + `0070` 的结果）；当前 sqlite-vec 候选表只在临时连接动态创建，不进入迁移文件；安装缺少扩展不会阻止迁移。
- **表重建类迁移**（SQLite 改不了 CHECK，如旧迁移 `0070_agents.sql` 给 `events.kind` 加 `inner_monologue`）：迁移器在事务外 `PRAGMA foreign_keys=OFF`，每个迁移提交前跑 `PRAGMA foreign_key_check`，有违例即回滚；重建保留 `rowid`（`events_fts` 按 rowid 对齐），并重建该表的索引与触发器；改名步骤用 `legacy_alter_table=ON`（其他表的触发器按名字引用它）。
- 编号段：`0070–0079` 归 agents（`20-agents.md §6`：`agent_profiles` 元数据类、`agent_traces` 缓存与支撑类）。
- `backup(to)`：在线 `VACUUM INTO`（WAL 安全），先写同目录临时文件再原子替换；失败保留既有输出。普通数据库恢复先校验源 SQLite 与迁移版本，坏库不会先改目标或生成恢复前备份。
- `WorkspaceBackup` 提供完整数据归档：数据库快照、原始 `blobs/sha256`、`imports/`、`exports/`、`publications/` 与逐文件大小/SHA-256 清单。派生缓存文件、临时文件、配置与密钥不进入包；目标安装沿用自己的配置和存储路径。
- 恢复先在系统临时目录校验包版本、清单集合、路径、文件类型/大小/hash、SQLite integrity/外键/迁移版本，以及数据库引用的 blob、导入原件、导出产物和作品快照。所有检查通过后才备份当前完整数据，准备各目录替换；替换失败回滚。坏包不改变当前库与文件。
- `integrity_check()`：`PRAGMA integrity_check` + `PRAGMA foreign_key_check`，`fireside doctor` 调用。

### 4.9 会话与事务（D-056）

```python
@transaction                                  # 组合层：路由 / 后台任务步骤 / CLI 命令
async def adopt(body: AdoptIn) -> Candidate:
    return await curation.adopt(repos, body.candidate_id)   # 用例：repos 第一个参数，不开 / 不提交事务

async with transaction_scope():               # 不便加装饰器的组合代码（执行器的分步写入）
    await repos.events.add(e)
    repos.collect(EventAppended(...))         # 最外层提交成功后才派发；回滚即丢弃
```

- 会话在 contextvar 里（每个 asyncio 任务一个；子任务不共享父任务的会话），仓储无状态；只读路径不加装饰器、**不开事务**（逐语句自动提交，见 §4.1；HTTP 请求结束时中间件关闭会话）。
- 嵌套的 `@transaction` / `transaction_scope()` 并入最外层（虚拟嵌套，不用保存点）；只有最外层提交，之后先派发领域事件、再跑 `add_post_commit_hook` 登记的钩子（钩子失败只记日志）。
- 后台执行器（`RunExecutor`、`AdvanceExecutor`、导出 / 导入 / 生成作业）构造时拿 `(repos, transaction, ...)`，按"只读取数 → 事务外调模型 → 短写事务落库"分步推进（"先算后放"不变）。
- 写事务以 `BEGIN IMMEDIATE` 开始（引擎的 `begin` 事件读 `kernel.context.write_transaction`）；**模型调用不得发生在写事务内**，网关检测到直接抛错。
- 仓储写入用 ORM 版 `INSERT` / `UPDATE` / `DELETE` 语句（不经工作单元 flush），触发器 / 约束报错只让这一条语句失败，事务仍可继续；异常当场翻译成 `DomainError`：
  - 触发器 RAISE `ERR:E_…:table` → 对应错误码（`E_ACT_NOT_DRAFT` / `E_IMMUTABLE` / `E_TIP_MOVED`）；
  - 部分唯一索引冲突 → `acts(branch draft)` / `branches.draft_act_id` → `E_DRAFT_EXISTS`；`runs(active)` → `E_RUN_ACTIVE`；`seats(driver)` → `E_INTERNAL`（应用层 bug）；
  - `database is locked`（`busy_timeout` 之后）→ `E_INTERNAL(details.reason=locked)`。
- 测试：`fireside_store.testing.make_env(tmp_path)` 建临时文件库（异步多连接下内存库不可靠）。

### 4.10 跨上下文查询（SQL 形态）

血统（递归 CTE，`03-domain-model.md §11.1`）：

```sql
WITH RECURSIVE lineage(id, parent_act_id, depth) AS (
  SELECT id, parent_act_id, depth FROM acts WHERE id = :act_id
  UNION ALL
  SELECT a.id, a.parent_act_id, a.depth FROM acts a JOIN lineage l ON a.id = l.parent_act_id
)
SELECT id, depth FROM lineage ORDER BY depth;
```

生效设定（`§11.2`，`:act_id` 可为草稿幕）：

```sql
WITH RECURSIVE lineage(...) AS (...)
SELECT f.* FROM facts f
WHERE f.world_id = :world_id
  AND ( f.layer = 'world'
        OR (f.layer = 'channel' AND f.channel_id = :channel_id
            AND f.born_act_id IN (SELECT id FROM lineage)) )
  AND NOT EXISTS (
        SELECT 1 FROM fact_terminations t
        WHERE t.fact_id = f.id
          AND (t.act_id IS NULL OR t.act_id IN (SELECT id FROM lineage)) );
```

模组出生值（`§11.3`）：把 `NOT EXISTS` 子句改为 `t.cause IN ('revision','retract')` 且不看血统。

可见事件（`§11.4`）：

```sql
WITH RECURSIVE lineage(...) AS (...)
SELECT e.* FROM events e
JOIN event_audience ea ON ea.event_id = e.id AND ea.seat_id = :seat_id
JOIN lineage l ON l.id = e.act_id
WHERE (e.act_id <> :current_act_id OR e.seq <= :upto_seq)
ORDER BY l.depth, e.seq;
```

作者视图去掉 `event_audience` join。`fork_point(a, b)`：两条血统 CTE 取交集中 `depth` 最大者。

`seq` 分配（`§11.5`）：`SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE act_id = :act_id`，在 `BEGIN IMMEDIATE` 事务内执行并插入，`UNIQUE(act_id, seq)` 兜底。

### 4.11 启动恢复（AC-STO-06）

```
recover_on_startup():
  for run in runs where status in (queued, running, awaiting_human):
      if run.first_seq is not null:
          delete events where act_id = run.act_id and seq between first_seq and last_seq   (草稿幕，触发器放行)
      run.status = failed; run.error = {code: E_INTERRUPTED}; run.ended_at = now
  for e in exports where status in (queued, rendering): status = failed, error = E_INTERRUPTED
  for i in imports where status in (parsing, accepting): 若有分块进度可续 → 保持并交给 import 续跑；否则 failed
  for g in media_generations where status in (queued, running): status = failed, error = E_INTERRUPTED（已落盘的 blob 留给 gc）
  写 RecoveryReport 到日志；fireside doctor 显示最近一次恢复
```

`ImportProgressed` 等事件不在恢复时重放（进程已重启，无订阅者）。

### 4.12 缓存清理（INV-7、AC-STO-07）

`clear_caches()`：`DELETE FROM distill_cache; DELETE FROM monologue_cache; DELETE FROM embedding_cache; DELETE FROM derived_cache;`（`vec_embeddings` 随之清空）+ `blob_store.clear_derived()`（缩略图 / 转码）。测试 `T-STO-07`：用确定性 test 模型跑一段剧本 → 快照 hydration 输出与 compare 结果 → 清缓存 → 重算 → 一致。

### 4.13 文件适配器：`LocalFsBlobStore` 与 `ArtifactStore`

`kernel.BlobStore`（`19-media.md §2.6`）的本机实现，D-043：

```
$FIRESIDE_HOME/blobs/
├── sha256/<ab>/<cd>/<64 位 hex>        原始内容；无扩展名（mime 在库里）；只增不改，chmod 0644
├── derived/<64 位 hex>/<variant>.webp   缩略图等派生；可整体删除重建（INV-7）
└── tmp/<uuid>                            写入中；启动时清空
```

- `put(data, mime)`：流式写 `tmp/<uuid>` 同时算 sha256 → 目标已存在则删临时文件并返回；否则 `os.replace` 到目标（同一文件系统，原子）→ `fsync` 目录。
- `open` / `local_path`：`local_path` 让 `server` 用 `FileResponse`（零拷贝、支持 `Range`）；远端实现（S3 等，非目标但不堵死）返回 `None`，`server` 退化为流式转发。
- `iter_refs`：遍历 `sha256/`；`delete` 只被 `media.GcBlobs` 调用。
- 两级目录分桶避免单目录文件过多；每个 blob 有 `.meta`？——**不做**：mime 与大小在 `media_assets` 里，文件系统只存字节，一份真相。
- `ArtifactStore`（`10-export.md §3.1`）保持原签名，实现在同一模块，目录仍是 `exports/<job_id>/`（作业级、非内容寻址：产物会被覆盖重渲染）。两者不共享目录。
- `doctor` 检查：`blobs_dir`（存在、可写、同分区可用空间）、`blobs_missing`（`media_assets.blob_ref` 中文件缺失数）、`blobs_orphans`（文件存在但无资产引用数，只报不删）、`blobs_integrity`（抽样 ≤ 20 个重算 sha256）。

## 5. 关键流程

### 5.1 定稿事务（应用层由 timeline 编排，store 提供原子性）

```mermaid
sequenceDiagram
  participant TL as timeline.commit()
  participant TX as store.transaction_scope()
  participant DB as SQLite
  TX->>DB: BEGIN IMMEDIATE（组合层的 @transaction）
  TL->>DB: 读 branch.tip / act.status / 活动 run 数（repos.*）
  TL->>DB: sub_channels close + 插入降级摘要 events
  TL->>DB: 插入 facts(born=act) / fact_knowledge / fact_terminations
  TL->>DB: UPDATE acts SET status='committed'
  TL->>DB: UPDATE branches SET tip_act_id=act, draft_act_id=NULL
  DB-->>TL: trg_branches_bu_tip_backward 校验 parent==old tip
  TL->>TX: repos.collect(ActCommitted, FactCreated…)
  TX->>DB: COMMIT（最外层块结束）
  TX-->>TX: publish 事件 → post-commit 钩子
```

### 5.2 启动

```mermaid
flowchart LR
  A[打开 db · PRAGMA] --> B{有未应用迁移?}
  B -- 是 --> C[VACUUM INTO 备份] --> D[Alembic upgrade head（旧库先补齐再 stamp）]
  B -- 否 --> E
  D --> E[加载 sqlite-vec?]
  E --> F[recover_on_startup]
  F --> G[integrity_check]
  G --> H[就绪]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 迁移中途失败 | 该版本事务回滚；进程拒绝启动并指向备份文件 |
| 磁盘满 | `SQLITE_FULL` → `E_INTERNAL(disk_full)`；`doctor` 检查可用空间 |
| `sqlite-vec` 版本不兼容（接入后的目标行为） | 加载失败记 warning，走回退路径 |
| 两个写事务同时写 | `BEGIN IMMEDIATE` 一开始就拿写锁，第二个在 `busy_timeout` 内等待；超时 → `E_INTERNAL(details.reason=locked)` |
| 触发器被绕过的尝试（直接 SQL）| RAISE；`T-STO-02` 覆盖 |
| 删除草稿幕时 `llm_usage` 引用 | 无外键，保留（账本是审计记录）|
| `audience_json` 含不存在的 seat | 触发器插入 `event_audience` 时外键失败 → 整个插入回滚 |
| WAL 文件增长 | 每次启动 `PRAGMA wal_checkpoint(TRUNCATE)`；空闲时定期 checkpoint |
| 数据库被另一个 serve / restore 使用 | 规范化数据库路径旁的 `.serve.lock` OS 排他锁；第二进程返回 `E_STORAGE_LOCKED`，不迁移、不清理活跃临时素材；退出/崩溃由 OS 释放 |
| `derived_cache` 键碰撞 | 键含 `kind + tip_act_id + 参数哈希`，碰撞概率忽略 |

## 7. 验收与测试

守护的不变式：**INV-6**（V-6a 触发器）、**INV-1**（V-1b 受众非空）、**INV-4**（V-4a 表白名单：资产表仅 `facts` / `fact_terminations` / `events`，其余表在测试中归类为 structure / runtime / metadata / ledger / cache / job / access / settings / **media**）、**INV-7**（V-7a 清缓存重算）、**INV-9**（账本表无外键保留）。

| 验收 | 测试 |
|---|---|
| AC-STO-01 | `T-STO-01` 空库 → migrate → 再 migrate 无变化；存在旧版本时产生 `.bak-<ts>`；保留数 ≤ 5 |
| AC-STO-02 | `T-STO-02` 对定稿幕的 events / event_audience / act_records / sub_channels / acts 执行 UPDATE 与 DELETE 各一次 → 全部 `IntegrityError`；facts 更新 statement → 拒绝；更新 knowledge_scope → 允许 |
| AC-STO-03 | `T-STO-03` 插入 `audience_json='[]'` → CHECK 失败；正常插入后 `event_audience` 行数一致 |
| AC-STO-04 | `T-STO-04` 1000 条 fact：FTS 子串命中；有 / 无 sqlite-vec 两路径 Top-k 一致 |
| AC-STO-05 | `T-STO-05` 两个 asyncio 任务并发 100 次 `transaction_scope()` 写 → 无未处理 `OperationalError`；全部提交 |
| AC-STO-06 | `T-STO-06` 造 running run（first_seq=3,last_seq=7）→ `recover_on_startup` → 事件 3–7 删除、run failed(E_INTERRUPTED)、export rendering → failed |
| AC-STO-07 | `T-STO-07` 清缓存重算一致（见 §4.12）|
| — | `T-STO-08` 部分唯一索引：第二个草稿 / 第二个活动 run / 第二个驱动席 → 对应错误码 |
| — | `T-STO-09` `trg_branches_bu_tip_backward`：把 tip 改到 parent≠tip 的幕 → RAISE；改到 parent==tip → 通过 |
| — | `T-STO-10` 血统 / 生效设定 / 可见事件 SQL 与 `03-domain-model.md §11` 伪码在随机数据上一致（属性测试，与 python 参考实现对拍）|
| — | `T-STO-11` 草稿删除顺序：弃稿后无孤儿行（`foreign_key_check` 为空）|
| — | `T-STO-12` `LocalFsBlobStore`：同内容两次 `put` 一个文件；写到一半杀进程 → `tmp/` 残留、`sha256/` 无半个文件；`local_path` 存在；`clear_derived` 后 `open_derived` 为 None |
| — | `T-STO-13` `trg_media_assets_bu_provenance`：改 `prov_kind` / `blob_ref` → RAISE；改 `title` → 允许；单槽位部分唯一索引：同目标同槽位第二次插入 → 冲突（应用层先删后插）|
| — | `T-STO-14` `MediaVisibilityQuery` 与 `19-media.md §4.6` 伪码在随机绑定 × 随机 knowledge 数据上一致（属性测试，与 python 参考实现对拍）；插图分支复用 `facts_known` 的 SQL |
| 架构 | AST 架构测试：`fireside_store` 不 import `fireside_server`；领域包不 import `fireside_store` |
