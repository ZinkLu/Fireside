# 11 · import（导入）

> 包：`fireside-import` · 层：与 `rehearsal` `export` 同层 · 守护：INV-4、INV-5、INV-8 · 里程碑：M4（模组装载、规则书导入）、M8（剧本导入）

## 1. 职责与边界

**一句话**：把外部材料变成世界层的 fact 与实体（规则书、模组），或变成一条带受众拓扑的剧本（P2），且每一步都可审阅、可续跑、可追溯来源。

**三种导入器**（PRD §11.1 "两种导入器分开做" + 原型验收的"重新加载下载的模组"）：

| 导入器 | 输入 | 落点 | 里程碑 | 是否用模型 |
|---|---|---|---|---|
| `ModuleLoader` | Fireside 交换文档（`kind = module`；`.json` 或 `.zip` bundle）| 新世界，或合并进既有世界；bundle 内素材经 `AssetRestorer` 还原 | M4（json）/ M9（bundle 素材）| **否** |
| `RulebookImporter` | `.md / .txt / .json`（`.pdf` 受策略）| 世界层 fact + 实体，经批量审阅 | M4 | 是（`rulebook_extract`）|
| `ScriptImporter` | 剧本 / 模组文本 | 新 channel 的幕、事件、受众 + 反补世界层候选与信念层 | M8 | 是 |

**负责**

- `ImportJob` / `ImportItem` 的统一审阅模型与生命周期（`uploaded → parsing → proposed → accepting → done | failed`）
- 三个导入器与 `Importer` 扩展点（entry point `fireside.importers`）
- 交换文档校验（引用 `fireside-export` 发布的 `exchange-1.1.schema.json`，不复制）
- 导入策略开关的执行：`policy.import_allow_pdf`（缺省 `false`，D-024）

**不负责**

- 红线的**表达**：README 立场、导入页文案（PRD §12.4 "项目声明的措辞比代码更重要"）由文档与前端承担；本包只提供策略开关并诚实地执行它
- 判定"约不约束未来"以外的语义（闸一在抽取提示词里；闸二不需要判断——导入产物的 `author_role = importer` 天然落世界层，INV-5）
- 幕的推演、fact 的后续整理（`rehearsal` / `curation`）

**依赖**（`04-architecture.md §3`）：`world`（建世界 / 实体 / fact）、`channel` `timeline`（仅剧本导入）、`llm`（抽取）。

## 2. 领域模型

复用 `03-domain-model.md` 的 `World` `Entity` `CharacterProfile` `Fact` `Provenance` `Triple`；剧本导入还复用 `Channel` `Seat` `SubChannel` `Event` `Act`。本模块特有：

### 2.1 ImportJob（展开 §9）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `imp_…` | |
| `kind` | `module \| rulebook \| script` | |
| `mode` | `new_world \| merge` | 模组 / 规则书都支持两种；剧本固定 `new_channel` |
| `source` | `{filename, mime, size_bytes, sha256, stored_ref}` | 原文件存 `$FIRESIDE_HOME/imports/<job_id>/source.<ext>` |
| `status` | `uploaded \| parsing \| proposed \| accepting \| done \| failed` | |
| `world_id` | `wld_…`? | 新建或目标世界 |
| `channel_id` | `chn_…`? | 剧本导入产出 |
| `stats` | `{chunks_total, chunks_done, chunks_failed, items_proposed, items_accepted, items_rejected, items_conflicted, entities_created, facts_created}` | 进度与结果 |
| `cursor` | `{next_chunk_index}` | 续跑点 |
| `policy_snapshot` | `{allow_pdf}` | 创建时的策略快照（审计）|
| `error` | `{code, message, chunk_index?}`? | |
| `created_at` / `finished_at` | | |

### 2.2 ImportItem（展开 §9）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` / `job_id` | | |
| `kind` | `entity \| fact` | |
| `payload` | `ProposedEntity \| ProposedFact` | 见下 |
| `chunk_index` | int? | 规则书：来自哪一块 |
| `source_excerpt` | str? | 原文片段（审阅时显示）|
| `dedupe_key` | str | `normalize_statement(statement)` 哈希（fact）或 `(kind, normalize_name)`（entity）|
| `status` | `proposed \| accepted \| rejected \| conflicted` | |
| `reason` | `duplicate \| user \| conflict_kept_existing \| schema`? | 被拒或冲突的原因 |
| `conflict` | `{existing_fact_id, kind: structural}`? | 单值谓词区间重叠（`03 §10`）|
| `created_ref` | `ent_… \| fct_…`? | 接受后写入的记录 id |

