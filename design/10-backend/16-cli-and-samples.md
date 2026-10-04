# 16 · fireside-cli 与 fireside-samples（命令行、首次运行、示例世界、地基验证台）

## 1. 职责与边界

两个包共同负责 PRD §13.2 升为 P0 的两件事：**首次运行体验**与**自带示例世界**；同时承载 §13.1 的地基验证台（`bench`）。

| 包 | 做 | 不做 |
|---|---|---|
| `fireside-cli` | 命令树；在**同一进程内**复用 `fireside_server.Container`（不经 HTTP）执行导出 / 导入 / 迁移 / 验证台；`serve` 启动 uvicorn；`doctor` 汇总检查；`demo` = 安装示例 + 启动 + 打开浏览器 | 任何领域逻辑；任何第二套用例实现（CLI 子命令 = 用例的另一个入口，AC-CLI-04） |
| `fireside-samples` | 以交换文档形式分发示例世界（D-031）、首幕脚本、可选离线回放脚本；`list_samples()` / `load(name)`；数据文件的 schema 与引用校验 | 硬编码种子代码；剧情文本以外的任何逻辑 |

依赖：`cli → server`（进而全部）；`samples → kernel`（数据包，`04-architecture.md §3`）。守护：INV-8（bench 报告只给观测值）、INV-9（bench 先报价、有预算上限）。

## 2. 领域 / 资源模型

### 2.1 cli

| 对象 | 说明 |
|---|---|
| `CliContext` | `home: Path`、`config: Config`、`container: Container`（惰性构造）、`json_output: bool`、`quiet: bool` |
| `DoctorCheck` | `{name, ok: bool, detail: str, fix_hint: str?}`；与 `GET /doctor` 的 `checks[]` 同形状（同一个 `Doctor` 服务，见 §3） |
| `ExitCode` | `0 OK` `1 FAILURE` `2 USAGE` `3 DOCTOR_FAILED` `4 PROVIDER_UNAVAILABLE` `5 MIGRATION` `6 BUDGET_EXCEEDED` `130 INTERRUPTED` |
| `BenchSpec` | `subcommand` `sample` `acts` `branches` `fork_at` `model: str?`（`provider:model`，缺省走路由）`budget_usd_micros` `out_dir` `yes: bool` |
| `BenchReport` | `{meta: {spec, started_at, ended_at, versions, models_used}, metrics: {...}, artifacts: {channel_id, branch_ids}, usage: UsageAggregate}` → `report.json` + `report.md` |

### 2.2 samples

| 对象 | 说明 |
|---|---|
| `SampleManifest` | `manifest.json`：`{name, title, description, version, exchange_file, first_act_file, prerecorded_run_file?, min_app_version}` |
| `SampleBundle` | `manifest` + 解析后的 `exchange: ExchangeDocument(kind=module)` + `first_act: FirstAct` + `prerecorded_run: PrerecordedRun?` |
| `FirstAct` | `{channel: {title, preset, seats: [{entity_ref, occupant: "agent"}], settings?}, act: {title, scene, direction: {text, granularity, placeholders?, axis?}, present: [entity_ref], is_key_act: false}}`；`entity_ref` = 交换文档内实体的 `id`（装载时经 id 重映射解析） |
| `PrerecordedRun` | `{version, turns: [{round, entity_ref, output: TurnOutput}], director_instructions: [{entity_ref, text}], narration?: str, summary: Summary}`；供离线回放（§4.5） |
| 安装记录 | `store` 表 `sample_installs {name, version, world_id, channel_id, branch_id, act_id, installed_at}`；`GET /samples` 的 `installed` 由它派生 |

## 3. 端口

### 3.1 依赖

| 来源 | 使用 |
|---|---|
| `fireside_server` | `Container`、`create_app`、`composition.InstallSample`、`TaskRunner`、`openapi_document` |
| `fireside_store` | `migrate()`、`pending_migrations()`、`backup(path)`、`restore(path)`、`Database.writable()` |
| `fireside_llm` | `ModelCatalog.list()` / `refresh_availability()`、`ProviderSettingsService.get_masked()`、`Gateway.embed`（bench 人格距离）、`UsageLedger.aggregate`、`QuoteEstimator`、`TestProviderControl`（回放） |
| `fireside_export` / `fireside_import` | `CreateExport`、`LoadModule`、`ImportRulebook`（CLI 直接调用用例） |
| `fireside_rehearsal` / `fireside_insight` / `fireside_timeline` | bench：`Advance`（Agent 驱动席）、`TimelineService.branch_from`、`Compare`、`Diagnostics`、`ActDetailQuery` |
| `fireside_samples` | `list_samples()`、`load(name)` |

