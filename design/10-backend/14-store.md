# 14 · fireside-store（持久化）

## 1. 职责与边界

**职责**：全部领域包仓储端口的 SQLite 实现、单一 schema 与迁移、事务边界（UnitOfWork）、跨上下文查询（血统 × 设定 × 可见事件）、全文与向量检索、派生缓存表、启动恢复、备份；以及**本机文件适配器**：`kernel.BlobStore` 的内容寻址实现（素材）与 `export.ArtifactStore`（导出产物）。它是 D-002 "持久化集中一处"、D-021 "不变式下沉到数据库" 与 D-043 "二进制内容寻址落文件、元数据落库" 的落点。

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

`fireside_kernel`（`Clock`、`DomainEvent`、`EventBus`、`BufferedCollector`、`ErrorCode`）；标准库 `sqlite3`；可选扩展 `sqlite-vec`。

### 3.2 提供

```python
class UnitOfWork(Protocol):
    async def __aenter__(self) -> "UnitOfWork": ...     # BEGIN IMMEDIATE
    async def __aexit__(self, *exc) -> None: ...        # 异常 → ROLLBACK；否则需显式 commit()
    async def commit(self) -> None: ...                 # COMMIT → bus.publish(collected)
    collector: EventCollector
    # 仓储句柄（同一连接、同一事务）
    worlds: WorldRepository; entities: EntityRepository; facts: FactRepository
    terminations: TerminationRepository; fact_refs: FactReferenceRepository
    channels: ChannelRepository; seats: SeatRepository; sub_channels: SubChannelRepository; events: EventRepository
    timeline: TimelineRepository; act_records: ActRecordRepository; runs: RunRepository
    candidates: CandidateRepository; conflicts: ConflictRepository; reminders: ReminderRepository; annotations: AnnotationRepository
    usage: UsageRepository; distill_cache: DistillCacheRepository; monologue_cache: MonologueCacheRepository
    embedding_cache: EmbeddingCacheRepository; derived_cache: DerivedCacheRepository
    exports: ExportJobRepository; imports: ImportJobRepository
    media_assets: MediaAssetRepository; media_bindings: MediaBindingRepository
    style_presets: StylePresetRepository; generations: GenerationJobRepository
    principals: PrincipalRepository; sessions: SessionRepository; invites: InviteRepository; settings: SettingsRepository
    # 跨上下文只读查询
    lineage: LineageQuery; effective_facts: EffectiveFactsQuery; visible_events: VisibleEventsQuery
    search: SearchQuery; vectors: VectorSearch
    media_refs: MediaReferenceQuery; media_visibility: MediaVisibilityQuery; assets_for_export: AssetQuery

class BlobStore(Protocol): ...            # kernel 定义（19-media.md §2.6）；本包 LocalFsBlobStore 实现，不在 UoW 内（文件无事务）
class ImageProbe(Protocol): ...           # Pillow 实现：探测尺寸、缩略图、去 EXIF
class AudioProbe(Protocol): ...           # 标准库 wave / mutagen：探测时长与 mime

class UnitOfWorkFactory(Protocol):
    def __call__(self, *, readonly: bool = False) -> UnitOfWork: ...

class Database(Protocol):
    def migrate(self) -> MigrationReport: ...
    def backup(self, to: Path | None = None) -> Path: ...
    def clear_caches(self) -> None: ...
    def recover_on_startup(self, clock: Clock) -> RecoveryReport: ...
    def integrity_check(self) -> list[str]: ...
```

仓储 `Protocol` 的**定义**在各领域包（名字以各模块文档为准）；store 的实现类命名 `Sqlite<Name>Repository`。若模块文档的端口名与上表不同，以模块文档为准、此处实现类跟随改名（协调点）。

