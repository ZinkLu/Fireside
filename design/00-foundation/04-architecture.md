# 04 · 总体架构

## 1. 形态

**一台机器上的一个后端进程 + 一个浏览器页面。**

```mermaid
flowchart TB
  subgraph 浏览器
    SPA[Web 应用 SPA<br/>作者工作台 / 剧场]
  end
  subgraph 本机进程 fireside serve
    API[HTTP API + WebSocket<br/>fireside-server]
    APP[应用服务层<br/>各领域包的 application 模块]
    TASK[后台任务执行器<br/>推演运行 / 导入 / 渲染]
    DOM[领域包<br/>world · timeline · channel · memory · rehearsal · curation · insight · export · import · media · adjudication · access]
    GW[模型网关 fireside-llm<br/>路由 · 账本 · 重试 · 受限输出]
    MG[生成媒体网关 fireside-mediagen<br/>图像 / 音频 · 路由 · 同一账本]
    ST[(SQLite + FTS5 + 向量<br/>fireside-store)]
    FS[(本机文件<br/>配置 · 密钥 · 导出产物 · 示例 · 素材 blobs)]
  end
  subgraph 外部
    P1[Anthropic / OpenAI]
    P2[本地模型<br/>Ollama · LM Studio · vLLM]
    P3[图像 / 音频提供方<br/>OpenAI Images · Stability · Replicate · ElevenLabs]
    P4[本地生成<br/>ComfyUI]
  end
  SPA -- REST / WebSocket --> API
  API --> APP
  APP --> DOM
  APP --> TASK
  TASK --> DOM
  DOM -. 端口 .-> ST
  DOM -. 端口 .-> GW
  DOM -. 端口 .-> MG
  DOM -. BlobStore 端口 .-> FS
  GW --> P1 & P2
  MG --> P3 & P4
  API --> FS
```

- 没有消息队列、没有第二个进程、没有外部数据库：后台任务是同进程的 asyncio 任务；run / advance / import / export / generation 各自保存资源状态，通用 TaskRunner 句柄仍在内存。重启后按资源恢复规则处理，`running` run 标记为 `failed` 并回滚（幂等）。
- 发行脚本已把 SPA 构建嵌入 `fireside-server` wheel；独立安装后的 `fireside serve --open`、静态资源和子路由刷新已通过本地 smoke。开发仍可使用 Vite 与后端双进程，或通过 `server.static_dir` / `FIRESIDE_SERVER__STATIC_DIR` 指向 `frontend/packages/web/dist`。
- 桌面壳（P2）只是把这两者装进 Tauri 窗口，不改架构。

## 2. 分层（每个领域包内部）

```
fireside_<ctx>/
├── domain/        实体、值对象、领域服务、领域事件、端口（Protocol）—— 纯 Python，无 IO
├── application/   用例（命令 / 查询处理器），编排领域对象与端口；Service 不开启事务，事务在 server / CLI 组合层
└── (无 adapters)  持久化与文件适配器在 fireside-store，模型适配器在 fireside-llm / fireside-mediagen，HTTP 在 fireside-server
```

| 层 | 允许 import | 禁止 |
|---|---|---|
| `domain` | 标准库、`fireside_kernel`、本包 domain | 任何其他领域包的实体类；任何 IO 库 |
| `application` | 本包 domain、`fireside_kernel`、**被允许依赖的领域包的 application 与 domain 端口** | IO 库；`fireside_store` / `fireside_server` |
| `store` | 所有领域包的 domain（实现其仓储端口） | `server` |
| `server` / `cli` | 一切 | — |

> 领域包之间的依赖走 **application 服务或 domain 端口**（例如 `memory` 调 `channel.application.VisibleEventsQuery`），不直接读对方的仓储。

## 3. 后端包依赖图

