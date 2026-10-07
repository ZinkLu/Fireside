# 10 · export（导出）

> 包：`fireside-export` · 层：与 `rehearsal` `import` 同层（`00-monorepo.md §2`）· 守护：INV-4、INV-6（只读）、INV-8、INV-9 · 里程碑：M4（json / markdown / html / pdf）、M8（foundry）

## 1. 职责与边界

**一句话**：把已经存在的 fact 与 event 投影成两种交付物——模组与剧本——并渲染成 PRD §7.4.6 的三层承载格式（可交换 JSON、可读 Markdown / HTML / PDF、可跑 Foundry）。

**负责**

- `ExportJob` 的生命周期（`queued → rendering → ready | failed`）与产物存储、下载、HTML 预览
- 两种投影：`ModuleProjection(world_id)`、`ScriptProjection(branch_id)` → `ExchangeDocument`
- `exchange-1.1.schema.json` 的**唯一**发布点（JSON Schema 2020-12）；`import` 与 `samples` 都引用它
- 渲染器注册表（entry point `fireside.renderers`）与五个内建渲染器
- 可选 `prose_polish`：本包**唯一**的模型介入点，只改措辞，不改结构（PRD §7.4.3）

**不负责**

- 判定一条 fact 属于哪一层、是否生效（`world` / `curation` 已决定；本包只按 `03-domain-model.md §11.2 / §11.3` 查询）
- 任何统计、对照、诊断（`insight`）
- 读交换文档（`import`）；本包只保证 schema 唯一且被两端共同校验
- 界面上的"打印为 PDF"按钮（前端，D-023）

**三条硬规则**（PRD §7.4.3 的模块化表述）

1. **结构决策零模型调用**：导什么、分到哪层、什么顺序，全部由查询与规则表决定。`prose_polish` 关时本包对 `llm` 的调用次数必须为 0（AC-EXP-05）。
2. **段段可追溯**：可读层每一个段落都带 `fact` / `event` / `entity` 锚点，能反查到库中记录（AC-EXP-03、V-4b）。
3. **可读层遵守禁用词表**：`06-glossary.md §7` 明确"含导出的可读层"。渲染模板用"设定 / 发生的事 / 平行线 / 正传 / 私下"，不出现 fact / event / branch 等词（INV-8）。

**依赖**（`04-architecture.md §3`）：直接依赖 `world` `channel` `timeline` 的 application 查询；`rehearsal` 的 `ActRecord` 与 `Annotation`、`media` 的素材清单（`AssetQuery`）、`llm` 的网关都通过本包 domain 声明的端口注入，由 `store` / `llm` 实现。本包不 import `rehearsal` / `media`（同层）。素材只是装饰：内容层的构建与 golden 不受素材影响（V-4c）。

## 2. 领域模型

复用 `03-domain-model.md` 的 `Fact` `FactTermination` `Event` `SubChannel` `Act` `Branch` `Seat` `Entity` `ActRecord` `Annotation`（全部只读）。本模块特有：

### 2.1 ExportJob（展开 §9）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `exp_…` | 同时是交换文档的 `id` |
| `kind` | `module \| script` | |
| `target` | `{world_id} \| {branch_id}` | |
| `format` | `json \| bundle \| markdown \| html \| pdf \| foundry` | `bundle` = zip：`document.json` + `assets/<sha256>.<ext>`，是唯一携带素材字节的格式；`json` 只带素材清单 |
| `options` | `ExportOptions` | 见 2.2 |
| `status` | `queued \| rendering \| ready \| failed` | json / markdown / html 在请求内直接到 `ready`；pdf / foundry 走后台 |
| `document_ref` | `ArtifactRef` | **总是**产出的 `document.json`（交换文档）；其他格式都从它渲染 |
| `artifact_ref` | `ArtifactRef`? | 请求格式的产物 |
| `artifact` | `{mime, size_bytes, filename}`? | |
| `snapshot` | `{branch_tip_act_id?, world_updated_at, llm_calls: int}` | 构建时的快照信息与本次模型调用计数（测试断言用）|
| `error` | `{code, message, renderer?}`? | |
| `created_at` / `ready_at` | | |

### 2.2 ExportOptions