`ProposedEntity { source_id?, kind, name, aliases[], summary, attributes, profile? }`
`ProposedFact { source_id?, statement, structured_by_name?: {subject_name, predicate, object_name | literal, qualifier?}, knowledge, presentation?, tags[] }`

`structured_by_name` 在**接受时**解析为实体 id（同一批接受的实体先落库）；解析失败则 fact 以 `structured = null` 写入，不丢弃。

### 2.3 Chunk（规则书内部记录）

`{ job_id, index, section_path: str[], text, sha256, status: pending | done | failed, error? }`——续跑与幂等的单位（`(job_id, index)` 唯一）。

## 3. 端口

### 3.1 依赖端口

```python
class WorldServices(Protocol):                          # world.application
    def create_world(self, name: str, description: str, origin: Origin, license_note: str | None) -> World: ...
    def create_entity(self, world_id: WorldId, spec: EntitySpec) -> Entity: ...
    def create_fact(self, world_id: WorldId, spec: FactSpec) -> Fact: ...   # spec.layer 固定 world，provenance.kind=import
    def world(self, world_id: WorldId) -> World: ...

class EntityQuery(Protocol):                            # world
    def entities(self, world_id: WorldId) -> Sequence[Entity]: ...

class FactLookup(Protocol):                             # world/store：判重与冲突所需的只读查询
    def by_source_id(self, world_id: WorldId, source_id: str) -> Fact | None: ...
    def by_dedupe_key(self, world_id: WorldId, key: str) -> Fact | None: ...
    def effective_world_facts(self, world_id: WorldId) -> Sequence[Fact]: ...   # 03 §11.2 取 layer=world 且未全局终止

class ChannelServices(Protocol):                        # channel（仅 ScriptImporter）
    def create_channel(self, world_id, title, preset, seats: Sequence[SeatSpec]) -> Channel: ...
    def open_sub_channel(self, act_id, kind, member_seat_ids) -> SubChannel: ...
    def append_event(self, spec: EventSpec) -> Event: ...

class TimelineServices(Protocol):                       # timeline（仅 ScriptImporter）
    def open_draft(self, branch_id) -> Act: ...
    def commit(self, act_id) -> Act: ...

class ActRecordWriter(Protocol):                        # 数据属 rehearsal，store 实现（仅 ScriptImporter）
    def write(self, act_id, record: ActRecord) -> None: ...   # 导入的幕需要 direction/cast/summary 以满足 commit 前置

class Extractor(Protocol):                              # llm 网关实现；受限输出
    def extract_rulebook(self, chunk_text: str, ctx: ExtractionContext) -> RulebookExtraction: ...   # purpose="rulebook_extract"
    def split_scenes(self, text: str) -> Sequence[SceneSpan]: ...                                      # purpose="script_split"（P2）
    def extract_scene(self, scene_text: str, ctx: ExtractionContext) -> SceneExtraction: ...          # purpose="script_extract"（P2）

class PdfTextExtractor(Protocol):                       # 可选适配器；fireside[pdf-import] extra 提供 pypdf
    def extract(self, data: bytes) -> str: ...

class FileStore(Protocol):
    def put(self, job_id: ImportJobId, filename: str, data: bytes) -> StoredRef: ...
    def read(self, ref: StoredRef) -> bytes: ...

class PolicyProvider(Protocol):
    def allow_pdf(self) -> bool: ...

class ExchangeSchema(Protocol):                         # fireside-export 提供的校验器
    def validate(self, doc: Mapping) -> Sequence[SchemaError]: ...   # 空 = 合法；SchemaError{json_path, message}

class ImportRepository(Protocol):
    def add_job / get_job / update_job
    def add_items(self, items) / list_items(job_id, status?, limit, cursor) / update_item
    def upsert_chunks(self, chunks) / next_pending_chunk(job_id) / mark_chunk(job_id, index, status, error?)

class Importer(Protocol):                               # 扩展点 entry point "fireside.importers"
    kind: ClassVar[str]
    accepts: ClassVar[frozenset[str]]                   # 扩展名白名单
    def start(self, job: ImportJob, source: bytes) -> None: ...
    def step(self, job: ImportJob) -> bool: ...        # 处理一块，返回是否还有下一块（可续跑）
```