**跨上下文只读查询端口**（数据属于某个上下文、由另一个上下文声明为端口、在此实现，是 A5"跨上下文用 id 与表"的落点）：`LineageProvider` / `LineageQuery`（timeline → 众包）、`EffectiveFactsQuery` `FactsKnownQuery` `ModuleFactsQuery` `EntityQuery` `WorldRevisionQuery`（world 数据）、`VisibleEventsQuery` `AuthorViewEventsQuery` `PermissionQuery` `SeatQuery`（channel 数据）、`ActRecordQuery` `ActDirectionQuery` `ActCastProvider` 的持久化读侧（rehearsal 数据；`ActCastProvider` 本身由 rehearsal 实现）、`FactReferencesQuery` `OpenConflictsQuery` `AnnotationQuery`（rehearsal / curation 数据）、`ArtifactStore`（export 产物落盘）、`AssetQuery`（export 读素材清单与绑定）、`AssetRestorer`（import 还原素材：写 `media_assets` + `BlobStore`）、`ActSceneQuery`（media 组装场景描述：act.scene + 在场 + 方向一句话）、`MediaReferenceQuery`（media 引用扫描：`entities.avatar_ref` / `principals.avatar_ref` / `media_bindings` / `media_style_presets.reference_asset_ids_json`）、`MediaVisibilityQuery`（media 角色视图可见集合，`19-media.md §4.6` 的 SQL 形态）、`CacheStore` `EmbeddingCacheReader`（缓存表）。

## 4. 内部结构与算法

```
fireside_store/
├── db.py              连接工厂、PRAGMA、扩展加载（sqlite-vec 可选）
├── migrations/        0001_init.sql … NNNN_*.sql（只追加，不修改已发布文件）
├── migrate.py         迁移运行器、备份
├── uow.py             UnitOfWork / Factory
├── repos/             每上下文一个模块：world.py channel.py timeline.py rehearsal.py curation.py insight.py llm.py export.py import_.py media.py access.py settings.py caches.py
├── queries/           lineage.py effective_facts.py visible_events.py search.py vectors.py media_refs.py media_visibility.py assets.py
├── files/             blobs.py（LocalFsBlobStore）· artifacts.py（ArtifactStore）· probes.py（ImageProbe / AudioProbe）
├── recovery.py        启动恢复
└── json_codec.py      dataclass ↔ JSON（frozen dataclass 序列化约定）
```

### 4.1 连接与 PRAGMA

每个 UoW 一条连接（进程内小连接池：1 写 + N 读；写连接串行）。`sqlite3` 是同步驱动：所有 DB 操作在专用线程池执行（`anyio.to_thread`），一个 UoW 生命周期内固定在同一线程。

```sql
PRAGMA journal_mode = WAL;  PRAGMA synchronous = NORMAL;  PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000; PRAGMA temp_store = MEMORY;   PRAGMA recursive_triggers = ON;
```

写事务一律 `BEGIN IMMEDIATE`（AC-STO-05：避免读→写锁升级导致 `SQLITE_BUSY` 死锁）；只读 UoW 用 `BEGIN DEFERRED`。

### 4.2 通用约定

- 主键：`TEXT` 带前缀 ULID；所有表保留隐式 `rowid`（FTS5 外部内容表需要）。
- 时间：`TEXT` ISO-8601 UTC。
- JSON 列：`TEXT` + `CHECK (json_valid(col))`；结构化三元组用 **生成列** 拆出可索引字段。
- 枚举：`TEXT` + `CHECK (col IN (...))`。
- 外键：`ON DELETE RESTRICT` 缺省；显式标注的从表用 `CASCADE`。
- 触发器名：`trg_<table>_<event>_<rule>`；RAISE 消息统一 `ERR:E_IMMUTABLE:<table>`，由 uow 转成 `DomainError(E_ACT_NOT_DRAFT)`（对定稿内容的写尝试在领域语义上就是"不是草稿"）。

### 4.3 表清单（schema v1）

下表列 `列 类型 约束`；`*` 主键；`→` 外键；`gen` 生成列；`idx` 索引。

**元 / 设置**

| 表 | 列 |
|---|---|
| `schema_migrations` | `version* INTEGER`，`name TEXT`，`applied_at TEXT` |
| `settings` | `key* TEXT`，`value_json TEXT CHECK json_valid`，`updated_at TEXT`。键：`preferences`、`routing`、`media_routing`、`providers`（非密钥部分，含媒体提供方端点）、`policy_overrides`、`catalog_overrides`、`media_catalog_overrides` |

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
| `vec_embeddings` | sqlite-vec 虚表 `(rowid, embedding float[dim])`，`rowid` = `embedding_cache.rowid`；扩展缺失时不创建 |
| `derived_cache` | `cache_key*`，`kind CHECK IN ('graph','compare','diagnostics','fold')`，`tip_act_id`，`payload_json`，`created_at`。idx `(kind, tip_act_id)` |