| 字段 | 缺省 | 适用 | 说明 |
|---|---|---|---|
| `include_author_notes` | `true` | script | 方向、总结、批注 → 作者备注层 |
| `include_ooc` | `false` | script | 桌外事件 → "设计者备注"层（PRD §7.4.4）|
| `reveal_private_scenes` | `true` | script | 私下场次照常导出（PRD §6.5）；关则只留降级摘要 |
| `gm_notes` | `true` | module | 关 = 玩家版讲义，只含 boxed 层 |
| `include_usage` | `true` | script / json | 仅进 JSON（schema 有 `usage` 段）；**可读层永不渲染用量**（Q-020）|
| `prose_polish` | `false` | 两者 | 开 → 渲染层措辞润色（§4.6）|
| `include_media` | `all`（json / bundle / markdown / html / pdf）· `uploaded_only`（foundry）| 两者 | `none \| uploaded_only \| all`：素材清单与字节取哪些出处；`foundry` 缺省不带生成素材（PRD §12.3 "可跑层高调"，D-046）；清单里每条素材都带 `provenance`，生成的永远标为生成 |
| `locale` | `zh-CN` | 两者 | 模板资源 |

### 2.3 ExchangeDocument（值对象）

与 `30-contracts/03-exchange-schema.md` 逐字段对应，构建后**立即**用 schema 校验（失败视为程序缺陷 → `E_EXPORT_FAILED`）。补充两点澄清（契约示例未写明）：

- `entities[].profile` 含 `play_notes`（世界数据，往返需要）；渲染时归 GM notes 层。
- `acts[].events[].audience` 只列**角色**实体 id；驱动席不列（作者恒全知，无需表达）。

### 2.4 RenderTree（渲染中间表示）

所有可读层渲染器都从同一棵树序列化，保证 Markdown / HTML / PDF / Foundry 内容与锚点一致：

```
RenderTree { title, subtitle?, meta: {kind, world, generated_at}, sections: Section[] }
Section     { id, level, heading, layer: Layer, blocks: Block[], children: Section[] }
Layer       = body | boxed | gm_notes | author_notes | designer_notes
Block       = SceneHeader{depth, title, time?, place?, setting?}
            | Narration{text, anchor} | Speech{speaker, text, anchor} | Action{actor, text, anchor}
            | StageCue{text, anchor} | Paragraph{text, anchors[]} | Quote{text, anchors[]}
            | List{items[]} | Table{rows}
Anchor      { kind: fact | event | entity, id }
```

### 2.5 Artifact / ArtifactRef

`Artifact { mime, filename, data: bytes | path }`；`ArtifactRef` 是 `ArtifactStore` 内部的定位符（相对路径）。

## 3. 端口

### 3.1 依赖端口（本包 domain 声明，外部实现）

