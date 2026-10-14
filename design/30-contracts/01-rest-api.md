# 01 · REST API 契约

前缀 `/api/v1`。JSON 请求 / 响应；错误为 `application/problem+json`（`04-errors.md`）。字段名 `snake_case`，与 `00-foundation/03-domain-model.md` 一致。服务端产出 OpenAPI 3.1，可用 `cd backend && uv run fireside openapi export --out ../frontend/openapi.json` 导出当前快照。前端 `pnpm gen:api` 生成 `api-client/src/generated.ts`，`typedClient.ts` 用 openapi-fetch 提供类型化客户端；旧手写资源封装保留兼容。`pnpm check:api` 校验运行时快照与生成差异，已接入 Verify 工作流。

常用查询参数：`branch`（分支 id）、`as_of_act`、`as_seat`（角色视角，见 §12）、`limit` / `cursor`（`05-cross-cutting.md §12`）；是否支持以各路由声明为准，不是每个端点都接受或应用这些参数。

本文于 2026-10-07 对齐当前路由清单，包含世界构建、故事主题、事件图谱、小说导入及本地作品版本。端点存在不表示全部业务验收目标已满足；具体行为缺口保留在[实现审计](../40-delivery/06-implementation-audit.md)，不以修改接口描述免除验收。

长任务接口返回 `202 Accepted` + 任务资源；完成通过 SSE（`02-sse-events.md`）或轮询任务资源得知。

## 1. 健康与首次运行

| 方法 | 路径 | 说明 | 响应 |
|---|---|---|---|
| GET | `/health` | 存活 | `{status, version}` |
| GET | `/doctor` | 数据库、密钥、本地模型、磁盘的检查结果 | `{checks: [{name, ok, detail}]}` |
| GET | `/tasks/{id}` | 通用长任务资源（总结重生成、自动推进 `AdvanceTask`、折叠）| `{id, kind, status, progress, result_ref?, error?}` |
| POST | `/tasks/{id}/cancel` | 取消通用长任务 | → task |
| GET | `/samples` | 可安装的示例世界 | `[{name, title, description, installed, detail?}]`（`detail` 说明示例文件损坏等） |
| POST | `/samples/{name}/install` | 安装示例世界并预建一部剧本与首幕方向；幂等：已安装返回 `200` + 既有 id，`?fresh=true` 强制再装一份返回 `201` | `201/200 {world_id, channel_id, branch_id, act_id}` |

## 2. 世界与实体

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/worlds` | 列表（含统计：人物数、设定数、剧本数） | → `WorldSummary[]` |
| POST | `/worlds` | 新建空白世界 | `{name, description?}` → `201 World` |
| GET | `/worlds/{id}` | | → `World` |
| PATCH | `/worlds/{id}` | 改名 / 描述 / 授权说明 | |
| DELETE | `/worlds/{id}` | 前置：无 channel | `204` |
| POST | `/worlds/{id}/fork` | P2：复制为新世界（origin = forked） | → `201 World` |
| GET | `/worlds/{id}/entities` | `?kind=&q=` | → `Entity[]`（角色含 `profile`） |
| POST | `/worlds/{id}/entities` | | `{kind, name, aliases?, summary?, attributes?, profile?}` → `201 Entity` |
| GET / PATCH | `/entities/{id}` | 档案编辑在此；`avatar_ref` 指向一条素材（§14），设为 null 即取下画像 | |
| DELETE | `/entities/{id}` | 前置：无席位引用；改为 `archived` 而非物理删除 | |
| GET | `/worlds/{id}/graph` | `?branch=&as_of_act=&as_seat=` 派生属性图；`as_seat` 时为该角色的**个人图**（输入 = 他知道的设定，含他的信念）| → `{nodes[], state_edges[]（含 modality: asserted\|believed, own?）, event_edges[], conflicts[]}` |
| GET | `/worlds/{id}/stream` | 世界级 SSE（导入进度、fact 变更），格式同 `02-sse-events.md` | text/event-stream |

## 3. 设定（fact）

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/worlds/{id}/facts` | `?layer=&channel=&branch=&as_of_act=&effective=true&q=`；`effective=true` 时必须给 `branch`（用其 tip 或草稿）| → `Fact[]`（含 `effective`、`terminated_at_act?`） |
| POST | `/worlds/{id}/facts` | 手写世界设定（幕外） | `{statement, structured?, knowledge?, presentation?, tags?}` → `201 Fact`（provenance handwritten，layer world）|
| GET | `/facts/{id}` | 含 `terminations[]`、`revision_chain[]`、`references: {last_depth, count}` | |
| POST | `/facts/{id}/revise` | 驱动席修订 → 新版本 | `{statement, structured?}` → `201 Fact` |
| POST | `/facts/{id}/retract` | 全局失效 | `{note?}` → `Fact` |
| POST | `/facts/{id}/pick` | 捡回到分支（cherry-pick） | `{target_branch_id}` → `201 Fact` |
| POST | `/facts/{id}/promote` | 收进世界 | `{knowledge?, presentation?}` → `201 Fact` |
| PATCH | `/facts/{id}/knowledge` | 改"谁知道" / 排版层（不改语句） | `{knowledge?, presentation?}` |