**素材与附件**（V-4a 第四类；不含叙事真值，`19-media.md`）

| 表 | 列 |
|---|---|
| `media_assets` | `id*`，`world_id → worlds NULL`（NULL = 全局素材，仅主体头像），`kind CHECK IN ('image','audio')`，`role CHECK IN ('portrait','scene','cover','bgm','ambience','sfx','voice','reference','other')`，`blob_ref NOT NULL`（sha256 hex），`mime NOT NULL`，`size_bytes INTEGER NOT NULL`，`width INTEGER`，`height INTEGER`，`duration_ms INTEGER`，`title NOT NULL`，`caption`，`tags_json DEFAULT '[]'`，`prov_kind CHECK IN ('uploaded','generated','imported','sample') NOT NULL`，`prov_generation_id → media_generations NULL`，`prov_model`，`prov_provider`，`prov_prompt_json`，`prov_import_job_id`，`prov_origin_json`，`license_note`，`status CHECK IN ('active','archived')`，`created_at`，`updated_at`。CHECK `(prov_kind='generated') = (prov_generation_id IS NOT NULL)`。idx `(world_id, kind, status)`，`(world_id, blob_ref)`，`(blob_ref)`，`(prov_generation_id)`。`ON DELETE CASCADE` 随世界 |
| `media_bindings` | `id*`，`asset_id → media_assets CASCADE`，`world_id → worlds CASCADE`，`target_kind CHECK IN ('world','entity','channel','act','fact')`，`target_id NOT NULL`，`slot CHECK IN ('cover','scene','bgm','ambience','gallery','illustration')`，`knowledge_scope CHECK IN ('common','secret')`（`fact` 目标为 NULL），`sort_order INTEGER NOT NULL DEFAULT 0`，`created_at`，`updated_at`。CHECK `(target_kind='fact') = (knowledge_scope IS NULL)`；CHECK `(slot='illustration') = (target_kind='fact')`。**部分唯一** `UNIQUE(target_kind, target_id, slot) WHERE slot NOT IN ('gallery','illustration')`（单槽位）；idx `(target_kind, target_id)`，`(asset_id)`。**无外键到 acts / entities / facts**（目标可归档；绑定是元数据，不触发 INV-6 触发器）|
| `media_binding_knowledge` | `binding_id → media_bindings CASCADE`，`entity_id → entities`，PK。与 `fact_knowledge` 同形，供 `MediaVisibilityQuery` join |
| `media_style_presets` | `id*`，`world_id → worlds CASCADE`，`name NOT NULL`，`prompt_prefix DEFAULT ''`，`prompt_suffix DEFAULT ''`，`negative`，`model`，`options_json DEFAULT '{}'`，`reference_asset_ids_json DEFAULT '[]'`，`is_default INTEGER NOT NULL DEFAULT 0`，`created_at`，`updated_at`。**部分唯一** `UNIQUE(world_id) WHERE is_default=1` |
| `media_generations` | `id*`，`world_id → worlds CASCADE`，`purpose CHECK IN ('portrait','scene','cover','bgm','ambience','sfx','voice')`，`prompt_json NOT NULL`，`draft_json`，`style_preset_id → media_style_presets NULL`，`model`，`options_json DEFAULT '{}'`，`count INTEGER NOT NULL DEFAULT 1`，`bind_to_json`，`status CHECK IN ('queued','running','succeeded','failed','cancelled')`，`progress_json`，`output_asset_ids_json DEFAULT '[]'`，`usage_json`，`quote_json NOT NULL`，`error_json`，`created_at`，`started_at`，`ended_at`。idx `(world_id, status)`，`(world_id, created_at)` |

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

### 4.7 向量检索与回退（AC-STO-04）