```python
class ModuleFactsQuery(Protocol):                       # world；03 §11.3 出生值
    def module_facts(self, world_id: WorldId) -> Sequence[Fact]: ...

class LineageFactsQuery(Protocol):                      # world + timeline 联合查询，store 实现
    def facts_on_lineage(self, world_id: WorldId, channel_id: ChannelId,
                         lineage: Sequence[ActId]) -> Sequence[FactOnLineage]: ...
    # FactOnLineage { fact, born_depth: int | None, terminated_at_depth: int | None }
    # 规范：f 入选 ⇔ ∃ X ∈ lineage: f ∈ effective_facts(W, C, X)（03 §11.2）

class LineageProvider(Protocol):                        # timeline
    def branch(self, branch_id: BranchId) -> Branch: ...
    def lineage(self, act_id: ActId) -> Sequence[Act]: ...       # 只含 committed
    def canon_branch_id(self, channel_id: ChannelId) -> BranchId | None: ...

class AuthorViewEventsQuery(Protocol):                  # channel；03 §11.4 author_view_events
    def events_for_acts(self, act_ids: Sequence[ActId]) -> Sequence[Event]: ...
    def sub_channels_for_acts(self, act_ids: Sequence[ActId]) -> Sequence[SubChannel]: ...

class ChannelQuery(Protocol):                           # channel
    def channel(self, channel_id: ChannelId) -> Channel: ...
    def seats(self, channel_id: ChannelId) -> Sequence[Seat]: ...

class EntityQuery(Protocol):                            # world
    def world(self, world_id: WorldId) -> World: ...
    def entities(self, world_id: WorldId) -> Sequence[Entity]: ...   # 角色含 profile

class ActRecordQuery(Protocol):                         # 数据属 rehearsal，store 实现
    def records(self, act_ids: Sequence[ActId]) -> Mapping[ActId, ActRecord]: ...

class AnnotationQuery(Protocol):                        # 数据属 rehearsal，store 实现
    def annotations(self, channel_id: ChannelId, act_ids: Sequence[ActId]) -> Sequence[Annotation]: ...

class AssetQuery(Protocol):                             # 数据属 media，store 实现（19-media.md §5.3）
    def assets_for_world(self, world_id: WorldId, include: Literal["none", "uploaded_only", "all"]) -> Sequence[ExportAsset]: ...
    def assets_for_branch(self, branch_id: BranchId, include: ...) -> Sequence[ExportAsset]: ...   # 世界级 + 该剧本 / 血统上各幕的绑定
    # ExportAsset { asset: MediaAsset, bindings: [{target_kind, target_id, slot, sort_order}], blob: BlobRef }

class BlobStore(Protocol): ...                          # kernel；bundle 打包时 open(blob)

class ArtifactStore(Protocol):                          # 文件系统适配器（store 提供，14-store.md §4.13）
    def put(self, job_id: ExportJobId, filename: str, data: bytes, mime: str) -> ArtifactRef: ...
    def open(self, ref: ArtifactRef) -> BinaryIO: ...
    def size(self, ref: ArtifactRef) -> int: ...

class ProseGateway(Protocol):                           # llm；仅 prose_polish=true 时被调用
    def polish(self, blocks: Sequence[ProseBlock], *, job_id: ExportJobId) -> Sequence[ProseBlock]: ...
    # 实现固定 purpose="render_prose"，并把 job_id 写入 UsageRecord（INV-9）

class ExportJobRepository(Protocol):
    def add(self, job: ExportJob) -> None: ...
    def get(self, job_id: ExportJobId) -> ExportJob: ...
    def update(self, job: ExportJob) -> None: ...

class Renderer(Protocol):                               # 扩展点，entry point "fireside.renderers"
    format: ClassVar[str]          # "json" | "markdown" | "html" | "pdf" | "foundry" | …
    mime: ClassVar[str]
    is_async: ClassVar[bool]       # True → 后台任务
    def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact: ...
```

另需 `kernel` 的 `Clock`、`EventBus`（发布 `ExportReady`）、`Repositories`（用例首参 `repos`）与 `TransactionScope`（后台渲染作业分步开短写事务，D-056）。

### 3.2 提供（application）

| 用例 | 签名 | 说明 |
|---|---|---|
| `CreateExport` | `(cmd: {kind, target, format, options}) -> ExportJob` | 建 job → 建文档 → 校验 → 存 `document.json` → 同步渲染或投递后台 |
| `RenderExport` | `(job_id) -> ExportJob` | 后台任务体（pdf / foundry）|
| `GetExport` | `(job_id) -> ExportJob` | |
| `DownloadExport` | `(job_id) -> (Artifact 流, mime, filename)` | 前置 `status = ready` |
| `PreviewExport` | `(job_id) -> str` | 任何 job 都可预览：从 `document.json` 现场跑 `HtmlRenderer`（结果缓存于 job 目录）|
| `build_module_document` / `build_script_document` | 纯函数（给定查询结果）| 可单测 |
| `compose_tree` | `(doc, options) -> RenderTree` | 纯函数 |
| `RendererRegistry` | `get(format) -> Renderer`；启动时加载内建 + entry points | 未知 format → `E_VALIDATION` |

## 4. 内部结构与算法

### 4.1 包结构

```
fireside_export/
├── domain/
│   ├── job.py            ExportJob, ExportOptions, 状态转移
│   ├── document.py       ExchangeDocument 及子结构（dataclass, frozen）
│   ├── tree.py           RenderTree / Block / Anchor
│   ├── ports.py          §3.1 全部 Protocol
│   └── errors.py         ExportFailed(E_EXPORT_FAILED), UnknownFormat(E_VALIDATION)
├── application/
│   ├── projections.py    build_module_document / build_script_document
│   ├── compose.py        compose_tree（规则表 §4.4）
│   ├── polish.py         prose_polish 编排
│   ├── use_cases.py      CreateExport / RenderExport / GetExport / DownloadExport / PreviewExport
│   └── registry.py       RendererRegistry
├── renderers/            json.py markdown.py html.py pdf.py foundry.py（纯函数式序列化，无 IO）
├── templates/zh-CN/      文案资源（章节名、层标题、舞台提示括号、幕号数字）
└── schemas/exchange-1.1.schema.json
```