### 3.2 提供

- 控制台入口 `fireside`（`[project.scripts]`）。
- `Doctor` 服务：`run_checks(container) -> list[DoctorCheck]`，被 CLI 与 `GET /doctor` 共用（放在 cli 包，server 通过可选依赖调用；若担心 `server → cli` 反向依赖，则放到 `server`，cli 只调用——**本设计取后者**：`fireside_server.doctor.run_checks`，cli 复用）。
- `samples`：`list_samples() -> list[SampleManifest]`、`load(name) -> SampleBundle`、`validate(bundle, schema) -> list[str]`。

## 4. 内部结构与算法

### 4.1 当前命令树（Typer）

```text
fireside [--home DIR] [-c PATH] [--json]
├── serve      [--host HOST] [--port PORT] [--open] [--open-url PATH] [--dev] [--no-migrate]
├── doctor
├── demo       [--name gray-harbor] [--no-open] [--fresh]
├── config     show | init
├── export     module <world_id> | script <branch_id> [--format FORMAT] [--out PATH]
├── import     module <file> [--into WORLD] | rulebook <file> --world WORLD [--accept-all] [--allow-pdf]
├── db         migrate | backup [--out PATH] | restore <file> [--yes]
├── media      gc [--dry-run/--no-dry-run] | check
├── agents     list <channel_id> | invoke <channel_id> --seat SEAT | traces <channel_id> | prune [--days N]
├── openapi    export [--out openapi.json]
└── bench      foundation [--sample NAME] [--acts 4] [--fork-at 2]
               [--budget-usd 5] [--out bench-reports] [--allow-test] [--yes]
```

全局选项须放在子命令前，例如 `fireside --json doctor`；`-c` / `--config` 可重复。当前没有 `-q`、`db backup --with-blobs`、`bench --model/--branches` 或其他 bench 子命令。备份素材需另复制 `blobs/`。

以下行为表含交付目标，具体差异在相应条目和 §4.4 标明；不会因命令存在而视为全部验收已完成。

| 命令 | 行为 |
|---|---|
| `serve` | `load_settings(home=..., paths=...)` → 首次运行写出 `config.yaml` 模板 → 除 `--no-migrate` 外自动 `migrate()`（升级前备份，AC-STO-01）→ `create_app` → uvicorn；`--open` 打开 `http://host:port/`，`--open-url` 打开指定路径；`--dev` 不托管静态资源，开发前端另起 `pnpm dev` 代理；非回环 host 且无 `FIRESIDE_SERVER__TOKEN` → 退出码 1（AC-ACC-01） |
| `doctor` | 检查项：`db_writable`（能 `BEGIN IMMEDIATE`）、`migrations`（无待执行）、`secrets_file`（存在且 0600；过宽则报 + 提示自动收紧）、`provider:<name>`（有 key → ping；无 key → `ok=false, detail="no key"`；文本与媒体提供方各一行，`kinds` 标注）、`local_endpoint:<name>`（在线与模型列表）、`comfyui:<name>`（在线与工作流模板列表）、`disk_free`（≥ 500 MB）、`blobs_dir` / `blobs_missing` / `blobs_orphans` / `blobs_integrity`（`14-store.md §4.13`）、`static_assets`（存在）、`config_valid`（`E_VALIDATION` 定位到键）。任一 `ok=false` → 退出码 3；全局 `--json` 输出与 `GET /doctor` 相同 |
| `demo` | `InstallSample(name, fresh)`（幂等）→ `serve --open-url /channels/<channel_id>`；无任何可用提供方时自动 `FIRESIDE_MODEL=test` 并在终端与界面横幅说明"离线模型：占位演出，加一把钥匙或接本地模型即可真演"（AC-CLI-03） |
| `export` | 直接调用 `CreateExport` 用例（同步格式），产物写 `--out` 或 stdout（json）；与 API 同产物（AC-CLI-04） |
| `import` | `module` → `LoadModule`（stdout 打印新 `world_id`）；`rulebook` → `ImportRulebook` 后阻塞等待任务完成并打印进度；`--accept-all` 等价 `POST /imports/{id}/accept {all:true}`；`.pdf` 且策略关闭 → `E_IMPORT_POLICY`，`--allow-pdf` 仅在本次进程内覆盖策略并打印 PRD §12.4 的提示 |
| `db` | `migrate` 幂等；`backup` 用 SQLite 在线 `VACUUM INTO` 备份 `fireside.db`（不含 blobs）到 `--out` 或 `home/backups/fireside-<ts>.db`；`restore` 需 `--yes`，先备份当前库 |
| `openapi export` | `create_app(settings)` 不启动服务，`openapi_document(app)` 写文件；可用于契约核对；前端自动生成命令 / diff 门禁尚未接入 |
| `bench` | §4.4 |