## 4. 剧本 / 牌局（channel）

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/channels` | `?world=` 含正传进度、累计花费、平行线数、命门数 | → `ChannelSummary[]` |
| POST | `/channels` | 新故事向导终点 | `{world_id, title, preset: screenwriter\|trpg, seats: [{entity_id, occupant}], settings?}` → `201 Channel`（同时建 Timeline、首条分支、驱动席）|
| GET / PATCH | `/channels/{id}` | | |
| DELETE | `/channels/{id}` | 归档而非删除 | |
| GET / PUT | `/channels/{id}/permissions` | 权限矩阵；PUT 校验蕴含约束 | `PermissionMatrix` |
| GET / PUT | `/channels/{id}/settings` | 分层模型覆盖、并行上限、默认轮数、报价 | `ChannelSettings` |
| GET | `/channels/{id}/seats` | 角色视图（`as_seat`）下只回 `occupant.kind`，不回模型配置与主体 | → `Seat[]`（含实体摘要、占据者）|
| POST | `/channels/{id}/seats` | 加席位 | `{entity_id, occupant?}` → `201 Seat` |
| PATCH | `/seats/{id}` | 换人：`occupant` | `{occupant}` → `Seat` |
| DELETE | `/seats/{id}` | 前置：该席位没有任何作者事件、且不被任何受众快照引用；否则 `E_SEAT_IN_USE`（改用"不在场"）| `204` |
| GET | `/channels/{id}/screen` | 事件流。`?branch=&from_act=&to_act=&as_seat=`。作者视图含子 channel 事件（带 `sub_channel`）；`as_seat` 时只含受众包含该席位的事件 | → `{acts: [{act, events[]}]}` |
| GET | `/channels/{id}/event-graph` | `?branch=&focus=&hops=1&direction=both&edge_kinds=&from_depth=&to_depth=&limit=160&q=&kind=&author=&as_seat=`；`hops` 0–3、`limit` 1–300，先过滤角色可见事件再派生 | → `EventGraphView`；详见[事件图谱](../20-frontend/10-event-graph.md) |
| GET | `/channels/{id}/stream` | SSE（`02-sse-events.md`），`?as_seat=` | text/event-stream |
| GET | `/channels/{id}/usage` | `?branch=&period=` | → `UsageAggregate` |

## 5. 版本线（timeline）

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/channels/{id}/timeline` | 整棵树：`acts[]`（结构 + 标题 + is_key_act + usage）、`branches[]`、`canon_branch_id` | → `TimelineView` |
| POST | `/channels/{id}/branches` | 从某幕开平行线 | `{from_act_id, name?}` → `201 Branch`；超并行上限时 `409 E_PARALLEL_LIMIT`，可 `?force=true` |
| PATCH | `/branches/{id}` | 改名 / `abandoned` | |
| GET | `/branches/{id}/lineage` | | → `Act[]` |
| PUT | `/channels/{id}/canon` | 定正传 | `{branch_id}` |
| POST | `/acts/{id}/redraft` | 回到这里换一条路 | `{name?}` → `201 {branch, draft_act}` |