`renderers/` 属于领域包内的纯计算（把树变成字节串），不做文件 / 网络 IO，因此不违反 A3；写文件由 `ArtifactStore` 完成。

### 4.2 ModuleProjection

```
build_module_document(world, entities, facts = ModuleFactsQuery.module_facts(W), options, clock):
  assert all(f.layer == world for f in facts)                 # 查询已保证；再断言一次
  doc.kind = "module"
  doc.entities = [to_exchange_entity(e) for e in entities if e.status == active]
  doc.facts    = [to_exchange_fact(f) for f in facts]         # 不带 terminated_at_depth
  # 明确不含：任何 event、任何 channel 层 fact、任何终止记录、channel/branch/seats/acts/annotations 段
  doc.provenance_note = note(prose_polish=options.prose_polish)
```

`to_exchange_fact`：`presentation` 缺省由 `knowledge.scope` 推导（common → boxed，secret → gm_notes），显式值优先；`provenance.born` 由 `born_act_id` 解析为 `{act_depth, branch_name}`（世界层的出生幕只是出处，D-027）。

**D-005 落点**：`ModuleFactsQuery` 已忽略 `cause ∈ {event, resolution}` 的终止；本包不再碰终止记录。"守卫被杀"后导出，守卫仍在门口（AC-EXP-01）。

### 4.3 ScriptProjection

```
build_script_document(branch, channel, world, entities, seats, lineage_acts, records, events, sub_channels,
                      facts_on_lineage, annotations, canon_branch_id, options):
  L = [a.id for a in lineage_acts]                       # 只含 committed；草稿不导出
  doc.channel = {id, title, preset: channel.permissions.preset, permissions}
  doc.branch  = {id, name, is_canon: branch.id == canon_branch_id}
  doc.seats   = [{id, entity_id, occupant_kind: driver | agent | human}]   # role=driver 的席位 → "driver"
  seat_entity = {s.id: s.entity_id for s in seats}
  doc.facts   = [to_exchange_fact(fol.fact) + {terminated_at_depth: fol.terminated_at_depth}
                 for fol in facts_on_lineage]
  for act in lineage_acts (按血统顺序):
      rec = records[act.id]
      evs = sorted(events where act_id == act.id, key = seq)
      out_events = []
      for e in evs:
          scope = "main" if e.sub_channel_id is None else sub_channels[e.sub_channel_id].kind   # private|director|adjudication|ooc
          if scope == "ooc" and not options.include_ooc: continue
          if scope == "private" and not options.reveal_private_scenes and e.kind != degraded_summary: continue
          if scope == "director" and not options.include_author_notes: continue
          out_events.append({id, seq, scope, sub_channel_id, kind, text, structured,
                             audience: [seat_entity[s] for s in e.audience_seat_ids if seat_entity[s]],  # 驱动席不列
                             author: seat→{kind: seat, entity_id} | driver→{kind: driver} | system→{kind: system}})
      doc.acts.append({id, depth, title, scene, cast: rec.present_seat_ids,
                       direction: rec.direction if include_author_notes else None,
                       events: out_events,
                       summary: {achievement, deviations, candidates_adopted: [fact ids born at act]} if include_author_notes else None,
                       usage: rec.usage if options.include_usage else None})
  doc.annotations = annotations if include_author_notes else []
```

`candidates_adopted` = `facts_on_lineage` 中 `born_act_id == act.id` 的 fact id（不查 curation，仅用已有数据）。

### 4.4 Composer：ExchangeDocument → RenderTree（层的规则表）