`serve` 的进程约束（D-001）：uvicorn `workers=1`（多 worker 会让 `TaskRunner` 注册表与分支锁失效，CLI 拒绝 `--workers`）；当前 `--dev` 仅关闭静态托管，不启用 `reload`；`SIGTERM / SIGINT` → `TaskRunner.shutdown(grace)` → uvicorn 退出。

首次运行写出的 `config.yaml` 来自 `fireside_server.config.TEMPLATE_YAML`。以下是可用配置片段（不是完整模板）：

```yaml
server:
  bind: 127.0.0.1
  port: 8000
policy:
  import_allow_pdf: false
  parallel_limit: 2
  quote_before_run: true
  trpg_enabled: true
  media_generation_enabled: true
preferences:
  theme: system
  currency: CNY
  fx_rate: 7.2
  language: zh-CN
agents:
  keep_messages: true
  trace_retention_days: 30
debug:
  keep_prompts: false
```

llm YAML 配提供方、目录覆盖、限流与重试；模型选择用设置页的缺省模型和 Agent 角色模板。密钥存 `secrets.yaml` 或提供方环境变量。`FIRESIDE_MODEL=test` 强制离线；服务令牌是 `FIRESIDE_SERVER__TOKEN`。

当前 checkout 没有包内前端构建；`serve --open` 单命令 UI 仍待发布链完成。开发采用 Vite + 后端双进程，或先构建前端，再将 `server.static_dir` / `FIRESIDE_SERVER__STATIC_DIR` 指向 `frontend/packages/web/dist`（具体命令见 `backend/README.md`）。

`doctor` 的修复提示（`fix_hint`）固定文案，例如 `provider:anthropic` 无 key → "在 设置·花费与模型 里放一把钥匙，或 export ANTHROPIC_API_KEY"；`local_endpoint` 离线 → "启动 Ollama / LM Studio 后重试，或在设置里改端点"。

### 4.2 退出码与错误输出

- `DomainError` → stderr 一行 `code: message`（脱敏后），退出码按表：`E_PROVIDER_*` → 4，迁移类 → 5，`E_BUDGET_EXCEEDED` → 6，其余 1；`--json` 时 stderr 输出 problem 形状。
- `Ctrl-C`：`serve` 触发 `TaskRunner.shutdown(grace)`（活动 run → `failed(E_INTERRUPTED)` 并回滚）；退出码 130。

### 4.3 `FIRESIDE_MODEL=test` 的作用范围

- 同时切换 `fireside_llm` 与 `fireside_mediagen` 的离线提供方；文本调用走 `test:default`（`02-llm.md §4.3 / §4.8`）；数据库、任务、SSE、导出全部真实。
- 文本基础输出来自 `fireside_llm/_providers/test_scripts.json` 与测试适配器的确定性生成逻辑（同输入同输出）；**demo 的可读性**靠 §4.5 的回放脚本，非必需。
- `bench` 拒绝 `test` 模型（观测无意义），除 `--allow-test` 用于流水线自检。

### 4.4 `bench`（PRD §13.1；指标定义 = `03-verification-matrix.md §6`，只给观测值）

**当前状态**：只有 `bench foundation`，指标为 `decay_series`、`fork_act_id`、`terminal_diff_entities`。下表其余子命令、早期设定回忆、人格距离、连续上下文对照等仍是验收目标；未加 `--yes` 当前报提示后退出，不做交互确认。预算还受 `07-rehearsal.md §4.10` 所述漏计影响，不能宣称严格硬上限。

目标通用流程：安装示例（`fresh=true` 的隔离副本）→ 把驱动席换成 `AgentOccupant` → 报价（`QuoteEstimator`，按 `acts × 每幕典型调用`）→ 未 `--yes` 则交互确认 → 执行 → 每幕检查账本累计 ≤ `budget` 否则 `E_BUDGET_EXCEEDED`（已完成的幕保留，报告标注 `truncated: true`）→ 写报告。