## 6. 幕与推演（rehearsal）

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| POST | `/branches/{id}/acts` | 开草稿 | `{direction: {text, granularity, placeholders?, axis?}, present_seat_ids, title?, scene?, is_key_act?}` → `201 ActDetail`（含 `reminders[]`）|
| GET | `/acts/{id}` | `ActDetail = Act + ActRecord + runs[] + candidates[] + conflicts[] + reminders[]` | |
| PATCH | `/acts/{id}` | 草稿期改方向 / 在场 / 标题 / 命门 | |
| DELETE | `/acts/{id}` | 弃掉草稿（事件、子 channel、候选一并删除；账本保留）| `204` |
| POST | `/acts/{id}/quote` | 报价 | `{plan?}` → `Quote` |
| POST | `/acts/{id}/runs` | 开跑 | `{plan?}` → `202 Run` |
| GET | `/runs/{id}` | | → `Run` |
| POST | `/runs/{id}/cancel` | 回滚本 run 事件 | → `Run(cancelled)` |
| POST | `/runs/{id}/human-turn` | 人类席位出手 | `{seat_id, speech?, action?}` → `Run` |
| POST | `/runs/{id}/skip-turn` | `{seat_id, mode: skip\|let_agent}` | |
| POST | `/acts/{id}/narration` | 驱动席旁白（run 暂停或未开跑时）| `{text}` → `201 Event` |
| POST | `/acts/{id}/summary` | 生成 / 重生成总结（长任务）| → `202 {task_id}` |
| POST | `/acts/{id}/redo` | 删除全部事件与总结，保留方向与在场 | → `ActDetail` |
| POST | `/acts/{id}/commit` | 定稿 | → `ActDetail(committed)`；`409 E_TIP_MOVED / E_RUN_ACTIVE / E_SUMMARY_REQUIRED` |
| POST | `/acts/{id}/directions/suggest` | 沿分歧轴给 2–3 个方向（DirectionAssistant）| `{axis}` → `{suggestions[]}` |
| POST | `/branches/{id}/advance` | Agent 驱动席自动推进 N 幕（长任务，逐幕报价与预算上限）；`dry_run=true` 只返回 N 幕的合计报价不执行（平行线页"把这条也推到第 N 幕 · 约 ¥"）| `{acts: n, budget_usd_micros?, auto_commit: bool, dry_run?: bool}` → `202 {task_id}` 或 `200 Quote` |

> **组合操作**：总结浮层的"从这里分一条平行线"作用于**草稿幕** = 先 `POST /acts/{id}/commit`，再 `POST /acts/{id}/redraft`（本幕成为一条线，新草稿在同一父幕下成为另一种可能）。前端按此两步编排，不另设端点。

## 7. 子 channel

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| POST | `/acts/{id}/sub-channels` | 驱动席开辟 | `{kind, member_seat_ids, cue_level?, place_hint?}` → `201 SubChannel`；矩阵不允许该 kind 时 `409 E_PERMISSION_MATRIX` |
| GET | `/sub-channels/{id}` | 作者或成员可读（`as_seat` 非成员 → `403 E_VISIBILITY_DENIED`）| → `SubChannel + events[]` |
| POST | `/sub-channels/{id}/messages` | 驱动席（幕前指令 / 裁定说明）或人类成员发言；驱动席手动裁定时附 `result` 以产出公屏结果事件 | `{text, kind?, result?: {actor_seat_id, intent, success}}` → `201 Event`（含 result 时返回 `{process_event, result_event}`）|
| POST | `/sub-channels/{id}/close` | 关闭 → 投递降级摘要 | `{action_phrase?, cue?}` → `{sub_channel, summary_event}` |
| POST | `/sub-channels/{id}/run` | 在该子 channel 内推演若干轮（串行于主公屏）| `{rounds}` → `202 Run` |
| GET | `/acts/{id}/requests` | 开辟申请（驱动席可见）| → `Event(kind=request)[]` |
| POST | `/acts/{id}/requests` | **人类席位**（角色视图 / 客人）申请私下说几句；产生 `request` 事件，受众仅驱动席 | `{kind: private, with_seat_ids[]}` → `201 Event` |