| 来源 | 模组 | 剧本 |
|---|---|---|
| `entity.name / aliases / summary` | `boxed` | 登场表（`body`）|
| `entity.profile.persona / voice / motivation / initial_beliefs / play_notes / sheet` | `gm_notes` | `author_notes`（人物小传附录）|
| `fact.presentation = boxed` | `boxed`，挂在主语实体节下；无结构化主语 → "其他设定"节按 `tags` 分组 | 设定章 `body`，附"自第 N 幕不再作数" |
| `fact.presentation = gm_notes` | `gm_notes`（`options.gm_notes=false` 时整层丢弃）| 设定章 `author_notes` |
| `event.scope = main`：narration / speech / action | — | `body`：Narration / Speech / Action |
| `event.kind = degraded_summary` | — | `body`：StageCue `〔…〕` |
| `event.scope = private` | — | `body` 子节"私下 · {成员名}"（PRD §6.5 读者可见）|
| `event.scope = director` | — | `author_notes`（缩排）|
| `event.scope = adjudication` | — | `gm_notes` |
| `event.scope = ooc` | — | `designer_notes`（仅 `include_ooc`）|
| `act.direction / summary` | — | `author_notes` |
| `annotations` | — | `author_notes`（"线头"）|
| `usage` | 不渲染 | 不渲染（Q-020）|

每个 Block 的 `anchor` 指向其来源记录；`Paragraph` 若合并多条 fact 则带多个锚点。**没有锚点的正文块不允许存在**（composer 末尾断言，V-4b）。

### 4.5 渲染器

| 渲染器 | 输入 | 要点 |
|---|---|---|
| `JsonRenderer` | doc | `json.dumps(ensure_ascii=False, indent=2, sort_keys=False)`，字段顺序与 schema 一致；这也是 `document.json` 本身 |
| `MarkdownRenderer` | tree | 模组模板：`# {world} · 模组` → 授权说明 → 世界概要 → 按实体种类分章（人物 / 地点 / 物件 / 势力 / 概念）→ 每实体：boxed 用 `>` 引用块，GM notes 用 `<details>` 折叠（Markdown 阅读器不支持时退化为缩排 `> **只有主持人看**`）→ 其他设定 → 附录：设定索引。剧本模板：`# {title}（{branch.name} · 正传?）` → 登场 → 设定（含"自第 N 幕不再作数"）→ 每幕：`## 第十二幕 · 标题` + 场次页头 `夜 · 内 · 城南酒馆` → 旁白用 `*斜体*` 标记（对应楷体）→ 台词 `**张三**：「…」` → 行动 `张三 …` → 舞台提示居中 `〔…〕` → 私下场次 `### 私下 · 王五与周衡` → 作者备注层 `> ▸ 方向 / 总结 / 线头`（缩排引用）。锚点以 HTML 注释写入：`<!-- fact:fct_… -->` / `<!-- event:evt_… -->`（Markdown 渲染不可见）|
| `HtmlRenderer` | tree | 自含单文件 HTML，内嵌打印 CSS：`@page { size: A4; margin: 18mm }`、页眉页脚（标题 / 页码用 CSS counters）、`.boxed { border-left: 3px solid }`、`.gm-notes { background: #f2f2f2; break-inside: avoid }`、`.stage-cue { text-align: center }`、每幕 `break-before: page`、`.author-notes { color: #666; margin-left: 2em }`。锚点为 `data-fact-id` / `data-event-id` / `data-entity-id` 属性。供 `GET /exports/{id}/preview` 与浏览器"打印 → 存为 PDF"（D-023）|
| `PdfRenderer` | tree（经 HtmlRenderer） | `is_async = true`；当前 renderer 使用 WeasyPrint；缺依赖 → `E_EXPORT_FAILED`。`fireside[pdf]` extra 已声明 WeasyPrint；除 Python extra 外，还需安装环境提供原生 Pango 与中文字体。真实 PDF 渲染回归已接入，CI 用 `FIRESIDE_REQUIRE_PDF=1` 将缺依赖视为失败；HTML 预览可由浏览器打印 PDF |
| `FoundryRenderer` | doc + tree（P2）| `is_async = true`；产出 zip：`module.json`（`id` = slug(world)，`title`，`description`，`version`，`compatibility {minimum: 11}`，`packs: [{name: "journal", type: "JournalEntry"}, {name: "actors", type: "Actor"}]`）+ `packs-src/journal/*.json`（模组正文按 §4.4 分节成 JournalEntry pages；boxed 与 GM notes 分成两页，GM 页 `ownership` 仅 GM）+ `packs-src/actors/*.json`（角色：名字、描述，**无数值**，Q-011）+ `README-INSTALL.md`（说明用 Foundry CLI `fvtt package pack` 把 `packs-src` 编成 LevelDB）。不产出 Scene（推演无地图）|