| 子命令 | 步骤 | 指标（键名即 `metrics` 字段） |
|---|---|---|
| `foundation` | 正传 `Advance(acts=fork_at)` → `branch_from(tip)` 得 `branches` 条 → 每条 `Advance(acts − fork_at)`，每条首幕用 `SuggestDirections(axis)` 取不同轴值 → `Compare` 两两 | `decay_series[{depth, count}]`（每对分支）；`early_fact_recall`：第 `acts` 幕 `Summary.facts_invoked` 中出生于第 1–3 幕的 fact 数 / 第 1–3 幕出生 fact 总数（两个计数分别给出，不给比值判定）；`terminal_state_sizes` |
| `persona-drift` | 单线推 `acts` 幕；收集每席位全部 `speech` 事件；`Gateway.embed` | `intra_over_inter`：各角色发言嵌入的类内平均距离 / 类间平均距离（每幕一个点，形成曲线）；`speech_counts` |
| `context-growth` | 单线推 `acts` 幕 | `hydration_tokens[{depth, seat, tokens_in}]`（账本 `purpose=actor_turn` 的 `tokens_in`）；`context_window`（所用模型）；`budget_hits`（memory 触发截断的幕数，来自日志字段） |
| `hydration-fidelity` | 同一示例、同一方向序列跑两遍：A = 正常（每回合 `hydrate`）；B = **bench 专用** `ContinuousActorHarness`（每席位维持一条跨幕连续对话，故意违反 INV-2，只存在于 `fireside_cli.bench`，架构测试白名单）；比较两遍每幕总结的结构化状态集合 | `state_diff_per_depth[{depth, count}]`、`fact_candidates_a/b`（计数）、`usage_a/b` |

报告：`<out>/<YYYYMMDD-HHMM>-<subcommand>-<model>.json` + 同名 `.md`（表格 + 曲线的文本化）。**措辞约束**：Markdown 只出现"第 12 幕差异 0 条"这类观测句，模板不含"好 / 差 / 通过 / 失败"（INV-8 延伸；T-CLI-07 扫描）。归档目录 `design/40-delivery/bench-reports/` 为约定，实施时创建。

bench 的可重复性约束：
- 方向序列来自 `data/<sample>/bench_directions.json`（每幕一条，含轴值），而不是每次让 `DirectionAssistant` 现场生成；`hydration-fidelity` 的 A / B 两遍必须使用同一序列，否则差异不可归因。
- 随机性只来自模型；`persona-drift` 的嵌入模型固定为路由表 `embed` 对应模型并写入 `meta.models_used`。
- 同一 `BenchSpec` 重跑生成新报告文件，不覆盖；报告文件名含时间戳与模型名，便于跨版本对照。

`report.md` 固定结构：`## 规格`（spec 表）→ `## 观测`（每个指标一张表，曲线用逐幕行）→ `## 用量`（tokens / cost）→ `## 产物`（channel / branch id，便于回到界面对照）。没有"结论"节——判读交给读者（PRD §13.1 的两问由人回答）。

### 4.5 首次运行路径（Q-006 缺省：`uvx`）

```
1. uvx fireside serve --open          # 装包、建 ~/.fireside、迁移、起服务、开浏览器 → 书房
2. 书房 · 自带示例「开局」            # POST /samples/<name>/install → 舞台，首幕方向与席位已备好
3. 舞台 · 「继续推演」                # 有 key：真演；无 key：横幅提示，离线模型走通流程
```

三步以内看见第一幕推演出来（AC-CLI-01/03）。`fireside demo` 把 1–2 合并为一步。

离线回放（可选，让第 3 步在无 key 时也像一幕戏）：`demo` 检测到无可用提供方 → 设置 `llm.test.replay_path = <sample>/prerecorded_run.json` → `TestProviderControl.load_replay(path)`；回放按 `(purpose, ctx.seat_id, 该 run 内序号)` 取 `PrerecordedRun.turns / director_instructions / summary`，找不到键时回退到 `scripts/<purpose>.json`。**回放模式只在 demo 进程启用**，INV-2 属性测试不使用它（`02-llm.md §4.8`）。

### 4.6 samples 数据包

```
fireside_samples/
├── __init__.py          list_samples() · load(name) · validate(bundle, schema_path)
└── data/<name>/
    ├── manifest.json
    ├── world.exchange.json      fireside_exchange 1.1, kind=module（03-exchange-schema.md）
    ├── first_act.json           FirstAct
    └── prerecorded_run.json     PrerecordedRun（可选）
```