## 8. 整理（curation）

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/acts/{id}/candidates` | | → `FactCandidate[]` |
| POST | `/candidates/{id}/adopt` | `{layer, knowledge?, presentation?, target_branch_id?}` → `FactCandidate(adopted)`；`target_branch_id` 仅用于幕已定稿的迟采纳，缺省为 `Act.branch_id`。已采纳但未物化的候选可再次 adopt 改层 / 改知晓者 |
| POST | `/candidates/{id}/discard` | | |
| GET | `/channels/{id}/conflicts` | `?status=open` | → `Conflict[]`（含两侧全文与出处幕）|
| POST | `/conflicts/{id}/resolve` | `{choice: keep_existing\|take_new\|both_as_claim\|both_hold}`（`both_hold` 仅语义冲突）| |
| GET | `/channels/{id}/annotations` | 线头与备注 | |
| POST | `/acts/{id}/annotations` | `{kind, text, refs}` | |
| PATCH | `/annotations/{id}` | 收线 / 改文 | |

## 9. 洞察（insight）

| 方法 | 路径 | 说明 | 响应 |
|---|---|---|---|
| GET | `/acts/{id}/reminders` | 事前 / 事后提醒 | `Reminder[]` |
| POST | `/reminders/{id}/dismiss` | 知道了 | → `Reminder(dismissed)` |
| POST | `/reminders/{id}/use` | 这幕用它：把提醒文本作为提示附到方向 | → `ActDetail` |
| GET | `/channels/{id}/compare?a=&b=` | 对照（0 次模型调用）| `Comparison` |
| GET | `/channels/{id}/diagnostics?branch=` | 一次取全：`decay[]`（每个分岔点）、`suspensions[]`、`dead_facts[]`、`open_conflicts`、`ooc_signals[]` | `Diagnostics` |
| GET | `/worlds/{id}/diagnostics/dead-facts?branch=` | 世界页内嵌用 | `Suspension[]` |
| POST | `/channels/{id}/fold` | P2：折叠 N 条分支 | `{branch_ids[]}` → `202 {task_id}` |

## 10. 导出 / 导入

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| POST | `/exports` | `{kind: module\|script, world_id? \| branch_id?, format: json\|bundle\|markdown\|html\|pdf\|foundry, options?: {…, include_media?: none\|uploaded_only\|all}}` → `201 ExportJob`（json / markdown / html 同步 `ready`；bundle / pdf / foundry `202`）|
| GET | `/exports/{id}` | | → `ExportJob` |
| GET | `/exports/{id}/download` | 文件 | |
| DELETE | `/exports/{id}` | 作者删除作业与产物；排队/生成中返回 `E_EXPORT_ACTIVE` | → `204` |
| GET | `/exports/{id}/preview` | HTML 预览（用于打印为 PDF）| text/html |
| POST | `/imports/module` | multipart 上传交换 JSON 或 `.zip` bundle（含素材）；`{into_world_id?}` 为空则新建世界 | → `201 ImportJob(done \| proposed) + world_id`；合并模式有冲突项时为 `proposed` 待审 |
| POST | `/imports/rulebook` | multipart：`.md / .txt / .json`；`.pdf` 受 `policy.import.allow_pdf`；`{into_world_id?}` 为空则**立即**新建空世界并在响应中返回其 id（进度走 `GET /worlds/{id}/stream`）| → `202 ImportJob`（`world_id` 必有）|
| POST | `/imports/novel` | 作者权限；multipart `{file, into_world_id?, name?}`，复用可恢复分块导入并记录 `source_kind=novel`、章节与出处 | → `202 ImportJob`；世界级 SSE 通知进度，采纳 / 拒绝 / 续跑复用下列接口 |
| GET | `/imports/{id}` | 含 `items[]` 分页 | |
| POST | `/imports/{id}/accept` | `{item_ids?: [], all?: true}` | |
| POST | `/imports/{id}/reject` | | |
| POST | `/imports/{id}/resume` | 续跑因提供方不可用而 `failed` 的规则书导入（分块幂等）| → `202 ImportJob` |
| POST | `/imports/script` | P2 | |

### 本地作品

`/works`、`/works/{id}/versions`、`/work-versions/{id}` 的固定版本、公开阅读、撤回与独立取用见[完整作品契约](05-publications.md)。全部端点要求作者视角；这些操作不调用模型。

## 11. 模型、花费与设置

| 方法 | 路径 | 说明 | 响应 |
|---|---|---|---|
| GET | `/models` | 注册表 + 每个模型的可用性（是否有 key / 本地端点是否在线）；`auto` 表示参与空槽位自动挑选，`info` 为 models.dev 资料（显示名、发布日期、知识截止、缓存价、状态；无资料为 null）| `ModelSpec[] + availability` |
| GET | `/settings/model-catalog` | 文字模型资料的来历：`origin`（`snapshot` 随版本附带 / `cache` 手动更新过）、`fetched_at`、`url`、`models` | `ModelCatalogOut` |
| POST | `/settings/model-catalog/refresh` | 从 models.dev 拉取最新公开资料（不带用户数据）并写本地缓存；失败 `503 E_PROVIDER_UNAVAILABLE`，目录不变 | `ModelCatalogOut` |
| GET | `/media/models` | 生成模型目录（图像 / 音频）+ 可用性；`?modality=` | `MediaModelSpec[] + availability` |
| GET / PUT | `/settings/providers` | 提供方端点与密钥（PUT 明文，GET 掩码）；同名同端点合并，端点不同按类型分条，每条带 `kinds: (text\|media)[]`；PUT 按 kinds 更新，省略时更新该名称已有类型；端点写 provider-settings.yaml 并跨重启恢复，密钥另存 secrets.yaml | |
| POST | `/settings/providers/{name}/test` | 实测可用；可选 `?kind=text\|media` 只测对应类型，省略时分别测试。任一类型可用时返回成功并保留各类型结果 | `{ok, latency_ms, detail, kinds_tested, results: {text?: Availability, media?: Availability}}` |
| GET / PUT | `/settings/model-defaults` | 缺省模型三槽位（default / cheap / embed；空 = 自动），返回 `configured / effective / forced`（D-057；取代旧的 `/settings/routing`） | `ModelDefaultsOut` |
| GET | `/agent-templates` | 每个角色的全局模板（模型 / 命门幕模型 / 系统提示词 / 缺省工具 / harness / 可用技能） | `AgentTemplateDto[]` |
| PUT / DELETE | `/agent-templates/{role}` | 部分更新 / 回到缺省 | `AgentTemplateDto` |
| GET / PUT | `/settings/media-routing` | 用途（画像 / 场景图 / 封面 / 配乐 / 环境音 / 音效 / 配音）→ 模型；`prefer_local` | `MediaRoutingPolicy` |
| GET / PUT | `/settings/preferences` | 主题、头像、货币、汇率、语言、显示名 | `Preferences` |
| GET | `/settings/policy` | 只读策略开关（含 `media.generation_enabled`）| |
| GET | `/usage` | `?channel=&branch=&act=&world=&job=&modality=&period=month` | `UsageAggregate + records[]`（`by_modality` 拆出图像 / 音频那一份）|

## 12. 访问与视角（access）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/me` | 当前主体（owner 或 guest + 绑定席位）|
| POST | `/channels/{id}/invites` | P2：`{seat_id, expires_in}` → `{url}` |
| POST | `/invites/{token}/claim` | P2：换 session，绑定席位 |
| DELETE | `/invites/{id}` | |