另需 `kernel` 的 `Clock` `EventBus`（`ImportProgressed`）`Repositories`（用例首参 `repos`）`TransactionScope`（后台导入作业逐块开短写事务，D-056），以及 `Gateway` 的用量归因（`UsageRecord.import_job_id` 由 llm 适配器从 `ctx` 取）。

### 3.2 提供（application）

| 用例 | 说明 |
|---|---|
| `LoadModule(file, into_world_id?)` | 同步；返回 `ImportJob`（`done` 或 `proposed`）+ `world_id` |
| `StartRulebookImport(file, into_world_id?, name?)` | 校验类型与策略 → 建 job（`uploaded`）→ 投递后台 `ContinueImport` → 202 |
| `ContinueImport(job_id)` | 后台任务体：循环 `Importer.step` 直到无块；每块一事务；发布进度 |
| `AcceptItems(job_id, item_ids? \| all)` | 实体先于 fact；解析 `structured_by_name`；写世界层 fact |
| `RejectItems(job_id, item_ids? \| all)` | |
| `GetImport(job_id, item_filter, page)` | |
| `StartScriptImport(file, world_id?, title)` | P2 |

**PDF 当前实现**：默认关闭；安装 `fireside[pdf-import]` 后，设置 `policy.import_allow_pdf: true`（或本次 CLI 的 `--allow-pdf`），容器装配 `PypdfTextExtractor`。提取器懒加载 pypdf，拒绝坏文件、无法解密的文件与无可提取文字的扫描件；每次最多 1000 页、32 MiB 解压内容流、1000 万字符。读取与提取在线程运行，不调用 OCR 或外部服务。缺依赖时保留安装提示。真实生成 PDF 的文字提取、流预算与策略装配有回归测试。

## 4. 内部结构与算法

### 4.1 包结构

```
fireside_import/
├── domain/   job.py item.py chunk.py ports.py errors.py normalize.py
├── application/
│   ├── module_loader.py      LoadModule
│   ├── rulebook.py           RulebookImporter（Importer 实现）+ Chunker
│   ├── script.py             ScriptImporter（P2）
│   ├── review.py             AcceptItems / RejectItems / GetImport
│   ├── runner.py             ContinueImport（步进循环、进度事件）
│   └── registry.py           ImporterRegistry（内建 + entry points）
└── prompts/                  抽取提示词中必须包含的约束清单（文本资源，不含具体措辞调优）
```

### 4.2 通用规则

- **判重键** `normalize_statement(s)`：去首尾空白、全角→半角标点、连续空白折叠、去句末标点、Latin 小写；哈希 `sha256[:16]`。实体键 `(kind, normalize_name(name))`，别名也参与匹配。
- **结构冲突**：候选 `structured` 的谓词 ∈ 单值谓词 `{located_in, status_is}`，且目标世界存在同 `(subject, predicate)`、不同 `object` 的生效世界层 fact → `conflicted`，记 `existing_fact_id`（零模型调用，`03 §10`）。
- **来源追溯**：每条写入的 fact `provenance = {kind: import, author_role: importer, import_job_id, source_id?}`，`layer = world`；因此**天然可导出为模组**（PRD §11.1），且不需要闸二判断（INV-5）。
- **知晓者缺省** `knowledge = {scope: common}`（规则书是公共知识）；交换文档保留原值。

### 4.3 ModuleLoader