```mermaid
flowchart BT
  K[kernel]
  IOC[ioc 依赖装配机制]
  TH[theme] --> K
  AG[agents] --> K & L
  AU[authoring] --> K & W & L & AG
  L[llm] --> K
  MG[mediagen] --> K & L
  W[world] --> K
  T[timeline] --> K
  C[channel] --> K
  A[access] --> C
  J[adjudication] --> W & C
  M[memory] --> W & C & T & L
  CU[curation] --> W & C & T & L
  I[insight] --> W & C & T & L
  R[rehearsal] --> W & M & CU & I & J & L & AG
  E[export] --> W & C & T
  IM[import] --> W & C & T & L
  MD[media] --> W & L & MG
  S[store] --> W & T & C & M & R & CU & I & E & IM & MD & J & A & L
  SV[server] --> S & R & I & E & IM & MD & A & L & MG & AG & AU & TH & IOC
  CLI[cli] --> SV
  SM[samples] --> K
  SV --> SM
```

说明：
- 当前共 23 个 workspace 包，位置为 `backend/libs`。`ioc` 是横切装配机制，不是领域上下文；容器、字段注入、异步 ORM 与事务约定见 `backend/CONVENTIONS.md`。`agents` 管档案 / 模板与一次性运行时，`authoring` 管创作提案，`theme` 管主题配置。
- `rehearsal → curation`：总结产出候选后立即做冲突检测并挂到候选上；`rehearsal → adjudication`：TRPG 回合中的 `check_request`。
- `rehearsal → insight`：开幕时取事前提醒；总结后取事后提醒。`rehearsal → world`：总结与报价需要生效设定。
- `curation → llm` / `insight → llm`：仅用于可选能力（语义冲突判定、桌外分类、折叠改写）；两包内提供 Null 实现，关闭时 0 次调用。
- `channel` 计算主公屏受众需要"本幕在场席位"，而它属于 `rehearsal.ActRecord`：用 **`ActCastProvider` 端口做依赖倒置**（`channel` 声明，`rehearsal` 实现，`store` 组装），`channel` 不 import `rehearsal`。
- `export` 落产物文件经 `ArtifactStore` 端口（`store` 实现），领域包仍不做 IO（A3）。
- `export` **不** import `rehearsal`：剧本导出需要的方向与总结（作者备注层）通过 `ActRecordQuery` 端口读取，由 `store` 实现（跨上下文用 id 与表，不 import 对方）。
- `insight` 不依赖 `rehearsal`：`facts_invoked` 由 rehearsal 在总结时写入 `store` 的 `fact_references` 表，insight 通过自己的只读端口查它（跨上下文用 id 与表，不 import 对方）。
- `mediagen → llm`：生成媒体网关复用 `llm` 的账本（`UsageRepository`，同一张 `llm_usage` 表）、密钥存储、重试与限流原语、`llm_call_count` 计数器；两者是仅有的两条通往提供方的路（V-9a）。
- `media → world`：组装描述要读实体档案与公共知识 fact（`EntityQuery` / `FactsKnownQuery`）；`media → mediagen` 生成；`media → llm` 仅用于可选的描述润色（`purpose=media_prompt`，缺省关，0 次调用）。素材**不进** `memory.hydrate()` 的输入集合。
- `media` 与 `export` / `import` 同层不互 import：导出取素材清单走 `AssetQuery` 端口（`store` 实现），导入还原素材走 `AssetRestorer` 端口（`store` 实现，写 `media_assets` 表与 `BlobStore`）。
- 二进制内容走 `kernel.BlobStore` 端口（内容寻址），`store` 提供本地文件实现；`export` 的 `ArtifactStore` 由同一模块实现。领域包仍不做文件 IO（A3）。
- 主要分层由 `backend/tests/test_architecture.py` 的 AST 检查守护，具体层级及检查范围见 `10-backend/00-monorepo.md`；图表达设计允许的依赖，不代表每条语义约束都已有机械检查。

## 4. 前端包依赖图

下图保留完整目标层次；当前 workspace 为 api-client / domain / ui / web / theme 五包。OpenAPI 类型生成与类型化客户端已接入，Playwright 位于 `frontend/e2e/`（不是独立 workspace 包）；config 与 desktop 仍是目标层次。