**`as_seat` 语义**：任何带 `as_seat` 的读接口按 `visible_events()` 过滤，且隐藏：方向、总结、候选、冲突、提醒、批注、非成员子 channel、`knowledge.scope = secret` 且不含该角色的设定、花费、未绑定到可见目标的素材与素材的生成描述（§14）。客人 session 忽略请求中的 `as_seat`，强制使用绑定席位。拥有者可自由切换。

`as_seat` 下 `GET /acts/{id}` 返回 **`ActDetailRestricted`**：`{ act, record: { present_seat_ids, kind }, runs: Run[]（去掉 plan 与 usage）, awaiting?: {seat_id} }`，其余字段不出现（而非置 null），以便在 OpenAPI 中作为独立 schema 校验。

## 13. 资源形状摘录

```ts
// ActDetail
{ act: Act, record: ActRecord, runs: Run[], candidates: FactCandidate[],
  conflicts: Conflict[], reminders: Reminder[], quote?: Quote, capabilities: { can_run, can_commit, can_redo, blockers: ErrorCode[] } }

// TimelineView
{ canon_branch_id, branches: Branch[], acts: (Act & { is_key_act, usage, title, has_draft })[] }

// Comparison — 见 03-domain-model.md §8.2；不含任何评分字段
// Quote
{ calls: [{ purpose, model, est_tokens_in, est_tokens_out, est_usd_micros }], total_usd_micros, basis: 'history' | 'default', parallel_factor: 1 | 2 }
```

`capabilities.blockers` 让前端不必复现服务端前置条件逻辑（定稿按钮灰置原因直接来自服务端）。

## 14. 素材（media）