```
LoadModule(file, into_world_id?):
  doc = json.loads(file)                                  # 非 JSON → E_IMPORT_INVALID
  errors = ExchangeSchema.validate(doc); if errors → E_IMPORT_INVALID{errors: [{path, message}]}
  major(doc.fireside_exchange) == 1 else E_IMPORT_INVALID
  doc.kind == "module" else E_IMPORT_INVALID("剧本请走 /imports/script")
  job = ImportJob(kind=module, mode = new_world if into_world_id is None else merge, source.sha256)

  if mode == new_world:
      W = WorldServices.create_world(doc.world.name, doc.world.description,
                                     origin={kind: imported, source_ref: doc.id}, license_note=doc.world.license_note)
      remap: dict[str, str] = {}
      for e in doc.entities:  new = create_entity(W, spec_from(e));  remap[e.id] = new.id   # profile 含 play_notes / sheet
      for f in doc.facts:
          spec = spec_from(f); spec.structured = remap_ids(f.structured, remap); spec.knowledge.known_by = [remap[x] for x in ...]
          spec.provenance = {kind: import, author_role: importer, import_job_id: job.id, source_id: f.id}
          create_fact(W, spec)                              # layer 强制 world（schema 已保证 module 只有 world 层）
      items 全部记为 accepted（审计用）；job.status = done
      # 明确不创建：任何 event、FactTermination、channel、branch  → AC-IMP-02

  else (merge):
      existing = EntityQuery.entities(into_world_id)
      for e in doc.entities: 匹配 (kind, normalize_name) 或别名 → 复用 id；否则 create_entity → remap
      for f in doc.facts:
          if FactLookup.by_source_id(W, f.id) or by_dedupe_key(W, key(f)) → item(rejected, reason=duplicate)
          elif structural_conflict(f) → item(conflicted, conflict={existing_fact_id})
          else → create_fact(...) ; item(accepted)         # 用户自己的模组数据，无冲突即直接落库
      job.status = done if items_conflicted == 0 else proposed   # 冲突项等人裁决（AC-IMP-05）
  return job, W.id
```

**幂等**：合并模式以 `source_id` 判重，同一文档重复加载不产生重复 fact（AC-IMP-01）。新世界模式每次加载都是一个新世界（用户可能就是想要两份）；响应附 `hint: 已存在来源相同的世界 wld_…`（若有）。

**素材还原**（`30-contracts/03 §7`，M9）：输入为 `.zip` 时先解包校验 `document.json`；`assets[]` 逐条：`assets/<sha256>.<ext>` 存在 → `AssetRestorer.restore(world_id, asset, bytes)`（`store` 实现：`BlobStore.put` 去重 → 建 `media_assets` 行，`provenance.kind = imported`、`provenance.origin = 原出处`、`import_job_id`）→ 按 `bindings` 与 `entities[].avatar` / `world.cover` 建绑定（目标 id 经 remap）。字节缺失的清单项 → 记入 `stats.assets_missing`，不阻塞导入。素材不进审阅列表（它不是 fact，无冲突概念）。**出处不可洗白**：来源文档里 `generated` 的素材还原后 `origin.kind = generated` 仍可见。

### 4.4 RulebookImporter

```
start(job, source):
  ext = 扩展名白名单 {md, txt, json}；pdf 仅当 policy.allow_pdf（否则在 StartRulebookImport 阶段即 E_IMPORT_POLICY，不建 job）
  text = 解码（utf-8 / gb18030 探测）| PdfTextExtractor.extract(pdf)
  if json: 若是交换文档 → 提示改走 LoadModule（E_IMPORT_INVALID）；否则视为纯文本
  chunks = Chunker(text).split()   →  upsert_chunks；job.status = parsing；stats.chunks_total

Chunker（Q-013 缺省）:
  1. 按 Markdown 标题（#..####）切成节，记录 section_path
  2. 节 > 2000 字符 → 按空行段落累加切分，单块 ≤ 2000；单段 > 2000 → 按句号硬切
  3. 每块前缀 section_path 作为上下文头（不计入 2000）
  4. 块 sha256 → 幂等键

step(job):
  chunk = next_pending_chunk(job.id); if None → job.status = proposed; return False
  ctx = ExtractionContext(known_entities = 目标世界实体名 + 本 job 已提出的实体名, predicates = 13 谓词表,
                          section_path, world_name)
  try:
      out = Extractor.extract_rulebook(chunk.text, ctx)      # 受限输出 RulebookExtraction
  except ModelOutputInvalid:
      mark_chunk(failed, error); stats.chunks_failed += 1; return True          # 跳过该块，继续
  for e in out.entities: dedupe → item(entity, proposed) 或跳过（已存在 / 已提出）
  for f in out.facts:
      key = dedupe_key(f.statement)
      if by_dedupe_key(W, key) or 本 job 已有同 key → item(fact, rejected, reason=duplicate)
      elif structural_conflict(f) → item(fact, conflicted)
      else → item(fact, proposed, source_excerpt = f.source_span 对应原文)
  mark_chunk(done); stats.chunks_done += 1; cursor.next_chunk_index += 1
  publish ImportProgressed{job_id, done, total, stage: parsing}     → 推送 import.progress（世界话题）
  return True
```