- 有 `sqlite-vec`：`INSERT INTO vec_embeddings(rowid, embedding)` 与 `embedding_cache` 同事务；`knn(query, k, candidate_rowids)` 用 `MATCH` + `k`，再按 `candidate_rowids` 过滤（先按世界 / channel 范围缩小候选）。
- 无扩展：`VectorSearch.knn` 读取候选行的 `vector` BLOB，进程内 numpy 余弦相似度，Top-k，**平局按 `text_hash` 升序**。
- 一致性测试：同一数据两条路径 Top-k 顺序一致（相似度差 < 1e-6 视为平局）。
- 候选规模：单世界设定 ≤ 数万条，暴力检索毫秒到百毫秒级，可接受。

### 4.8 迁移与备份（AC-STO-01）

- `migrations/NNNN_<name>.sql`，每文件一个事务；`schema_migrations` 记录已应用版本；`migrate()` 只应用缺失版本，重复执行无变化。
- 迁移前：若存在未应用版本 → `VACUUM INTO '<db>.bak-<ts>'`；保留最近 5 个备份。
- `0001_init.sql` = §4.3–4.6 全部；`sqlite-vec` 相关 DDL 在 `db.py` 按扩展可用性动态执行（不进迁移文件，避免环境差异导致迁移失败）。
- **表重建类迁移**（SQLite 改不了 CHECK，如 `0070_agents.sql` 给 `events.kind` 加 `inner_monologue`）：迁移器在事务外 `PRAGMA foreign_keys=OFF`，每个迁移提交前跑 `PRAGMA foreign_key_check`，有违例即回滚；重建保留 `rowid`（`events_fts` 按 rowid 对齐），并重建该表的索引与触发器；改名步骤用 `legacy_alter_table=ON`（其他表的触发器按名字引用它）。
- 编号段：`0070–0079` 归 agents（`20-agents.md §6`：`agent_profiles` 元数据类、`agent_traces` 缓存与支撑类）。
- `backup(to)`：在线 `VACUUM INTO`（WAL 安全）。
- `integrity_check()`：`PRAGMA integrity_check` + `PRAGMA foreign_key_check`，`fireside doctor` 调用。

### 4.9 UnitOfWork

```
async with uow_factory() as uow:          # 线程内 BEGIN IMMEDIATE
    ... 仓储操作 ...
    uow.collector.collect(SomeEvent(...))
    await uow.commit()                    # COMMIT；成功后 bus.publish(collector.drain())
# __aexit__ 遇异常：ROLLBACK；collector 丢弃
```

- `sqlite3.OperationalError('database is locked')` 在 `busy_timeout` 后仍出现 → 重试整个 UoW 一次（幂等用例），再失败 → `E_INTERNAL(details.reason=locked)`。
- 触发器 RAISE → `sqlite3.IntegrityError('ERR:E_IMMUTABLE:…')` → `DomainError(E_ACT_NOT_DRAFT, details={table})`。
- 部分唯一索引冲突 → 映射：`acts(branch draft)` → `E_DRAFT_EXISTS`；`runs(active)` → `E_RUN_ACTIVE`；`seats(driver)` → `E_INTERNAL`（应用层 bug）。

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
  participant UoW as store.UnitOfWork
  participant DB as SQLite
  TL->>UoW: __aenter__ (BEGIN IMMEDIATE)
  TL->>UoW: 读 branch.tip / act.status / 活动 run 数
  TL->>UoW: sub_channels close + 插入降级摘要 events
  TL->>UoW: 插入 facts(born=act) / fact_knowledge / fact_terminations
  TL->>UoW: UPDATE acts SET status='committed'
  TL->>UoW: UPDATE branches SET tip_act_id=act, draft_act_id=NULL
  DB-->>UoW: trg_branches_bu_tip_backward 校验 parent==old tip
  TL->>UoW: collect(ActCommitted, FactCreated…)
  TL->>UoW: commit()
  UoW->>DB: COMMIT
  UoW-->>TL: publish 事件