素材是附件，不是叙事资产（INV-4）；世界级资源，实时事件走 `GET /worlds/{id}/stream`。`world_id = null` 的全局素材只用于主体头像。

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/worlds/{id}/media` | `?kind=image\|audio&role=&bound_to=<kind>:<id>&status=active&q=&limit=&cursor=`；`as_seat` 下只含可见素材 | → `Page<MediaAsset>` |
| POST | `/worlds/{id}/media` | multipart 上传：`file` + `{role?, title?, caption?, tags?, license_note?}`；mime 按魔数校验白名单；同内容 → `200` 既有 | → `201 MediaAsset` / `200 MediaAsset`（`created: false`）|
| POST | `/media` | 全局素材上传（头像），同上 | → `201 MediaAsset` |
| GET | `/media/{id}` | `as_seat` 下为 `MediaAssetRestricted`（无 `provenance.prompt_snapshot / generation_id / model`）| → `MediaAsset` |
| PATCH | `/media/{id}` | 只能改 `title / caption / tags / role / license_note`；改出处或内容 → `409 E_IMMUTABLE` | |
| DELETE | `/media/{id}` | 归档；`?purge=true` 物理删除记录（前置：无引用，否则 `409 E_MEDIA_IN_USE` 附 `references`）| `204` |
| GET | `/media/{id}/content` | 字节；`?variant=thumb\|medium`（仅图像）；支持 `Range`；`ETag` = sha256；`as_seat` 不可见 → `403` | 二进制 |
| GET | `/media/{id}/references` | 谁在用：`{entity_avatar_ids[], principal_ids[], bindings[], style_preset_ids[]}` | |
| GET | `/worlds/{id}/media/bindings` | `?target=<kind>:<id>` | → `MediaBinding[]` |
| POST | `/worlds/{id}/media/bindings` | `{asset_id, target: {kind: world\|entity\|channel\|act\|fact, id}, slot: cover\|scene\|bgm\|ambience\|gallery\|illustration, knowledge?: {scope, known_by}, sort_order?}`；`knowledge` 语义同 fact，缺省按槽位 common，`fact` 目标不可带（继承）；非法组合 `400`；单槽位替换 | → `201 MediaBinding`（`replaced?: MediaBinding`）|
| PATCH | `/media/bindings/{id}/knowledge` | 改"谁看得见"：`{knowledge}`；`fact` 目标 → `400` | → `MediaBinding` |
| DELETE | `/media/bindings/{id}` | 取下 | `204` |
| GET | `/channels/{id}/slots` | 舞台一次取全：`?act=` → `{cover?, scene?, bgm?, ambience?}`（幕 > 地点 > 剧本 > 世界）；`as_seat` 时链上每级先过 `known()` | → `SlotView` |
| GET | `/facts/{id}/illustrations` | 这条设定的插图；`as_seat` 下该 fact 不在 `facts_known` → `404 E_NOT_FOUND` | → `MediaAsset[]` |
| GET / POST | `/worlds/{id}/style-presets` | 画风列表 / 新建 `{name, prompt_prefix?, prompt_suffix?, negative?, model?, options?, reference_asset_ids?}` | → `StylePreset[]` / `201 StylePreset` |
| PATCH / DELETE | `/style-presets/{id}` | | |
| PUT | `/worlds/{id}/style-presets/default` | `{style_preset_id}` | |
| POST | `/worlds/{id}/media/prompt-draft` | 从设定组装描述：`{purpose, entity_id? \| act_id? \| text?, style_preset_id?, include_fact_ids?: [], polish?: false}`；`polish=false` 时 0 次模型调用（响应头 `X-LLM-Calls: 0`）| → `PromptDraft {text, negative?, sources: {entity_ids[], fact_ids[], act_id?}, polished, llm_calls}` |
| POST | `/worlds/{id}/media/generations` | `{purpose, prompt: {text, negative?, seed?}, draft?, style_preset_id?, model?, options?, count?: 1, bind_to?: {target, slot}, dry_run?: false}`；`dry_run=true` 只报价；策略关闭 → `403 E_MEDIA_POLICY`；活动作业达上限 → `409 E_RUN_ACTIVE` | → `202 GenerationJob` 或 `200 MediaQuote` |
| GET | `/worlds/{id}/media/generations` | `?status=&limit=&cursor=` | → `Page<GenerationJob>` |
| GET | `/media/generations/{id}` | | → `GenerationJob` |
| POST | `/media/generations/{id}/cancel` | | → `GenerationJob(cancelled)` |
| POST | `/media/gc` | 清理无引用的素材文件 `{dry_run?: true}`（全局设置"数据在哪"）| → `{scanned, orphans, freed_bytes}` |

资源形状摘录：

```ts
// MediaAsset
{ id, world_id: WorldId | null, kind: 'image' | 'audio',
  role: 'portrait' | 'scene' | 'cover' | 'bgm' | 'ambience' | 'sfx' | 'voice' | 'reference' | 'other',
  mime, size_bytes, width?, height?, duration_ms?, title, caption?, tags: string[],
  provenance: { kind: 'uploaded' | 'generated' | 'imported' | 'sample', generation_id?, model?, provider?,
                prompt_snapshot?: { text, negative?, seed?, style_preset_name? }, import_job_id?, origin?: Provenance, license_note? },
  status: 'active' | 'archived', created_at, updated_at,
  content_url: `/api/v1/media/${id}/content`, thumb_url?: string }
// MediaQuote
{ lines: [{ purpose, model, count, unit: 'image' | 'second' | 'character' | 'request', units, est_usd_micros, cost_unknown }],
  total_usd_micros, cost_unknown }
// GenerationJob
{ id, world_id, purpose, prompt, draft?, style_preset_id?, model?, options, count, bind_to?,
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled',
  progress: { stage, done, total }, output_asset_ids: string[], usage?: { units, unit, cost_usd_micros, cost_unknown, model, latency_ms },
  quote: MediaQuote, error?: { code, reason?, message }, title_hint, channel_id?, origin: 'manual' | 'voice_line',
  created_at, started_at?, ended_at? }