`manifest.json` 示例：

```json
{ "name": "gray-harbor", "title": "灰港", "description": "一个能直接开局的小世界",
  "version": "1.0.0", "min_app_version": "0.1.0",
  "exchange_file": "world.exchange.json", "first_act_file": "first_act.json",
  "prerecorded_run_file": "prerecorded_run.json", "bench_directions_file": "bench_directions.json" }
```

发现机制：`list_samples()` 合并两处来源——包内 `data/*/manifest.json` 与 entry point 组 `fireside.samples`（第三方示例包只需声明入口并携带同样的文件布局；这是 `04-architecture.md §7` 之外的一个小扩展点，不涉及代码插件，只有数据）。同名冲突以包内为准并记警告。

示例内容的**结构要求**（不规定具体文本；原型中的名字仅供参考）：

| 要求 | 目的 |
|---|---|
| 3–4 个 `character` 实体，各有 `profile.persona / voice / motivation`，其中 ≥ 1 个 `initial_beliefs` 与某条世界 fact 相悖 | 人格区分（bench persona-drift）；错误信念演示（PRD §7.3） |
| ≥ 4 条世界层 fact，含结构化三元组；≥ 1 条 `knowledge.scope=secret`（`known_by` 恰一人，`presentation=gm_notes`） | 模组导出的 boxed / GM notes 分层可见；角色视图知晓过滤可验 |
| 一对首幕在场角色之间的 `hostile_to`（或 `owes`） | 首幕即触发 `co_presence_relation` 事前提醒（AC-INS-01） |
| 一件 `item` 实体，被某在场角色 `owns`，首幕方向不提它 | 数幕后成为悬置观测对象（AC-INS-05 / 06） |
| 1 个 `place` 实体作为首幕 `scene.place` | 降级摘要的"在哪"（`place_hint`）有来源 |
| `first_act.direction.granularity=intent`，含一个 `placeholders[]`，`is_key_act=false` | 演示"给意图不给台词"与占位；命门留给用户 |
| `channel.preset=screenwriter`，全部席位 `occupant=agent` | 与 M1 范围一致 |

样例验收目标（当前测试在 `backend/libs/fireside-samples/tests/test_samples.py`，尚无 CI 流水线）：(a) `world.exchange.json` 通过 `exchange-1.1.schema.json`；(b) `first_act` / `prerecorded_run` 的 `entity_ref` 全部可在交换文档中解析；(c) `prerecorded_run.turns[].output` 符合 `TurnOutput` schema，`summary` 符合 `Summary` schema；(d) 结构要求表逐条断言（T-CLI-08）。

安装幂等：`InstallSample` 查 `sample_installs`；已装且世界存在 → 返回既有 id（`200`）；`--fresh` / `?fresh=true` → 新副本（`201`）；世界已被删除 → 视为未安装。

## 5. 关键流程

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户终端
  participant CLI as fireside demo
  participant C as Container(同进程)
  participant IS as composition.InstallSample
  participant SV as uvicorn(create_app)
  participant B as 浏览器
  U->>CLI: uvx fireside demo
  CLI->>C: load_config → migrate → Container
  CLI->>C: ModelCatalog.refresh_availability()
  alt 无任何可用提供方
    CLI->>C: 路由→test；TestProviderControl.load_replay(prerecorded_run.json)
  end
  CLI->>IS: execute(name, fresh=false)
  IS-->>CLI: {world_id, channel_id, branch_id, act_id}（已装则复用）
  CLI->>SV: serve(open_url=/channels/{channel_id})
  SV-->>B: 舞台：首幕方向 + 3 个 Agent 席位 + 事前提醒 + 报价按钮
  B->>SV: 继续推演 → 事件逐条追加（真演或回放）