未来格式（EPUB 等）通过 entry point 注册，无需改本包。

### 4.6 prose_polish（唯一的模型介入点）

```
polish(tree):
  candidates = 所有 layer ∈ {boxed, body} 且 kind ∈ {Paragraph, Narration} 的块      # 台词、舞台提示、GM notes 不动
  for batch in chunks(candidates, 20):
      out = ProseGateway.polish(batch)         # purpose=render_prose；受限输出：每块返回 {anchor_ids 原样, text}
      校验：anchor_ids 与输入一致；文本非空；否则丢弃该块的润色结果、保留原文
  doc.provenance_note = "prose_polish=true；模型仅参与措辞，未参与导什么与分层的决定"
  job.snapshot.llm_calls += 调用次数
```

关时 `llm_calls == 0`，且集成测试用"调用即失败"网关替身运行整个导出（AC-EXP-05 / INV-9）。

### 4.7 追溯与校验

- 构建完成 → `jsonschema` 校验 `document.json`（Draft 2020-12）；失败 → `E_EXPORT_FAILED`（这是缺陷信号，不是用户错误）。
- 可读层：渲染后扫描锚点集合 ⊆ 文档 id 集合；集成测试再验证每个 id 在库中存在（AC-EXP-03）。
- 禁用词：渲染结果过 `06-glossary.md §7` 词表（技术词部分），命中即测试失败（V-8a 的导出分支）。

### 4.8 幕号与术语

`depth → 中文序数`（`cn_ordinal(12) = "第十二幕"`），两条平行线可各有"第九幕"（ADR-0001）。所有章节名、层标题来自 `templates/{locale}/`，与前端 i18n 共用术语表。

### 4.9 产物存储

`$FIRESIDE_HOME/exports/<job_id>/`：`document.json`（总有）、`<slug>.<ext>`（请求格式）、`preview.html`（首次预览后缓存）、`meta.json`（job 快照）。不自动清理（配置 `export.retention_days`，缺省关）；`ArtifactStore` 拒绝 `..` 与绝对路径。实现与素材的 `BlobStore` 在 `store` 同一模块，目录独立（作业级 vs 内容寻址）。

### 4.10 素材（`30-contracts/03 §7`）

- 清单：`AssetQuery` 按 `include_media` 取素材与绑定 → `document.assets[]`；`entities[].avatar`、`world.cover`、`acts[].scene` 等引用字段填素材 id。清单进 `json` 与 `bundle`，也进可读层（HTML 用 `/media/{id}/content` 或 `assets/` 相对路径；Markdown 用相对路径）。
- 字节：只有 `bundle` 打包 `assets/<sha256>.<ext>`（`ext` 由 mime 推导）；同一 blob 只打一份。`BundleRenderer` 是 `Renderer` 的一个实现，输出 zip。
- 出处：`assets[].provenance` 原样导出（`generated` 含模型名与描述快照，**不含**账本金额）；`prose_polish` 与素材无关。
- 硬规则不变：素材不影响内容层；`include_media=none` 的 golden 与 `all` 的内容层 diff 为空（V-4c）。
- Foundry：`uploaded_only` 缺省；带出的图片落 Actor `img` / JournalEntry 页图；生成素材若被显式包含，`module.json` 的 `description` 追加"含 AI 生成图像"字样（社区标签惯例，Q-041）。

## 5. 关键流程

### 5.1 同步导出（json / markdown / html）

```mermaid
sequenceDiagram
  autonumber
  participant UI as 导出页
  participant API as server
  participant EX as export.CreateExport
  participant Q as 查询端口(world/channel/timeline/store)
  participant R as Renderer
  participant FS as ArtifactStore
  UI->>API: POST /exports {kind, target, format, options}
  API->>EX: CreateExport(cmd)
  EX->>Q: 一个只读事务内取齐全部输入（WAL 快照）
  EX->>EX: build_*_document → schema 校验 → compose_tree
  EX->>FS: put(document.json)
  EX->>R: render(doc, tree, options)
  EX->>FS: put(artifact)
  EX-->>API: ExportJob(ready)
  API-->>UI: 201
  UI->>API: GET /exports/{id}/download
```

### 5.2 后台导出（pdf / foundry）