```

`GET /worlds/{id}/media/generations` 只列 `origin = manual` 的作业（稿纸配音的作业不进这个列表）。

## 14a. 声线与稿纸配音（`10-backend/19-media.md §2.7 / §2.8 / §4.9`）

| 方法 | 路径 | 说明 | 返回 |
|---|---|---|---|
| GET | `/worlds/{id}/voice-profiles` | 作者 | → `VoiceProfile[]` |
| PUT | `/worlds/{id}/voice-profiles` | 写入或覆盖一个目标的声线 `{entity_id?: null=旁白, model?, options?, sample_text?, sample_asset_id?}`；人物须是本世界的人物 → 否则 `400` | → `VoiceProfile` |
| DELETE | `/voice-profiles/{id}` | | `204` |
| GET | `/channels/{id}/voice-lines` | `?act_ids=…`（可重复，≤100）；角色视图只含受众里有该席位的记录 | → `VoiceLine[]` |
| POST | `/channels/{id}/voice-lines` | 作者；`{event_ids?: [], act_ids?: [], mode: 'missing' \| 'stale' \| 'all', dry_run?: false}`；`dry_run` 只报价；策略关闭 → `403 E_MEDIA_POLICY` | → `200 VoiceQuote` 或 `202 {queued: EventId[], quote: VoiceQuote}` |
| POST | `/channels/{id}/voice-lines/cancel` | 作者；撤下排队中的（生成中的那句照常完成）| → `{cancelled}` |
| GET | `/channels/{id}/voice-lines/{event_id}/audio` | 当前配音的音频；角色视图须在该记录的受众里，否则 `404` | 音频字节 |

试听没有专用接口：`POST /worlds/{id}/media/generations {purpose: 'voice', model?, options, prompt: {text}, bind_to?: {entity_id}, title_hint}`。剧本设置 `PUT /channels/{id}/settings` 的 `voice: {auto}` 打开自动配音。

```ts
// VoiceProfile
{ id: 'vox_…', world_id, entity_id: EntityId | null, model: string | null, options: Record<string, unknown>,
  sample_text, sample_asset_id: MediaId | null, created_at, updated_at }
// VoiceLine（一条可配音记录的状态）
{ event_id, act_id, speaker_entity_id: EntityId | null, status: 'none' | 'idle' | 'queued' | 'running' | 'failed',
  has_audio, asset_id: MediaId | null, duration_ms: number | null, stale: boolean, characters: number,
  error?: { code, reason?, message } | null }