`RulebookExtraction`（受限输出 schema）：

```
{ entities: [{kind, name, aliases[], summary, attributes?, profile?}],
  facts:    [{statement, structured?: {subject_name, predicate ∈ 13 谓词, object_name | literal, qualifier?},
              knowledge?: {scope: common}, presentation?: boxed | gm_notes, tags[], source_span: {start, end}}] }
```

**抽取提示词必须包含的约束**（`prompts/rulebook.md`，措辞属实施）：闸一——只抽"约束未来"的内容（规则、地理、势力关系、能力、限制），不抽叙述性例子与流程说明；谓词只能取词表内值，取不到就不填 `structured`；不得虚构原文没有的实体；每条 fact 给出 `source_span`。

**续跑**：进程重启后 `ContinueImport` 对所有 `status = parsing` 的 job 重新入队，从 `next_pending_chunk` 继续；已 `done` 的块不重做（AC-STO-06 同类语义）。提供方不可用时 job 转 `failed(E_PROVIDER_UNAVAILABLE)` 且 `cursor` 保留，用户修好 key 后通过 `POST /imports/{id}/resume` 续跑（`01-rest-api.md §10`）。

### 4.5 AcceptItems

```
AcceptItems(job, item_ids | all):
  job.status = accepting
  一事务:
    实体项先落：create_entity → item.created_ref；name → id 映射表（含既有实体）
    fact 项：解析 structured_by_name → ids（失败 → structured=None）；known_by 名字 → ids
             create_fact(W, spec(layer=world, provenance import + source_excerpt 摘要))
    conflicted 项被显式接受 = 用户选"新值作数"：create_fact + FactTermination(existing, act_id=null, cause=revision, note=import)
  stats 更新；若无 proposed/conflicted 剩余 → job.status = done，否则回到 proposed
```

`RejectItems` 只改状态与 `reason=user`（`conflicted` 被拒 = `conflict_kept_existing`）。

### 4.6 ScriptImporter（P2，PRD §11.2）

```
start: text → Extractor.split_scenes → SceneSpan[]（标题 / INT.EXT. / 空行模式优先，模型兜底）
       建 Channel(world_id 或新世界, preset=screenwriter)；席位 = 全剧出场角色（实体按名匹配或新建）
step(scene):
  x = Extractor.extract_scene(scene_text, ctx)
      → { present: [names], is_private: bool, lines: [{speaker?, kind: speech|narration|action, text}],
          claims: [{speaker, statement, structured?}],          # 某人声称的 → 信念层
          narrated_facts: [{statement, structured?}] }          # 叙述确立的 → canon 候选
  act = open_draft(branch); ActRecordWriter.write(act, direction={text: scene 标题, granularity: scene}, cast=present 席位,
                                                    summary={achievement: [], deviations: [], candidates: [...], facts_invoked: []})
  if is_private: sub = open_sub_channel(act, private, present 席位)；事件写入 sub（受众 = present）
  else: 事件写入主公屏（受众 = present + 驱动席）
  for line in lines: append_event(kind, author = 说话人席位 | driver（旁白）, text)
  for c in claims:   item(fact, proposed, structured = {subject: speaker, predicate: believes, object: literal}, knowledge={secret, known_by:[speaker]})
  for n in narrated_facts: item(fact, proposed)   # 接受时落 channel 层（provenance import）；上提到世界层走 curation.promote
  commit(act)
自检（全部场景处理完）:
  对每个 claim / 反转（extract_scene 标 `reveal_to: [names]` 的信息 I）：检查接收者此前是否在任何承载 I 的事件受众中；
  若"此前已在受众中却被当作新信息" 或 "此前从未在受众中却表现为已知" → 记入 self_check.unexplained[]（PRD §11.2 的免费自检信号）
  报告随 job 返回；不阻塞导入
```