```mermaid
flowchart BT
  CFG[config]
  API[api-client<br/>OpenAPI 生成] --> CFG
  DOM[domain<br/>视图类型 · 术语 · 纯函数] --> API
  UI[ui<br/>设计系统] --> CFG
  TH[theme<br/>主题] --> API
  WEB[web<br/>应用] --> DOM & UI & API & TH
  E2E[e2e] --> WEB
  DESK[desktop P2] --> WEB
```

`web` 内部按 FSD 分层：`app → pages → widgets → features → entities → shared`，单向；见 `20-frontend/01-architecture.md`。

## 5. 运行时视图

### 5.1 请求与任务

| 类型 | 例 | 处理 |
|---|---|---|
| 短请求 | 查看幕、开分支、采纳候选、定稿 | 同步，一事务 |
| 长任务 | 推演运行、总结生成、规则书导入、PDF 渲染、素材生成 | `POST` 返回任务 id（202），进度经实时连接推送，可 `cancel` |
| 订阅 | `/api/v1/ws`（WebSocket） | 一个标签页一条实时连接，多路复用剧本、世界与创作助手话题；订阅携带 `as_seat` 时事件按受众过滤后再推送 |

### 5.2 并发规则

- **每个分支同时至多一个活动 run**（`running | awaiting_human`）；同一 channel 内不同分支的 run 可以并发（决策 D-009），这就是"并行推进两条线"的实现方式。事件 `seq` 按幕分配，不同分支的草稿幕互不相干，无冲突。
- 定稿、开分支、cherry-pick 等写操作对同一 channel 加行级互斥（SQLite `BEGIN IMMEDIATE`）。
- 模型调用并发度由网关按提供方限流（缺省 4）。

### 5.3 进程重启

启动时：`running / awaiting_human` 的 run → 回滚其事件区间 → `failed(E_INTERRUPTED)`；`rendering` 的导出 → `failed`；`parsing` 的导入 → 可续跑或标记失败（幂等分块）；`queued / running` 的素材生成作业 → `failed(E_INTERRUPTED)`（已落盘的 blob 由 `gc` 回收）。

## 6. 关键流程

### 6.1 一幕：开幕 → 推演 → 总结 → 定稿

```mermaid
sequenceDiagram
  autonumber
  participant UI as 舞台
  participant API as server
  participant RH as rehearsal
  participant IN as insight
  participant CH as channel
  participant ME as memory
  participant LLM as llm
  participant CU as curation
  participant TL as timeline
  UI->>API: POST /branches/{b}/acts {direction, present_seat_ids}
  API->>TL: open_draft(b)
  API->>RH: create ActRecord
  API->>IN: pre_act_reminders(act)
  API-->>UI: 201 act + reminders
  UI->>API: POST /acts/{a}/quote
  API->>RH: quote(plan) → llm.estimate
  API-->>UI: Quote
  UI->>API: POST /acts/{a}/runs {plan}
  API-->>UI: 202 run(queued)
  loop 每回合
    RH->>ME: hydrate(seat, act, upto_seq)
    ME->>CH: visible_events(seat, lineage)
    ME->>LLM: distill / monologue（缓存优先）
    RH->>LLM: actor.take_turn(context, instruction)
    RH->>CH: append_event(...) → audience 快照, seq
    CH-->>UI: 推送 event.appended（按订阅者 as_seat 过滤）
  end
  RH->>LLM: summary.summarize(direction, events, effective_facts)
  RH->>CU: detect_conflicts(candidates)
  RH-->>UI: 推送 summary.ready
  UI->>API: POST /candidates/{c}/adopt · POST /conflicts/{x}/resolve
  UI->>API: POST /acts/{a}/commit
  API->>TL: commit(act) [前置校验]
  TL->>CH: close open sub-channels（降级摘要）
  TL->>CU: materialize adopted → facts / terminations
  API-->>UI: 200 act(committed) · 推送 act.committed
```