// VoiceQuote
{ lines, characters, total_usd_micros, cost_unknown, skipped }
```

## 15. Agent 实例（agents，`10-backend/20-agents.md §6`）

全部作者权限。档案是剧本级配置；调用记录是缓存与支撑类，可清空。

| 方法 | 路径 | 说明 | 请求 → 响应 |
|---|---|---|---|
| GET | `/channels/{id}/agents` | 每个非 actor 角色一份 + 每个角色席位一份；未持久化的是缺省档案（`persisted: false`）| → `AgentProfile[]` |
| PUT | `/channels/{id}/agents` | upsert：`{role, seat_id?, worldview?, style?, instructions?, tools?, model?, key_act_model?, monologue?: {mode: off\|on_demand\|every_turn, max_chars}, max_tool_calls?}`；角色视角与作者视角的工具混用 / 未知工具 → `400 E_VALIDATION`；每次写入 `version+1` | → `AgentProfile` |
| DELETE | `/channels/{id}/agents/{profile_id}` | 回到缺省 | → `AgentProfile`（`persisted: false`）|
| POST | `/channels/{id}/agents/invoke` | 试调用：`{seat_id, act_id?}`（缺省正传草稿幕，否则正传最新一幕）；不落事件，只写一条 `dry_run` 调用记录 | → `{output: {speech, action}, inner_monologues[], context_tokens, trace: AgentTraceSummary}` |
| GET | `/agent-loops` | 已登记的运行引擎：`available`（可选依赖已安装；驱动本机命令行的引擎 = 找得到命令行）、`extra`、`command`（驱动的本机命令行，如 `kimi` / `opencode`）、`model_format`（Agent 设置里指定模型的写法，如 `kimi:<别名>`、`opencode:<提供方>/<模型>`、`google:<模型名>`）、`ready`（此刻能不能跑；null = 探测不出）、`auth`（`gateway` 经文本服务 / `api_key` 已配置的 API 密钥 / `login` 本机命令行登录或本机存的密钥）、`detail`（一句说明，不含账号信息）、`active`（是否为全局引擎）。Claude / Codex / Kimi Code / OpenCode 的状态现场问本机命令行（`claude auth status` / `codex login status` / `kimi --version` 与配置文件 / `opencode --version`、`auth export`、`api model.default`），Antigravity 只看有没有 Gemini API 密钥，都不发模型请求 | → `AgentLoopDto[]` |
| PUT | `/settings/agent-loop` | 全局运行引擎 `{loop}`：立即生效、存进设置表，启动时覆盖配置文件的 `agents.loop`；未安装的引擎 → `400 E_VALIDATION`，未登录只在界面提示 | → `AgentLoopDto[]` |
| GET / PUT / DELETE | `/agent-templates[/{role}]` | 全局角色模板；PUT 可部分更新 `model`、`key_act_model`、`system_prompt`、`tools`、`loop` 与 `harness` | → `AgentTemplateDto[]` / `AgentTemplateDto` |
| GET | `/channels/{id}/agent-traces` | `?run_id=&act_id=&seat_id=&limit=`，新 → 旧 | → `AgentTraceSummary[]` |
| GET | `/agent-traces/{id}` | 含 `output`、`context`（上下文构建记录）与 `messages`（所选运行引擎的转录，思考片段按 `agents.keep_thinking` 保留）| → `AgentTrace` |

事件新增 kind `inner_monologue`（角色的内心独白）：作者视图可见；`as_seat` 视图只见自己的；SSE `event.appended` 按同一受众规则投递。


## 16. 世界构建与创作助手（authoring）

以下端点全部要求作者权限。会话按世界保存，生成只写待审阅提案，采纳后才写入 Base Wiki；`ask` 模式不生成修改提案。联网仅在 `web_search=true` 时使用单独的 `search_query`，查询可用性由 capabilities 返回。完整操作模型见[Authoring 设计](../10-backend/21-authoring.md)。

| 方法 | 路径 | 请求 / 查询 | 响应 |
|---|---|---|---|
| GET | `/authoring/capabilities` | — | `{web_search: {provider, available, label, reason?}}` |
| GET | `/worlds/{id}/authoring/sessions` | — | `AuthoringSession[]` |
| POST | `/worlds/{id}/authoring/sessions` | `{title?: string}`（最多 120 字符） | `201 AuthoringSession` |
| GET | `/authoring/sessions/{id}` | — | `{session, messages[], proposals[]}` |
| POST | `/authoring/sessions/{id}/messages` | `{content, mode?: ask\|edit, entity_id?, context_entity_id?, selected_text?, web_search?, search_query?}` | `200 {session, message, proposal?}` |
| POST | `/worlds/{id}/authoring/generate` | `{prompt?, kind?, entity_id?, context_entity_id?, selected_text?, web_search?, search_query?}`；空提示可起草框架 | `201 Proposal` |
| GET | `/worlds/{id}/authoring/proposals` | `?status=pending\|applied\|rejected` | `Proposal[]` |
| GET | `/authoring/proposals/{id}` | — | `Proposal` |
| PATCH | `/authoring/proposals/{id}` | `{expected_revision, operations[]}`，1–30 项 | `Proposal`，修订号增加 |
| POST | `/authoring/proposals/{id}/apply` | 可选 `{expected_revision?, operation_indexes?}`；省略索引表示采纳全部操作 | `Proposal`；世界快照或提案修订冲突为 `409 E_AUTHORING_CONFLICT` |
| POST | `/authoring/proposals/{id}/reject` | — | `Proposal(rejected)` |

采纳接口对已 applied 提案幂等返回；pending 提案若已编辑过（`revision>0`），必须提供匹配的 `expected_revision`，不能依赖可选字段绕过版本校验。

`content` 为 1–20000 字符，`prompt` 最多 20000、`selected_text` 最多 2000、`search_query` 最多 300。`entity_id` 表示明确修改目标，`context_entity_id` 仅提供上下文。`Proposal` 含 `world_id`、`session_id?`、`status`、`summary`、`operations[]`、`citations[]`、`base_revision`、`revision`、`applied_operation_indexes[]` 与 `result_ids[]`。

## 17. 故事主题（theme）

模板管理和主题变更要求作者权限；角色只能读取受邀 / 当前视角所属剧本的主题。模板规格、主题快照和修订号见[故事主题设计](../20-frontend/08-story-themes.md)。

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| GET | `/themes/templates` | — | `ThemeTemplate[]` |
| POST | `/themes/templates` | `{name, description?, spec}` | `201 ThemeTemplate` |
| GET | `/channels/{id}/theme` | — | `StoryTheme`；旧剧本按需初始化 |
| PUT | `/channels/{id}/theme` | `{name, spec, expected_revision}` | `StoryTheme` |
| POST | `/channels/{id}/theme/generate` | `{expected_revision?}` | `StoryTheme` |
| POST | `/channels/{id}/theme/apply` | `{template_id, expected_revision}` | `StoryTheme` |

`name` 去除首尾空白后为 1–80 字符，模板 `description` 最多 500 字符；主题 `expected_revision` 最小为 1。更新或应用模板时版本不匹配返回 `409 E_THEME_CONFLICT`。生成时省略版本号的兼容行为不替代客户端携带当前修订号的并发保护。