```

### 5.2 启动

```mermaid
flowchart LR
  A[打开 db · PRAGMA] --> B{有未应用迁移?}
  B -- 是 --> C[VACUUM INTO 备份] --> D[逐版本应用]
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
| `sqlite-vec` 版本不兼容 | 加载失败记 warning，走回退路径 |
| 两个 UoW 同时写 | 第二个在 `busy_timeout` 内等待；超时重试一次 |
| 触发器被绕过的尝试（直接 SQL）| RAISE；`T-STO-02` 覆盖 |
| 删除草稿幕时 `llm_usage` 引用 | 无外键，保留（账本是审计记录）|
| `audience_json` 含不存在的 seat | 触发器插入 `event_audience` 时外键失败 → 整个插入回滚 |
| WAL 文件增长 | 每次启动 `PRAGMA wal_checkpoint(TRUNCATE)`；空闲时定期 checkpoint |
| 数据库被其他进程打开 | WAL 允许读；写锁冲突按 busy_timeout 处理；文档提示不要双开 `serve` |
| `derived_cache` 键碰撞 | 键含 `kind + tip_act_id + 参数哈希`，碰撞概率忽略 |

## 7. 验收与测试

守护的不变式：**INV-6**（V-6a 触发器）、**INV-1**（V-1b 受众非空）、**INV-4**（V-4a 表白名单：资产表仅 `facts` / `fact_terminations` / `events`，其余表在测试中归类为 structure / runtime / metadata / ledger / cache / job / access / settings / **media**）、**INV-7**（V-7a 清缓存重算）、**INV-9**（账本表无外键保留）。

| 验收 | 测试 |
|---|---|
| AC-STO-01 | `T-STO-01` 空库 → migrate → 再 migrate 无变化；存在旧版本时产生 `.bak-<ts>`；保留数 ≤ 5 |
| AC-STO-02 | `T-STO-02` 对定稿幕的 events / event_audience / act_records / sub_channels / acts 执行 UPDATE 与 DELETE 各一次 → 全部 `IntegrityError`；facts 更新 statement → 拒绝；更新 knowledge_scope → 允许 |
| AC-STO-03 | `T-STO-03` 插入 `audience_json='[]'` → CHECK 失败；正常插入后 `event_audience` 行数一致 |
| AC-STO-04 | `T-STO-04` 1000 条 fact：FTS 子串命中；有 / 无 sqlite-vec 两路径 Top-k 一致 |
| AC-STO-05 | `T-STO-05` 两个线程并发 100 次写 UoW → 无未处理 `OperationalError`；全部提交 |
| AC-STO-06 | `T-STO-06` 造 running run（first_seq=3,last_seq=7）→ `recover_on_startup` → 事件 3–7 删除、run failed(E_INTERRUPTED)、export rendering → failed |
| AC-STO-07 | `T-STO-07` 清缓存重算一致（见 §4.12）|
| — | `T-STO-08` 部分唯一索引：第二个草稿 / 第二个活动 run / 第二个驱动席 → 对应错误码 |
| — | `T-STO-09` `trg_branches_bu_tip_backward`：把 tip 改到 parent≠tip 的幕 → RAISE；改到 parent==tip → 通过 |
| — | `T-STO-10` 血统 / 生效设定 / 可见事件 SQL 与 `03-domain-model.md §11` 伪码在随机数据上一致（属性测试，与 python 参考实现对拍）|
| — | `T-STO-11` 草稿删除顺序：弃稿后无孤儿行（`foreign_key_check` 为空）|
| — | `T-STO-12` `LocalFsBlobStore`：同内容两次 `put` 一个文件；写到一半杀进程 → `tmp/` 残留、`sha256/` 无半个文件；`local_path` 存在；`clear_derived` 后 `open_derived` 为 None |
| — | `T-STO-13` `trg_media_assets_bu_provenance`：改 `prov_kind` / `blob_ref` → RAISE；改 `title` → 允许；单槽位部分唯一索引：同目标同槽位第二次插入 → 冲突（应用层先删后插）|
| — | `T-STO-14` `MediaVisibilityQuery` 与 `19-media.md §4.6` 伪码在随机绑定 × 随机 knowledge 数据上一致（属性测试，与 python 参考实现对拍）；插图分支复用 `facts_known` 的 SQL |
| 架构 | `import-linter`：`fireside_store` 不 import `fireside_server`；领域包不 import `fireside_store` |