失败路径：任一模型调用在重试后仍失败 → `RH` 删除 `[first_seq, last_seq]` 内本 run 的事件 → run `failed` → 推送 `run.failed`；方向与草稿保留。

### 6.2 开平行线并对照

```
UI: 平行线页 · 第八幕节点 · "从这里分一条平行线"
  → POST /channels/{c}/branches {from_act_id: act8, name}
  → POST /branches/{new}/acts {direction: 隐忍…}  → 推演…定稿 ×N
UI: "对照两条线"
  → GET /channels/{c}/compare?a=brnA&b=brnB
  → insight.compare: fork_point → 逐深度 state() 集合差 → 终态 / 独占事件 / 命运
  → 纯查询，0 次模型调用（响应头 X-LLM-Calls: 0，测试断言）
UI: "把三号仓由周衡的人看守 捡回正传"
  → POST /facts/{f}/pick {target_branch_id: canon}
UI: "以隐忍为正传"
  → PUT /channels/{c}/canon {branch_id}
```

### 6.3 导出模组并重新开桌

```
POST /exports {kind: module, world_id, format: json}
  → export.module_facts(W)（出生值） → ExchangeDocument → 文件
POST /imports/module (上传 JSON)
  → import.load_module → 新 World(origin = imported) + entities + facts(provenance = import)
  → 旧演出的 event、channel 层 fact、终止记录都不在模组里 ⇒ 守卫回到门口
POST /channels {world_id: 新世界, preset: trpg | screenwriter}  → 摆席位 → 开幕
```

### 6.4 角色视图

```
UI 切换到 "以张三的身份"：
  全局状态 viewMode = {kind: seat, seatId}
  所有舞台数据请求追加 as_seat=seatId：
    GET /channels/{c}/screen?branch=&as_seat=seat_zhang   → 服务端 visible_events()
    WS subscribe {channel c, as_seat: seat_zhang}          → 推送过滤
  前端按能力表隐藏：方向、总结、平行线、对照、世界秘密、批注
  客人（P2）的 session 绑定 seat → 服务端忽略请求中的 as_seat 而强制用绑定席位
```

## 7. 扩展点（有意留出的变化点）

| 变化点 | 机制 | 实施位置 |
|---|---|---|
| 新模型提供方 | entry point `fireside.providers` 自动发现 `ProviderPlugin`；保留内建注册表与 OpenAI-compatible 配置，加载/名称冲突隔离，网关统一计量 | `llm` |
| 新图像 / 音频生成提供方 | entry point `fireside.media_providers` 自动发现 `MediaProviderPlugin`；保留内建提供方与 ComfyUI 工作流模板，加载/名称冲突隔离，网关统一计量 | `mediagen` |
| 二进制存储后端（S3 / WebDAV 等） | 实现 `kernel.BlobStore`（内容寻址：put / open / stat / iter_refs / derived）| `store` |
| 新导出格式（Foundry、EPUB…） | 实现 `Renderer(ExchangeDocument) → Artifact`（entry point `fireside.renderers`） | `export` |
| 新导入源 | 实现步进式 `Importer.start(source) → job` / `Importer.step(job) → ImportItem[]`（分块幂等、可续跑；entry point `fireside.importers`） | `import` |
| 规则系统 | 实现 `RulesEngine`（缺省系统中立 d20） | `adjudication` |
| 蒸馏 / 独白策略 | `Distiller` / `Monologuer` 端口 | `memory` |
| 回合调度策略 | `TurnPolicy` 端口（round_robin / director_picks） | `rehearsal` |
| 界面视觉方向 | 设计令牌主题 | `ui` |
| 持久化引擎 | 仓储端口的另一实现（Postgres 等，非目标但不堵死） | `store` |

## 8. 明确不做的架构

- 不做微服务、不做多进程 worker、不做外部队列——单机产品，复杂度不值。
- 不做前端本地"影子数据库"或离线优先同步——数据本来就在本机进程里。
- 不让 Agent 实例成为长驻对象（INV-2）。
- 不在前端做可见性过滤（原则 A9）。