```mermaid
sequenceDiagram
  participant UI as 导出页
  participant API as server
  participant EX as export
  participant T as 任务执行器
  participant BUS as EventBus→SSE
  UI->>API: POST /exports {format: pdf}
  API->>EX: CreateExport → 文档已建并存好，job=queued
  API-->>UI: 202 ExportJob(queued)
  API->>T: schedule RenderExport(job_id)
  T->>EX: RenderExport → status=rendering → PdfRenderer → put → ready
  EX->>BUS: ExportReady(job) → SSE export.ready
  UI->>API: GET /exports/{id}/download
```

### 5.3 预览

`GET /exports/{id}/preview`：若 `preview.html` 存在直接返回；否则读 `document.json` → `compose_tree` → `HtmlRenderer` → 缓存 → 返回 `text/html`。任何 `status ≠ failed` 的 job 都可预览（文档在 `CreateExport` 阶段已产出）。

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 分支 tip 为空（从未定稿）| 剧本文档 `acts = []`，仍合法；可读层输出"尚无定稿的幕" |
| 分支有草稿 | 草稿不导出（只导 committed）；`snapshot.branch_tip_act_id` 记录导出基准 |
| 导出过程中分支前移 | 只读事务快照保证一致；不报错 |
| 世界无实体、无设定 | 空模组合法；可读层给出提示段 |
| fact 无 `structured` | 进"其他设定"节；锚点仍指向 fact id |
| fact 主语实体已 `archived` | 仍导出（历史真值），实体节标注"（已归档）」 |
| 受众席位已删除 | 受众解析跳过缺失席位（席位删除前置为无事件，理论不发生）|
| schema 校验失败 | `E_EXPORT_FAILED`，`error.message` 含 JSON 路径；记 error 日志（缺陷）|
| 未知 `format` | `E_VALIDATION` |
| PDF 依赖缺失 | `failed(E_EXPORT_FAILED, renderer=pdf)`；前端引导用预览打印 |
| 模型不可用且 `prose_polish=true` | 退化：保留原文，`provenance_note` 记"润色未完成"；不 fail 整个导出 |
| 润色返回锚点不一致 | 丢弃该块润色，保留原文 |
| 进程重启时 `rendering` | `failed(E_INTERRUPTED)`（`04-architecture.md §5.3`）；文档已存，用户可重新发起 |
| 磁盘满 / 写失败 | `failed(E_EXPORT_FAILED)`，不留半个产物（先写临时文件再 rename）|
| 超大剧本（数千事件）| 流式序列化 Markdown / HTML；JSON 一次性（单机可接受）；不分页 |

## 7. 验收与测试

守护的不变式：**INV-4**（只读 facts / events / entities，产物可追溯）、**INV-6**（只读，不改任何记录）、**INV-8**（可读层无技术词、无评分）、**INV-9**（润色调用入账并可计数为 0）。