剧本导入产出的 fact 是 **channel 层**（`author_role = importer` 但 `layer` 由用户在接受时选择，缺省 channel；反补世界层用 `promote`），这是 PRD §11.1 "剧本进 channel 层并反补世界层"的直译。

## 5. 关键流程

### 5.1 加载模组并开桌

```mermaid
sequenceDiagram
  autonumber
  participant UI as 导入页/书房
  participant API as server
  participant IM as import.LoadModule
  participant SCH as ExchangeSchema(export)
  participant W as world
  UI->>API: POST /imports/module (multipart, into_world_id?)
  API->>IM: LoadModule(file, into?)
  IM->>SCH: validate(doc)
  SCH-->>IM: [] 或 errors → E_IMPORT_INVALID
  IM->>W: create_world(origin=imported) / create_entity ×N / create_fact ×M（provenance import）
  IM-->>API: ImportJob(done) + world_id
  API-->>UI: 201
  UI->>API: POST /channels {world_id, preset, seats}  （开桌：旧演出的事不存在）
```

### 5.2 规则书导入（后台、可续跑）

```mermaid
sequenceDiagram
  participant UI as 导入页
  participant API as server
  participant IM as import
  participant T as 任务执行器
  participant X as Extractor(llm)
  participant BUS as EventBus→实时推送(世界话题)
  UI->>API: POST /imports/rulebook (multipart)
  API->>IM: StartRulebookImport → 类型/策略校验 → job(uploaded) → chunks
  API-->>UI: 202 ImportJob
  API->>T: schedule ContinueImport(job)
  loop 每块（一事务）
    T->>X: extract_rulebook(chunk, ctx)
    X-->>T: RulebookExtraction
    T->>IM: 判重 / 结构冲突 → ImportItem(proposed|rejected|conflicted)
    T->>BUS: ImportProgressed → import.progress
  end
  T->>IM: job.status = proposed
  UI->>API: GET /imports/{id}?status=proposed → 审阅
  UI->>API: POST /imports/{id}/accept {all: true}
  API->>IM: AcceptItems → 实体 → 世界层 fact → job done
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 上传 `.pdf` 且策略关闭 | `403 E_IMPORT_POLICY`，不建 job、不存文件；`policy_snapshot` 无从记录 |
| 策略开启但未安装 `fireside[pdf-import]` | `E_IMPORT_INVALID`（message 提示安装）——策略允许≠能力具备，需诚实提示 |
| 非 UTF-8 文本 | 探测 gb18030 / utf-16；仍失败 → `E_IMPORT_INVALID` |
| 交换文档 `kind = script` 走 `/imports/module` | `E_IMPORT_INVALID` 指向 `/imports/script` |
| 交换文档次版本高于本实现 | 接受（忽略未知字段）；主版本不同 → `E_IMPORT_INVALID` |
| 文档内 `structured` 引用不存在的实体 id | schema 层放行，装载时 `structured = null` 并记 warning（不丢 fact）|
| 合并模式实体同名不同 kind | 不匹配，新建实体 |
| 单块模型输出不合法 | 该块 `failed`，继续下一块；`stats.chunks_failed` 可见；审阅页显示"N 块未能解析" |
| 提供方不可用 | job `failed(E_PROVIDER_UNAVAILABLE)`，`cursor` 保留可续跑 |
| 进程重启 | `parsing` 的 job 自动续跑；`accepting` 的 job 因单事务回滚到 `proposed` |
| 同一 job 并发 `accept` | 行级互斥（`BEGIN IMMEDIATE`）；第二个等待后按剩余项执行 |
| 接受时 `structured_by_name` 指向被拒实体 | `structured = null`，fact 仍写入 |
| 超大规则书（数万块）| 顺序处理 + 进度；无上限，但 `stats` 给出预计；报价走网关（每块一次调用）|
| 抽取结果含谓词外的 predicate | 受限输出 schema 拒绝 → 修复重试 → 仍失败则该 fact `structured = null` |
| 用户删除目标世界 | 后续 step 发现世界不存在 → job `failed(E_NOT_FOUND)` |

## 7. 验收与测试

守护的不变式：**INV-4**（只产出 entity / fact；模组装载绝不产生 event 或终止记录）、**INV-5**（导入产物 `author_role = importer` → 世界层，零判断）、**INV-8**（审阅项文案无技术词；无评分）；配合 **INV-9**（每块抽取调用带 `import_job_id` 入账）。

对应验收：AC-IMP-01 … AC-IMP-06；往返支撑 AC-EXP-01。

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-IMP-01 | I | 加载示例模组为新世界：实体 / fact 数量一致；所有 id 已重映射且 `provenance.source_id` 保留；`World.origin = imported` | AC-IMP-01 |
| T-IMP-02 | I | 同一文档合并加载两次到同一世界：第二次全部 `rejected(duplicate)`，fact 数不变 | AC-IMP-01 |
| T-IMP-03 | I | 从"守卫已死"分支导出的模组加载 → 新世界 `effective_facts` 含守卫在门口；`events` / `fact_terminations` 表对该世界为空；开桌成功 | AC-IMP-02, INV-4 |
| T-IMP-04 | U | schema 校验失败返回 `E_IMPORT_INVALID` 且 `errors[].path` 为 JSON 指针；主版本 2 被拒；次版本 1.7 被接受 | AC-IMP-01 |
| T-IMP-05 | I | Markdown 规则书（3 节 / 7 块）：`chunks_total = 7`；进度事件 7 次；`proposed` 项含 `source_excerpt`；`accept all` 后 fact `layer = world`、`author_role = importer`；随后导出模组包含它们 | AC-IMP-03 |
| T-IMP-06 | U | Chunker：标题优先；> 2000 字符节按段落切；单段超长按句切；块 sha256 稳定 | Q-013 |
| T-IMP-07 | I | `allow_pdf=false` 上传 PDF → 403 且无 job / 无文件；`allow_pdf=true` 装配真实 pypdf；小型 PDF 可提取文字，坏文件与预算超限拒绝 | AC-IMP-04, D-024 |
| T-IMP-08 | I | 合并模式：同名实体复用 id；`李四 located_in 城外` 与既有 `李四 located_in 雾郡` → `conflicted`；job `proposed`；接受该项 → 新 fact + 既有 `revision(null)` 终止 | AC-IMP-05 |
| T-IMP-09 | I | 第 3 块模型输出不合法（替身注入）→ 该块 `failed`，其余 6 块完成，job `proposed`，`stats.chunks_failed = 1` | §6 |
| T-IMP-10 | I | 第 4 块后杀进程 → 重启 → 从第 5 块续跑；前 4 块不重复调用抽取（网关替身计数）| §4.4 续跑 |
| T-IMP-11 | U | `normalize_statement`：全半角、空白、句末标点、大小写归一；不同语句不碰撞（抽样）| §4.2 |
| T-IMP-12 | I | 抽取调用的 `UsageRecord.import_job_id` 全部非空且合计 == `job.stats` 记录的调用次数 | INV-9 |
| T-IMP-13 | U | `default layer`：任意 `ImportItem(fact)` 接受路径下 `layer == world`、`author_role == importer`；用"调用即失败"网关替身运行接受流程 → 无调用 | INV-5, V-5b |
| T-IMP-14 | I（P2）| 剧本样本（含一场密谈、一次反转）：幕数 = 场数；密谈场为 private 子 channel 且受众正确；反转前接收者不在承载信息的受众中 → `unexplained = []`；改造样本让信息提前泄露 → `unexplained` 非空 | AC-IMP-06 |
| T-IMP-15 | S | 审阅项 / 进度 / 错误文案过禁用词表 | INV-8 |

**素材补充用例**（M9）：`T-IMP-16`（I）bundle 导入：素材数 = 清单数 − 缺字节数；同 sha256 的素材在库里只一个 blob；`origin.kind` 保留；绑定目标已 remap；`T-IMP-17`（I）纯 `.json` 模组含 `assets[]` 清单但无字节 → `stats.assets_missing = n`，世界与 fact 正常落库（AC-IMP-07）。