```

```mermaid
flowchart LR
  A[bench 子命令] --> B[InstallSample fresh]
  B --> C[驱动席 → AgentOccupant]
  C --> D[QuoteEstimator 报价 → 确认]
  D --> E[Advance / branch_from / Compare / embed]
  E --> F{账本 ≤ budget?}
  F -- 否 --> G[停止 · truncated=true]
  F -- 是 --> E
  E --> H[report.json + report.md]
  G --> H
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 端口被占 | `serve` 退出码 1，提示 `--port`；`demo` 同 |
| 迁移失败 / 需要更新版本的库 | 退出码 5；备份已在迁移前完成；提示 `db restore` |
| `secrets.yaml` 权限过宽 | `doctor` 报告并收紧（`02-llm.md §4.9`）；`serve` 启动时同样收紧并记日志 |
| `media gc` 误删 | 只删无任何 `media_assets` 行引用的文件；`--dry-run` 缺省先列出；删除前再次查库 |
| `db backup` 不含 `blobs/` | 缺省只备份数据库并在输出提示"素材在 blobs/，请一并复制"；打包数据库与素材的 `--with-blobs` 仍是未实现目标 |
| `demo` 时示例世界被用户改过 | 幂等返回既有 id，不覆盖；`--fresh` 才另装 |
| `demo --fresh` 多次 | 每次新世界，标题追加序号；`GET /samples.installed` 仍为 true |
| 浏览器无法打开（无桌面环境） | 打印 URL，不报错 |
| `bench` 中途提供方失败 | 当前幕 run 回滚（rehearsal），bench 记录 `interrupted_at_depth` 并写出部分报告，退出码 4 |
| `bench` 超预算 | 停止推进、写报告、退出码 6（AC-REH-11 同一机制） |
| `bench --model` 指向无 key 的提供方 | 报价阶段即失败，退出码 4，不安装示例副本 |
| `import rulebook --allow-pdf` | 仅当次进程覆盖策略；配置文件不变；终端打印 §12.4 提示 |
| 示例数据文件损坏 | `load()` 抛 `E_IMPORT_INVALID`（附 json 路径）；`GET /samples` 仍列出但 `installed=false, detail=invalid`（`01-rest-api.md §1`） |
| 交换文档主版本不兼容 | `load()` 拒绝并给 `min_app_version` 提示 |

## 7. 验收与测试

守护：INV-8、INV-9。对应验收：AC-CLI-01–05、AC-LLM-03（demo 离线）、AC-STO-01（serve 自动迁移前备份）、AC-IMP-01（demo 幂等装载）。

| 测试 | 类型 | 内容 |
|---|---|---|
| T-CLI-01 | E | 空 `FIRESIDE_HOME`：`fireside serve --port 0` 起服务，`/api/v1/health` 200，`config.yaml` 模板已写出（AC-CLI-01） |
| T-CLI-02 | I | `fireside --json doctor` 输出与 `GET /doctor` 字节级一致；构造 0600 过宽 / 无 key / 无静态资源三种情况，各检查项 `ok` 正确，退出码 3（AC-CLI-02） |
| T-CLI-03 | E | 无 key：`fireside demo --no-open` → 示例已装、路由为 test；随后经 API 开跑 → 事件追加 → 总结 → 定稿成功；账本成本 0（AC-CLI-03） |
| T-CLI-04 | I | `export module` 产物与 `POST /exports` 产物 JSON 相等（忽略 `generated_at / id`）；`import module` 后 `GET /worlds` 出现新世界（AC-CLI-04） |
| T-CLI-05 | I | `db migrate` 两次幂等；第一次迁移前 `backups/` 出现文件（AC-STO-01） |
| T-CLI-06 | I | `bench foundation --acts 2 --branches 2 --fork-at 1 --allow-test --yes` 在 test 模型下生成 `report.json/.md`，`metrics.decay_series` 长度正确（AC-CLI-05 的可执行子集；真实模型指标在夜间任务人工归档） |
| T-CLI-07 | S | bench Markdown 模板与生成报告不含判定词（好 / 差 / 通过 / 失败 / score / rating） |
| T-CLI-08 | I | 每个示例：schema 校验、`entity_ref` 解析、结构要求表逐条断言 |
| T-CLI-09 | I | `InstallSample` 幂等：两次返回相同 id；`fresh=true` 返回新 id；删除世界后再次安装视为未安装 |
| T-CLI-10 | U | 退出码映射：`E_PROVIDER_UNAVAILABLE→4`、迁移异常→5、`E_BUDGET_EXCEEDED→6`、`KeyboardInterrupt→130` |
| T-CLI-11 | A | `ContinuousActorHarness` 只允许出现在 `fireside_cli.bench`（V-2c 白名单条目），领域包中 grep 不到 |
| T-CLI-12 | I | `import rulebook x.pdf` 策略关闭 → 退出码 1 且 stderr 含 `E_IMPORT_POLICY`；`--allow-pdf` 后进入解析（AC-IMP-04 的 CLI 侧） |