对应验收：AC-EXP-01 … AC-EXP-07；间接支撑 AC-IMP-01/02/07（往返）与 AC-CLI-04。

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-EXP-01 | G | 示例世界：分支上 `守卫 located_in 门口` 被 event 终止后导出模组，golden 比对含守卫在门口 | AC-EXP-01 |
| T-EXP-02 | U | `build_module_document` 输入含 channel 层 fact / 终止 / event 的混合夹具 → 断言输出只含 world 层 fact、无 acts 段 | AC-EXP-01, INV-4 |
| T-EXP-03 | G | 含私聊、幕前指令、桌外、降级摘要的分支导出剧本：事件按 `(act, seq)`；私下子节存在；桌外缺省不含，`include_ooc=true` 时进设计者备注 | AC-EXP-02 |
| T-EXP-04 | U | `terminated_at_depth`：在第 5 幕被 `resolution` 终止的世界层 fact 在剧本中带 5；模组中无此字段且 fact 仍在 | AC-EXP-02, D-005 |
| T-EXP-05 | C/G | 全部 golden 文档与示例世界文件通过 `exchange-1.1.schema.json`；故意破坏一个字段 → 校验失败 | AC-EXP-03 |
| T-EXP-06 | I | 渲染 Markdown / HTML 后提取全部锚点 → 每个 id 在库中存在；每个正文块至少一个锚点 | AC-EXP-03, V-4b |
| T-EXP-07 | G | Markdown 模组：boxed 为引用块、GM notes 在 `<details>`；`gm_notes=false` 时无 GM 内容 | AC-EXP-04 |
| T-EXP-08 | G | Markdown 剧本：场次页头、`*旁白*`、`**张三**：「…」`、`〔…〕`、`> ▸` 作者备注 | AC-EXP-04 |
| T-EXP-09 | G | HTML 含 `@page`、`.gm-notes`、每幕 `break-before: page`；`data-*-id` 锚点 | AC-EXP-04 |
| T-EXP-10 | I | `prose_polish=false` 用"调用即失败"网关替身完成 json/markdown/html 导出；`snapshot.llm_calls == 0` | AC-EXP-05, INV-9 |
| T-EXP-11 | I | `prose_polish=true`：网关替身只收到 `purpose=render_prose`；`provenance_note` 标注；账本按 `job_id` 有记录；锚点不一致的块保留原文 | AC-EXP-05 |
| T-EXP-12 | S | 可读层产物过禁用词表（技术词部分）零命中 | INV-8 |
| T-EXP-13 | I | pdf 在缺 weasyprint 时 `failed(E_EXPORT_FAILED)` 且 message 含建议；有依赖时产出 `application/pdf` | §6 |
| T-EXP-14 | I | `RenderExport` 中途杀进程 → 重启后 `failed(E_INTERRUPTED)`；`document.json` 仍在、可预览 | §6 |
| T-EXP-15 | U | `cn_ordinal`：1→第一幕、10→第十幕、12→第十二幕、21→第二十一幕 | §4.8 |
| T-EXP-16 | G（P2）| Foundry zip：`module.json` 通过清单字段校验；JournalEntry GM 页 ownership 仅 GM；Actor 无数值字段 | AC-EXP-06 |
| T-EXP-17 | I | 预览：未渲染过的 job 首次 `preview` 生成并缓存；第二次不重算（文件 mtime 不变）| §5.3 |
| T-EXP-18 | U | 空世界 / 空分支 / 有草稿分支 三种边界输出合法文档 | §6 |
| T-EXP-19 | G | 同一世界 `include_media=none` 与 `all` 两次导出：内容层（entities / facts / acts 去掉素材引用字段）逐字节一致；`all` 的 `assets[]` 每条 `provenance` 与库中一致 | V-4c, AC-EXP-07 |
| T-EXP-20 | I | `bundle`：zip 内 `assets/` 文件数 = 去重后 blob 数；每个文件 sha256 = 文件名；`foundry` 缺省不含 `generated` 素材，`include_media=all` 时含且 `description` 带标注 | AC-EXP-07 |

**Golden 规范化**：测试用固定 `Clock`；产物中的 id 按首次出现顺序映射为 `<prefix>_0001…`；`generator.version` 替换为 `test`。示例世界（`fireside-samples`）+ 离线 `test` 模型跑出的固定剧本是全部 golden 的唯一来源，随 M4 建立，之后任何模板改动都必须显式更新 golden 并在 PR 中说明。

## 本地作品与清理的当前实现

`PublicationService` 在本包保存独立 `Work / WorkVersion`，通过 server 的本地组合适配器取用。剧本只快照截至指定定稿幕的历史，模组只保存世界初始资料；完整交换文档、素材 bundle 与固定公开 Markdown 写入 `publications/<version_id>/`。版本编号递增，同内容重复保存被拒绝；撤回只阻止新取用。源资料与导出作业不作为版本外键。完整 REST/DTO 与权限见[作品契约](../30-contracts/05-publications.md)。

`DELETE /exports/{id}` 是作者操作：排队/生成中的作业返回 `E_EXPORT_ACTIVE`，其它状态删除索引并在事务提交后清除该作业的产物目录；不会清除作品目录。本地回归验证源缺失、素材固定、公开阅读裁剪、独立取用、撤回、导出删除与无模型调用。真实文本长程质量与音频人工听感另行验收；OpenRouter 图片/语音链路已有实测记录。Foundry 集成和客户端不在本轮范围。

PDF 环境按 [WeasyPrint 官方安装说明](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html) 提供 Pango。macOS 已有 Homebrew 的原生库时，可使用 `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` 指定实际库目录；字体须能由 Pango 找到。该设置只解决已安装库的发现，不代替原生依赖安装。
