# 15 · fireside-server（HTTP API、实时连接、后台任务、静态托管）

## 1. 职责与边界

`fireside-server` 是唯一的进程入口适配器：把 `30-contracts/` 的 REST / 实时连接契约落成 FastAPI 应用，把所有领域包的应用服务装配成一个可运行的进程（组合根），并承载 D-001 决定的"单进程内后台任务执行器"。

| 做 | 不做 |
|---|---|
| 应用工厂 `create_app(settings)` 与 DI 容器（组合根） | 任何领域规则：前置条件、可见性、归属层判定都在领域包 |
| 12 组 router（对应 `01-rest-api.md` 的 12 节）+ 静态托管 + 一条多路复用的实时连接（`/api/v1/ws`，D-067） | 前端过滤可见性（A9 / D-015）：server 只把 `ViewContext.effective_seat` 传给用例 |
| DTO 层：领域实体 ↔ 契约形状；`capabilities.blockers` 与 409 同源 | 直接访问数据库：一律通过 `fireside_store` 的仓储与 `@transaction` |
| problem+json 异常处理器（`HTTP_STATUS_BY_CODE` 来自 kernel） | 调用提供方 SDK（V-9a）：一律经 `fireside_llm.Gateway` |
| `TaskRunner`：asyncio 任务注册、每分支锁、取消、崩溃恢复入口 | 消息队列 / 多进程 worker（D-001 否决） |
| `Broadcaster`：领域事件 → 帧，按订阅者视角过滤，环形缓冲补发；`Connection`：一条 WebSocket 上的认证、订阅与发送；`ReplyRegistry`：创作助手回复的后台任务 | — |
| **组合用例**（`composition/`）：跨同层领域包且无天然归属者的编排（建剧本、装示例、开幕带提醒） | 把这类编排塞进某个领域包（会制造反向依赖） |
| 设置端点、鉴权、上传 / 下载、请求日志、`X-LLM-Calls` | CORS（同源 SPA，缺省关闭） |

守护的不变式：INV-1（`as_seat` 服务端裁决、实时推送按受众过滤）、INV-6（TaskRunner 的回滚钩子与恢复入口只调用用例，不越过它们改数据）、INV-8（OpenAPI 字段名扫描 AC-SRV-06）、INV-9（`X-LLM-Calls`、日志脱敏）。

## 2. 资源模型（server 无领域实体，只有基础设施对象与 DTO）

| 对象 | 字段 | 说明 |
|---|---|---|
| `ServerSettings` | `bind`(默认 `127.0.0.1`) `port`(8000) `token: str?` `static_dir` `max_upload_mb`(20，导入) `media_max_upload_mb`(50，素材；来自 `config.section("media")`) `debug` `realtime: {ring_size: 500, ring_ttl_s: 600, heartbeat_s: 20, queue_max: 256, auth_timeout_s: 10, max_subscriptions: 32, allowed_origins: [], draft_interval_s: 0.06}` `tasks: {shutdown_grace_s: 5}` | 从 `config.section("server")` 构造（kernel §4.8）；`bind != loopback ∧ token is None` → 启动拒绝（AC-ACC-01） |
| `ViewContext` | `principal: Principal` `is_author: bool` `effective_seat_id: SeatId?` `effective_entity_id: EntityId?` `channel_id?` | 每请求一个；`fireside_access` 的 `ResolveView` 用例产出（见 §4.3） |
| `Capabilities` | `can_run` `can_commit` `can_redo` `blockers: list[ErrorCode]` | 由 rehearsal 的 `ActPreconditions.check(act_id) -> list[DomainError]` 派生；**同一函数**在 `commit/runs/redo` 用例执行时抛出第一条（AC-SRV-02） |
| `Problem` | `type` `title` `status` `detail` `code` `errors?` `trace_id` | RFC 9457；`type = "https://fireside.dev/errors/<code>"` |
| `Frame` | `id: str(ULID，frm_；不进缓冲的帧为空)` `topic` `name` `payload` `visibility: VisibilityRule` `ts` `reducer?` | `reducer` 为角色视图裁剪 payload 的函数（如 `run.started` 去掉 `plan`） |
| `VisibilityRule` | `Everyone` `AuthorOnly` `Audience(seat_ids)` `SeatOrAuthor(seat_id)` `MembersOrAuthor(seat_ids)` `Knowledge(scope, known_by_entity_ids)` | 与 `02-realtime.md` 的"角色视图过滤"列一一对应 |
| `Subscription` | `key`（连接内订阅号）`topic: ("channel" \| "world" \| "authoring", id)` `view: Viewer` `sink: FrameSink`（所属连接） | 一个订阅；一条连接可有多个 |
| `TaskHandle` | `task_id` `kind: run \| summary \| advance \| export \| import \| fold \| generation` `lock_key: str?`（如 `branch:<id>`；素材生成不加锁，靠 `media.max_active_generations` 限流） `status` `ref_id?`（Run / ExportJob / ImportJob 的 id） `error?` `started_at` | 进程内注册表项；**不落库**，落库状态在各自资源上（Run.status 等） |
| `TaskResource`（DTO） | `task_id` `kind` `status: queued \| running \| succeeded \| failed \| cancelled` `ref: {type, id}?` `progress?` `error?` | 契约 `GET /tasks/{id}` 的响应形态（`01-rest-api.md §1`） |

## 3. 端口

### 3.1 依赖（注入到容器）

| 来源包 | 使用的应用服务 / 端口 |
|---|---|
| `fireside_kernel` | `InProcessEventBus`、`SystemClock`、`load_config`、`HTTP_STATUS_BY_CODE`、`context`（trace / request）、`get_logger`、`Redactor` |
| `fireside_store` | `Database(path)`（`await migrate()`、`bind()`）、`SqlRepositories`、`transaction` / `transaction_scope`、全部仓储实现 |
| `fireside_llm` | `Gateway`、`UsageLedger`、`QuoteEstimator`、`ModelCatalog`、`ProviderSettingsService`、`llm_call_count`（ContextVar） |
| `fireside_mediagen` | `MediaGateway`、`MediaQuoteEstimator`、`MediaModelCatalog`、`MediaProviderSettingsService` |
| `fireside_media` | `UploadAsset` `GetAsset` `ListAssets` `OpenContent` `UpdateAssetMeta` `ArchiveAsset` `PurgeAsset` `Bind` `Unbind` `BindingsFor` `ResolveSlots` `StylePresetService` `ComposePrompt` `QuoteGeneration` `CreateGeneration` `RunGeneration` `CancelGeneration` `GcBlobs` `IntegrityCheck` |
| `fireside_world` | `WorldService`（增删改查 / fork）、`EntityService`、`FactService`（handwritten / revise / retract / knowledge）、`GraphQuery`、`FactsQuery(effective, as_seat 知晓过滤)` |
| `fireside_timeline` | `TimelineService`（`ensure_timeline` `branch_from` `redraft` `set_canon` `lineage` `timeline_view`） |
| `fireside_channel` | `ChannelService`（create / update / permissions / settings）、`SeatService`、`SubChannelService`、`ScreenQuery(visible_events / author_view_events)` |
| `fireside_rehearsal` | `OpenAct` `PatchAct` `DiscardAct` `Quote` `StartRun` `CancelRun` `HumanTurn` `SkipTurn` `Narrate` `GenerateSummary` `Redo` `CommitAct` `SuggestDirections` `Advance` `ActPreconditions` `ActDetailQuery` |
| `fireside_curation` | `Adopt` `Discard` `Resolve` `Pick` `Promote` `AnnotationService` `ConflictsQuery` |
| `fireside_insight` | `PreActReminders` `PostActReminders` `ReminderService(dismiss/use)` `Compare` `Diagnostics` `DeadFacts` `Fold` |
| `fireside_export` | `CreateExport` `ExportQuery` `RenderPreview` |
| `fireside_import` | `LoadModule` `ImportRulebook` `ImportScript` `ImportJobService(accept/reject)` |
| `fireside_access` | `ResolveView(principal, as_seat, channel_id)`、`InviteService`、`SessionService`、`MeQuery` |
| `fireside_samples` | `list_samples()`、`load(name) -> SampleBundle` |

### 3.2 提供

- HTTP 表面（`/api/v1/**`、`/`、`/assets/**`）与实时连接 `/api/v1/ws`。
- `TaskRunner` 与 `Broadcaster` 的 Python 接口，供 `fireside_cli`（`serve`、`demo`、`bench`）在同一进程内复用。
- `openapi_document(app) -> dict`（供 `fireside openapi export` 与 AC-SRV-06 扫描）。

## 4. 内部结构与算法

```
fireside_server/
├── app.py            create_app(settings) → FastAPI；lifespan：migrate 检查 → recover → 启动 Broadcaster/TaskRunner → 写出配置模板
├── settings.py       ServerSettings
├── container.py      Container：组合根（§4.1）
├── composition/      CreateChannelWithTimeline · InstallSample · OpenActWithReminders · CommitActAndRefresh(可选)
├── routers/          health.py worlds.py facts.py channels.py timeline.py acts.py subchannels.py curation.py
│                     insight.py transfer.py(导出/导入) media.py(素材/绑定/画风/生成) settings.py access.py tasks.py realtime.py static.py
├── dto/              models.py（pydantic v2）· mappers.py（实体→DTO，接收 ViewContext）· capabilities.py
├── problems.py       异常处理器；DomainError → Problem；未捕获异常 → E_INTERNAL
├── view_context.py   依赖：get_view(request, as_seat, channel_id) → ViewContext
├── auth.py           回环判定 / Bearer 校验 / guest session 解析
├── broadcaster.py    话题环形缓冲、可见性（allows）、订阅登记与补发
├── frame_mapping.py  领域事件 → 帧（FrameMapper）
├── realtime.py       WebSocket 连接：来源校验、认证、订阅、写任务
├── realtime_protocol.py  消息模型（并入 OpenAPI components）
├── authoring_replies.py  创作助手回复的后台任务与内存状态
├── tasks/            runner.py · registry.py · recovery.py
├── middleware/       trace.py · request_log.py · llm_calls.py · upload_limit.py（按路由前缀取 max_upload_mb 或 media_max_upload_mb）
├── openapi.py        operationId 规范、tags、links、导出
├── secrets_store.py  （薄封装，实际实现在 fireside_llm.ProviderSettingsService）
└── static/           前端构建产物（.gitignore）
```

### 4.1 组合根（`Container`）

构造顺序固定，便于测试替换任一层：

```
Container(settings, config, *, overrides={})
  clock = SystemClock()                      bus = InProcessEventBus()
  db = Database(home / "fireside.db"); await db.migrate(); db.bind(bus=bus, clock=clock)   # 事务提交后 publish 收集的事件
  repos = SqlRepositories(clock)           transaction = store.transaction_scope   # D-056：进程级仓储单例 + contextvar 会话
  gateway = llm.build_gateway(config.llm, repos=repos, transaction=transaction, clock=clock, secrets=secrets)   # 账本 / 缓存各开短写事务；写事务内调模型直接抛错
  media_gateway = mediagen.build_media_gateway(config.mediagen, repos=repos, transaction=transaction, ...)   # 同一 UsageRepository（INV-9）
  blobs = store.LocalFsBlobStore(home / "blobs")   probes = store.build_probes()
  store.bindings.install(c, repos)   # 仓储 Protocol → SqlRepositories 同名属性；Clock / EventCollector / TransactionScope（ADR-0005）
  c.bind(...)                        # 其余端口 → 实现（配置段、网关、探针、Agent、钩子），实现一律在绑定工厂里局部 import
  # Service 按需由容器构造：路由 `svc: XService = Depends(x_service)`，`async with write(c): await svc.use_case(...)`（只读用 read(c)）
  # RunExecutor / AdvanceExecutor 也是 Service（字段注入），分步开短写事务；模型调用在事务外
  runner = TaskRunner(settings.tasks, bus)   broadcaster = Broadcaster(settings.realtime, bus, services.channel.screen_query)
```

- `overrides`（`{类型: 实例}`）允许测试注入 `FrozenClock`、`TestProvider`、临时文件库（`Database(tmp_path / ...)`；异步多连接下不用内存库），在缺省绑定之后覆盖。
- 容器（`Container(fireside_ioc.ApplicationContainer)`，dependency-injector）挂在 `app.state.container`；路由用 `Depends(get_container)` 与 `fireside_server.deps` 里每个 Service 的依赖函数。引入 DI 框架的理由见 ADR-0005（与团队共享的 puzle IoC 形态一致；对 A11 的例外）。
- 领域包之间的依赖写成 Service 字段（如 `RunExecutor` 依赖 `CandidateRegisterService`、`HydrationService`、`AdjudicationService`），由容器注入，server 不替它们做中转逻辑。

### 4.2 组合用例（`composition/`）

| 用例 | 编排 | 为什么不在领域包 |
|---|---|---|
| `CreateChannelWithTimeline(cmd)` | 一个写事务（路由的 `write(c)` / `transaction_scope()`）：`channel.create`（含驱动席 `Seat(role=driver)`、席位、矩阵预设）→ `timeline.ensure_timeline(channel_id)`（含首条分支 tip=null）→ 返回 Channel | `channel` 与 `timeline` 同层互不依赖（`00-monorepo.md §2`）；"一部剧本必须有版本线"是产品级约束而非任一上下文的内部规则 |
| `InstallSample(name, fresh=False)` | `import.load_module(bundle.exchange)` → `CreateChannelWithTimeline(bundle.first_act.channel)` → `OpenActWithReminders(bundle.first_act.act)` → 记录 `sample_installs`；已安装且世界仍在 → 直接返回既有 id | 横跨 import / channel / timeline / rehearsal / insight |
| `OpenActWithReminders(cmd)` | 一个写事务：`rehearsal.OpenAct`（`timeline.open_draft` + `ActRecord`）→ `insight.PreActReminders(act)` → `ActDetail` | `rehearsal` 不依赖 `insight`（`04-architecture.md §3`），而契约要求 `POST /branches/{id}/acts` 一次返回提醒 |

组合用例是 `async def f(repos, ...)`，**只调用**各包应用用例（把同一个 `repos` 传下去），不直接操作仓储、不含条件分支以外的业务逻辑；自己不开事务，事务边界在路由的 `write(c)`（D-056）。测试用临时库验证调用顺序与事务边界（任一步失败整体回滚）。

### 4.3 请求管线与 `ViewContext`

```
trace 中间件（生成 trace_id / request_id，设 contextvar，回写 X-Trace-Id）
→ request_log（method、path、status、耗时；PUT /settings/providers 与 /invites/*/claim 的 body 不记录）
→ upload_limit（multipart > max_upload_mb → 413，code=E_VALIDATION，detail="upload too large"）
→ llm_calls（重置 llm_call_count=0；响应时 debug 或 FIRESIDE_MODEL=test 下写 X-LLM-Calls）
→ auth（§4.4）→ 路由 → get_view 依赖 → 用例 → DTO 映射（接收 ViewContext）→ problem 处理器
```

`get_view(request, as_seat: SeatId | None = Query(None), channel_id)`：
1. principal 来自 `auth`（owner 或 guest session）。
2. owner：`as_seat` 为空 → `is_author=True`；非空 → `access.ResolveView` 校验席位属于该 channel（否则 `E_NOT_FOUND`），`is_author=False`，`effective_seat_id=as_seat`，`effective_entity_id` 由席位解析。
3. guest：**忽略**请求中的 `as_seat`，强制绑定席位（AC-ACC-03）；请求的 channel 与绑定席位不匹配 → `E_VISIBILITY_DENIED`。
4. 所有读端点把 `view` 传入用例；用例内部用 `ScreenQuery.visible_events(seat)` 与 `FactsQuery(known_by=entity)`。DTO 映射器按 `view.is_author` 决定是否输出 `direction / summary / candidates / conflicts / reminders / annotations`（角色视图一律 `null / []`）。
5. 角色视图下的**写**端点白名单：`human-turn`、`sub-channels/{id}/messages`（成员）、`seats/{id}`（仅 `occupant` 从自己换回 Agent）；其余写操作 → `E_VISIBILITY_DENIED`。

### 4.4 鉴权

- `client_host ∈ {127.0.0.1, ::1}` 且无 `Authorization` → owner，免登录。
- 其他来源：`Authorization: Bearer <FIRESIDE_SERVER__TOKEN>` → owner；`Authorization: Bearer <guest session token>` → guest（`SessionService.resolve`）；两者都不匹配 → `401 E_AUTH_REQUIRED`。
- 启动期校验：`bind` 非回环且 `token is None` → 抛 `DomainError(E_VALIDATION, "FIRESIDE_SERVER__TOKEN required for non-loopback bind")`，进程退出码 1（AC-ACC-01）。
- CORS 中间件不加载；`Origin` 非同源的浏览器请求自然失败。

### 4.5 DTO 与 `capabilities`

- `dto/models.py`：每个契约资源一个 pydantic 模型（`WorldSummary` `Entity` `Fact` `ChannelSummary` `Seat` `TimelineView` `ActDetail` `Run` `SubChannel` `FactCandidate` `Conflict` `Reminder` `Comparison` `Diagnostics` `ExportJob` `ImportJob` `ModelSpec` `Quote` `UsageAggregate` `Problem` `TaskResource`）。`model_config = ConfigDict(extra="forbid")`，字段名与领域实体一致。
- `dto/capabilities.py`：`build(act) -> Capabilities`：调用 `ActPreconditions.check(act_id, intent)`（`intent ∈ {run, commit, redo}`）三次，`blockers = 去重后的错误码并集`，`can_x = not check(x)`。`ActPreconditions` 是 rehearsal 暴露的纯查询；`CommitAct.execute` 内部先 `check(commit)` 再执行，保证 AC-SRV-02。
- 分页：`Page[T] {items, next_cursor}`，游标用 kernel 的 `encode_cursor`。

### 4.6 problem+json

```python
@app.exception_handler(DomainError)
def on_domain_error(req, exc): status = HTTP_STATUS_BY_CODE[exc.code]; return JSONResponse(status, Problem(...).model_dump(), media_type="application/problem+json")
@app.exception_handler(RequestValidationError)  → 400 E_VALIDATION, errors=[{loc, msg}]
@app.exception_handler(Exception)               → 500 E_INTERNAL（detail 不含堆栈；日志含）
```

`details` 经 `Redactor` 过滤后放入 `Problem.detail`。`T-SRV-01`：枚举 `ErrorCode` 全部成员，构造 `DomainError` 抛出，断言状态码与 `04-errors.md` 表一致。

### 4.7 实时推送：`Broadcaster` 与 `Connection`

一个浏览器标签页一条 WebSocket（`/api/v1/ws`，D-067），多路复用剧本、世界与创作助手话题；契约见 `30-contracts/02-realtime.md`。广播器与传输无关，连接负责认证、订阅与发送。

```
Broadcaster                                    # broadcaster.py
  ring: dict[topic, RingBuffer(maxlen=500, ttl=600s)]
  subs: dict[topic, set[Subscription]]
  on_domain_event(evt): inbox.put(evt)        # EventBus 订阅；事务提交后被调用；单个工作任务按序映射
  worker: for spec in FrameMapper.map(evt):   # 一个领域事件可映射为 0..n 帧、0..n 个 topic
      emit(spec.topic, name, data, vis, reducer, durable=True)
  emit: frame.id = new_id("frm") if durable else ""；durable 才进 ring
        for sub in subs[topic] if allows(vis, sub.view): sub.sink.loop.call_soon_threadsafe(sub.sink.push, sub, frame)
  attach(sub, cursor) -> Backlog:             # 登记与取缓冲在同一把锁里：补发与实时帧不重复
      cursor 为空 → 无补发；cursor 在 ring → frames after；否则 resync(evicted | restarted)
  detach(sub)

Connection（一条 WebSocket）                   # realtime.py
  run: Origin 校验（同源或 allowed_origins，否则 4403）→ 第一条 auth（deps.authenticate，失败 4401）→ ready{boot_id}
  read loop: subscribe → 裁决视角（view_for）→ attach → subscribed、补发帧或 resync；authoring 话题另发 reply.snapshot
             unsubscribe → detach；authoring.send / authoring.cancel → ReplyRegistry
             每条消息处理完 close_current_session()（长连接不占数据库会话）
  write task: queue(maxsize=queue_max) → 按订阅视角 frame.render(view) → send；空闲 heartbeat_s 发 heartbeat
              队列满 → 清空并以 1013 关闭（客户端带游标重连）
```

创作助手回复（`authoring_replies.ReplyRegistry`）：`authoring.send` 经 `TaskRunner` 在后台跑 `prepare_reply → 写事务 save_reply`，与连接解耦；进度帧发到 `("authoring", session_id)`，`reply.answer` 不进缓冲（`durable=False`），其余进；回复状态在内存保留 `ring_ttl_s`，供订阅快照与 `GET /authoring/sessions/{id}` 的 `latest_reply` 重读；同一个 `reply_id` 只生成一次，同一段对话同时只跑一条。

块草稿（`block_drafts.BroadcastBlockDrafts`，D-070）：rehearsal 的 `BlockDraftSink` 绑到这里。模型正在写的每一块（演员的念头、台词、动作，旁白，幕前指令）以累计全文直接 `emit` 到 `("channel", channel_id)`，事件名 `block.draft`，`durable=False`（不进缓冲、没有 id），可见性 `Audience(LiveBlock.audience_seat_ids)`——与这一块落库后的事件相同。同一块两帧至少隔 `realtime.draft_interval_s`（缺省 0.06 秒），没变的全文不再发，压着的那段由定时器补发；`end(unit_id)` 立即发出这一组每块的最后一段。它不经领域事件与映射队列，但 `end` 在写事务之前，所以同一组的草稿总排在它的 `event.appended` 之前。

领域事件 → 帧 → 可见性（与 `02-realtime.md` 逐行对应）：

| 领域事件 | 事件名 | topic | VisibilityRule / 裁剪 |
|---|---|---|---|
| ActOpened / SummaryReady / CandidateDecided / ConflictResolved / BranchCreated / ReminderRaised | `act.opened` … `reminder.raised` | channel | `AuthorOnly` |
| ActCommitted / ActDiscarded / CanonChanged / SeatChanged | 对应名 | channel | `Everyone` |
| RunStarted | `run.started` | channel | `Everyone`；角色视图 `reducer` 删除 `plan` |
| RunProgressed / RunSucceeded / RunFailed / RunCancelled | `run.progress` 等 | channel | `Everyone` |
| RunAwaitingHuman | `run.awaiting_human` | channel | `SeatOrAuthor(seat_id)` |
| EventAppended | `event.appended` | channel | `Audience(event.audience_seat_ids)` |
| SubChannelOpened | `subchannel.opened` | channel | `MembersOrAuthor(member_seat_ids)` |
| SubChannelClosed | `subchannel.closed` | channel | 两段：`sub_channel` 按 `MembersOrAuthor`，`summary_event` 按 `Audience`；非成员收到 `{sub_channel: null, summary_event}` |
| FactCreated / FactTerminated | `fact.created` / `fact.terminated` | channel（有 channel 上下文时）+ world | `Knowledge(fact.knowledge)`：作者全收；角色视图仅 `scope=common` 或 `effective_entity_id ∈ known_by` |
| UsageRecorded | `usage.updated` | channel | `AuthorOnly`；`coalesce.py` 按 channel 合并 ≤ 1 帧/秒，payload 为三级聚合 |
| ExportReady | `export.ready` | script→channel，module→world | `AuthorOnly` |
| ImportProgressed | `import.progress` | world | `AuthorOnly` |
| VoiceLinesChanged | `voice.changed` | channel | `Audience`（各记录受众的并集）；角色视图 `reducer` 只留自己在受众里的记录 id |
| （回复后台任务直接发） | `reply.status` / `reply.answer` / `reply.complete` / `reply.error` | authoring | `AuthorOnly` |
| （模型写稿纸块时直接发） | `block.draft` | channel | `Audience(LiveBlock.audience_seat_ids)`；不进缓冲 |

`filters.allows(rule, view)`：`Everyone→True`；`AuthorOnly→view.is_author`；`Audience(s)→view.is_author or view.effective_seat_id in s`；`SeatOrAuthor(x)→view.is_author or view.effective_seat_id == x`；`MembersOrAuthor(s)→同 Audience`；`Knowledge(k)→view.is_author or k.scope==common or view.effective_entity_id in k.known_by`。**这是 INV-1 在推送侧的唯一判定点**，单元测试穷举 6 规则 × 3 视图（T-SRV-05）。

### 4.8 `TaskRunner`

```
TaskRunner(settings, bus)
  registry: dict[task_id, TaskHandle]; locks: dict[lock_key, asyncio.Lock]
  submit(kind, lock_key, coro_factory, on_failure, ref_id) -> TaskHandle:
      if lock_key and locks[lock_key].locked(): raise PreconditionFailed(E_RUN_ACTIVE)   # 进程内第二道闸；第一道在 rehearsal 用例（查库）
      handle = TaskHandle(queued); task = asyncio.create_task(_wrap(handle, ...)); copy contextvars(trace_id)
  _wrap: async with lock: status=running; await coro_factory(handle)
         except CancelledError: await on_failure(E_CANCELLED)   # 用例回滚（删 [first_seq,last_seq] 事件、标 cancelled）
         except Exception as e: await on_failure(E_INTERNAL 或 e.code); status=failed
  cancel(task_id): task.cancel()   # 幂等；已结束返回当前状态
  shutdown(grace_s): cancel 全部 → 等待 ≤ grace → 用例把 run 标为 failed(E_INTERRUPTED)（与崩溃恢复同终态）
```

- 进度不是 runner 的职责：用例在每回合事务内 `collect(RunProgressed)`，经 Bus → Broadcaster。
- 长任务端点的统一形态：`POST` → 用例创建持久资源（Run / ExportJob / ImportJob）并 `submit` → `202` 返回该资源；`summary / advance / fold` 无独立持久资源 → 返回 `TaskResource`（`task_id = handle.task_id`）。
- 启动：`lifespan` 先 `store.recover_interrupted(now)`（把 `running | awaiting_human` 的 run 回滚并标 `failed(E_INTERRUPTED)`，`rendering` 导出与 `parsing` 导入标 `failed`），再接受请求（AC-STO-06）。

### 4.9 静态托管与深链

- `/assets/**` → `StaticFiles(static_dir/assets, max-age=1y, immutable)`；`/` 与所有**非** `/api/` 前缀且无扩展名的 GET → `index.html`（`Cache-Control: no-cache`）。
- `/api/**` 未匹配 → `404 E_NOT_FOUND`（problem+json），永不回退到 index（AC-SRV-04）。
- 素材内容**不**走 `/assets/**`（那是前端构建产物）：`GET /api/v1/media/{id}/content` 经用例做可见性裁决后，`local_path` 存在 → `FileResponse`（支持 `Range`，音频拖动需要）；否则流式转发。响应头：`Content-Type` 来自库、`ETag = "<sha256>"`、`Cache-Control: private, max-age=31536000, immutable`（内容寻址，id 不变则内容不变）、`Content-Disposition: inline`。`?variant=thumb|medium` 走派生。浏览器带 `Authorization` 的场景由前端以 `fetch` + object URL 取图（`20-frontend/02 §2.5`），服务端不发签名 URL。
- `static_dir` 可通过 `server.static_dir` / `FIRESIDE_SERVER__STATIC_DIR` 指向 `frontend/packages/web/dist`；`scripts/build_release.sh` 已把前端构建嵌入发行版 `fireside-server/static/`。未经构建的 checkout 中 `static_dir` 不存在时→ `/` 返回一页纯文本说明（"前端由 Vite 独立运行：pnpm dev"），`doctor` 报 `static_assets: false`。

### 4.10 设置端点

| 端点 | 实现 |
|---|---|
| `GET /settings/providers` | 合并 `llm.ProviderSettingsService.get_masked()` 与 `mediagen.MediaProviderSettingsService.get_masked()`：同名提供方（如 `openai`）合并为一条，`kinds: ["text","media"]`；`key_masked`、`has_key`、`availability` |
| `PUT /settings/providers` | 按 `kinds` 分发给两个服务；密钥写 `secrets.yaml`（0600）；端点按文本/媒体类型原子写 `provider-settings.yaml`，重启恢复；环境/显式覆盖优先；响应再走 `get_masked()`；请求体不进日志 |
| `POST /settings/providers/{name}/test` | 先 llm 后 mediagen，各自 `test(name)`；返回 `{ok, latency_ms, detail, kinds_tested}`；都不可达 → `503 E_PROVIDER_UNAVAILABLE` |
| `GET / PUT /settings/model-defaults` | 缺省模型三槽位（llm 校验模型 id 认得出）；启动时从 settings 表恢复 |
| `GET /settings/model-catalog`、`POST /settings/model-catalog/refresh` | `ModelCatalog.models_dev_status()` / `refresh_models_dev()`：文字模型资料的来历（随版本快照 / 手动更新的缓存、取得时间）；刷新失败 → `503 E_PROVIDER_UNAVAILABLE`，目录不变（02-llm.md §4.2） |
| `GET /agent-templates`、`PUT / DELETE /agent-templates/{role}` | 全局角色模板（agents 用例；20-agents.md §6） |
| `GET / PUT /settings/media-routing` | `MediaRoutingPolicy` 读写（mediagen 校验 purpose→model 存在且模态匹配）|
| `GET /media/models` | `MediaModelCatalog.list()` + 可用性 |
| `GET / PUT /settings/preferences` | `preferences` 表（theme、avatar_ref、currency、fx_rate、language、display_name）；Q-016 汇率手工 |
| `GET /settings/policy` | 只读：`import.allow_pdf`、`parallel_limit`、`quote_before_run`、`trpg_enabled` |

### 4.11 OpenAPI

- `tags` = 13 节：`health worlds facts channels timeline acts subchannels curation insight transfer media settings access`（`samples` 归 `health`，`tasks` 归 `acts`）。
- `operationId = f"{tag}_{action}"`，action 用固定动词：`list get create update delete` + 语义动词（`commit redo quote run cancel human_turn skip_turn narrate summarize suggest advance redraft branch canon screen stream pick promote revise retract adopt discard resolve dismiss use compare diagnostics download preview accept reject test install claim upload content bind unbind generate draft gc`）。例：`acts_commit`、`channels_screen`、`facts_promote`。改名即前端生成物 diff 失败（D-016）。
- OpenAPI `links`：`channels_create → timeline_get`、`acts_create → acts_get`、`acts_run → runs_get`、`exports_create → exports_get`，供 schemathesis 状态化测试。
- `fireside openapi export` 调 `openapi_document(app)`；`T-SRV-06` 递归扫描 `components.schemas.*.properties` 键名，正则 `/score|rating|grade|rank|quality/i` 命中即失败（AC-SRV-06）。

## 5. 关键流程

### 5.1 带视角的读请求

```mermaid
sequenceDiagram
  autonumber
  participant B as 浏览器
  participant MW as 中间件链
  participant V as get_view
  participant AC as access.ResolveView
  participant R as routers.channels.screen
  participant Q as channel.ScreenQuery
  participant D as dto.mappers
  B->>MW: GET /channels/c1/screen?branch=b1&as_seat=seat_z
  MW->>MW: trace_id · llm_call_count=0 · auth(loopback→owner)
  MW->>V: as_seat=seat_z, channel_id=c1
  V->>AC: resolve(owner, seat_z, c1)
  AC-->>V: ViewContext(is_author=false, seat_z, ent_zhang)
  V-->>R: view
  R->>Q: visible_events(seat_z, lineage(tip(b1)))
  Q-->>R: events（受众含 seat_z）
  R->>D: to_screen_dto(events, view)
  D-->>B: 200 {acts:[{act(裁剪 direction), events}]}  X-LLM-Calls: 0
```

### 5.2 实时订阅、过滤与补发

```mermaid
sequenceDiagram
  autonumber
  participant B as 浏览器
  participant C as realtime.Connection
  participant BR as Broadcaster
  participant Bus as InProcessEventBus
  participant UC as 用例(事务内 collect)
  B->>C: WebSocket /api/v1/ws（Origin 同源）
  B->>C: {type: auth, token}
  C-->>B: {type: ready, boot_id}
  B->>C: {type: subscribe, sub: s1, topic: channel c1, as_seat: seat_z, cursor: frm_01H…}
  C->>BR: view_for → attach(sub, cursor)
  C-->>B: subscribed · 补发 ring.after(cursor) 中 allows(view) 的帧（游标不在缓冲 → resync）
  UC->>Bus: publish([EventAppended(audience={seat_z,seat_w,driver})])  ← 最外层事务提交后
  Bus->>BR: on_domain_event → FrameMapper
  BR->>BR: Audience(...) ; allows(view)=true → sink.push
  C-->>B: {type: event, sub: s1, id: frm_…, event: event.appended, data: {...}}
  UC->>Bus: publish([SummaryReady])
  BR->>BR: AuthorOnly ; allows(view)=false → 不推
  Note over C,B: 20s 无消息 → heartbeat；客户端 45s 没收到任何消息即重连
```

### 5.3 长任务生命周期（开跑 → 取消 / 崩溃）

```mermaid
stateDiagram-v2
  direction LR
  [*] --> queued: POST /acts/{id}/runs → rehearsal.StartRun 建 Run(queued) → runner.submit(lock_key=branch:b1)
  queued --> running: 获得分支锁
  running --> cancelled: POST /runs/{id}/cancel → task.cancel() → on_failure(E_CANCELLED) 回滚事件区间
  running --> failed: 用例异常 → on_failure(code) 回滚
  running --> succeeded: 总结就绪
  running --> failed_interrupted: 进程崩溃/关停 → 下次启动 recover_interrupted → failed(E_INTERRUPTED)
```

### 5.4 建剧本（组合用例）

```mermaid
sequenceDiagram
  autonumber
  participant R as routers.channels
  participant C as composition.CreateChannelWithTimeline
  participant U as transaction_scope()
  participant CH as channel 用例
  participant TL as timeline 用例
  R->>U: async with write(c) as repos（BEGIN IMMEDIATE）
  R->>C: await create_channel_with_timeline(repos, cmd)
  C->>CH: create(world_id, title, preset, seats)  → Channel + 驱动席 + 席位 + 矩阵
  C->>TL: ensure_timeline(channel_id)            → Timeline(canon=首条分支) + Branch(tip=null)
  C-->>R: Channel
  R->>U: 块结束 → COMMIT → publish([ChannelCreated?, BranchCreated])
```

（`ChannelCreated` 是进程内领域通知，已列入 `05-cross-cutting.md §4`；对外事件清单以 `30-contracts/02-realtime.md` 为准。）

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 提供方在 run 中途不可达 | 用例抛 `ProviderError` → runner `on_failure` 回滚 → `run.failed{error: E_PROVIDER_UNAVAILABLE}`；HTTP 层不涉及（任务已 202） |
| 同分支重复开跑 | 用例查库 `E_RUN_ACTIVE`（第一道）；竟态下 runner 锁再拦一次（第二道）；两者返回同一错误码 |
| SQLite `database is locked` 超过 `busy_timeout` | 抛 `E_INTERNAL`（503 不合适：不是提供方问题）；日志记 `trace_id`；`store` 负责 `BEGIN IMMEDIATE` 与 busy_timeout，server 不重试 |
| 慢的实时连接 | 待发消息超过 `queue_max` 即以 1013 关闭；客户端带各订阅的游标重连补发 |
| 订阅游标已被环形缓冲淘汰或服务已重启 | 订阅确认后发送 `resync {reason: evicted \| restarted}`（`02-realtime.md`），前端据此整体失效并重拉 |
| 上传超限 / 类型不在白名单 | 413 / 400，`code=E_VALIDATION`；PDF 在策略关闭时由 import 用例抛 `E_IMPORT_POLICY`（403） |
| `as_seat` 不属于该 channel | `E_NOT_FOUND`（不泄露席位存在性）；guest 的越权读 → `E_VISIBILITY_DENIED` |
| 角色视图调用作者专属写端点 | `E_VISIBILITY_DENIED` |
| 非回环绑定且无 token | 启动即失败，退出码 1 |
| 静态资源缺失 | `/` 返回说明页；API 正常 |
| 优雅关停时有活动 run | `shutdown(grace)` 取消 → run `failed(E_INTERRUPTED)` 并回滚；与崩溃恢复同终态 |
| 时钟回拨 | ULID 单调性由 kernel `new_id` 保证；server 不依赖墙钟排序 |
| **与契约的对应** | (a) `summary / advance / fold` 返回 `202 {task_id}`，`routers/tasks.py` 提供 `GET /tasks/{id}` 与 `POST /tasks/{id}/cancel`（`01-rest-api.md §1`）；(b) 安装示例已安装时返回 `200` + 既有 id，`?fresh=true` 另装一份并 `201`（同 §1）；(c) 环形缓冲淘汰或重启后推送 `stream.resync`（`02-sse-events.md`）；(d) 契约后补的端点由对应 router 承接：`POST /acts/{id}/requests`（channel router）、`POST /imports/{id}/resume`（import router）、`POST /branches/{id}/advance?dry_run`（rehearsal router，返回 `Quote`）、`GET /worlds/{id}/stream`（world router，复用 Broadcaster）|

## 7. 验收与测试

守护：INV-1（V-1c）、INV-6（恢复入口）、INV-8（V-8b）、INV-9（日志脱敏）。对应验收：AC-SRV-01–06、AC-ACC-01/02（server 侧）、AC-STO-06（入口）、AC-LLM-07（端点掩码）。

| 测试 | 类型 | 内容 |
|---|---|---|
| T-SRV-01 | U | 全部 `ErrorCode` → problem+json 状态码与 `04-errors.md` 一致；`detail` 经脱敏 |
| T-SRV-02 | U | `Capabilities.build` 与 `CommitAct/StartRun/Redo` 抛出的首个错误码一致（对 6 种前置失败构造）（AC-SRV-02） |
| T-SRV-03 | I | `get_view`：owner 无 as_seat → author；owner+as_seat → 角色；guest 忽略 as_seat；as_seat 非本 channel → 404 |
| T-SRV-04 | I | 角色视图 `GET /acts/{id}`：`direction/summary/candidates/conflicts/reminders` 为空；`GET /channels/{id}/screen?as_seat` 只含受众事件（AC-ACC-02） |
| T-SRV-05 | U | `filters.allows` 6 规则 × {author, 成员席位, 非成员席位} 穷举 |
| T-SRV-06 | S | OpenAPI 字段名扫描（AC-SRV-06） |
| T-SRV-07 | I | 实时连接：断开后带游标重新订阅，收到缺失帧且顺序正确；未知游标回 `resync`；`as_seat` 订阅不收私聊与作者专属帧；跨站来源 4403、错误口令 4401（AC-SRV-03，`test_realtime.py`） |
| T-SRV-08 | I | 队列满触发断开；重连后可恢复 |
| T-SRV-09 | I | `usage.updated` 1 秒内 10 次账本写入合并为 ≤ 1 帧 |
| T-SRV-10 | I | 长任务：`POST runs` 202；`cancel` 后 run `cancelled` 且事件已回滚；`GET /tasks/{id}` 对 summary 任务返回状态（AC-SRV-05） |
| T-SRV-11 | I | 启动恢复：库中预置 `running` run → `create_app` 后为 `failed(E_INTERRUPTED)`（AC-STO-06 的入口部分） |
| T-SRV-12 | I | 组合用例：`CreateChannelWithTimeline` 在 timeline 步骤注入异常 → channel 也未落库（同一写事务） |
| T-SRV-13 | I | `InstallSample` 两次 → 第二次 200 且 id 相同；`fresh=true` → 新 id |
| T-SRV-14 | E | `/` 返回 index；`/some/deep/route` 返回 index；`/api/v1/nope` 返回 404 problem（AC-SRV-04） |
| T-SRV-15 | I | 非回环 bind 无 token → `create_app` 抛错；有 token 时无 Bearer → 401（AC-ACC-01） |
| T-SRV-16 | I | `PUT /settings/providers` 后 GET 为掩码；请求日志中不含 key 明文（AC-LLM-07） |
| T-SRV-17 | C | schemathesis 全端点无 5xx、响应符合 schema（AC-SRV-01） |
| T-SRV-18 | I | `GET /channels/{id}/compare` 响应头 `X-LLM-Calls: 0`（配合 AC-INS-03） |
| T-SRV-19 | U | `operationId` 集合与 `openapi.py` 规范正则匹配；无重复 |
| T-SRV-20 | I | 模型写稿纸块时收到 `block.draft`：幕前指令、念头、台词各自累计全文逐帧变长、没有续传 id，同一块落库的事件随后到达且内容一致；同一块按 `draft_interval_s` 节流、没变不发、`end` 立即发出这一组最后一段、受众即 `LiveBlock.audience_seat_ids`（D-070，`test_realtime.py`）；每块草稿的受众与它落库后的事件相同，念头只给本席位（`fireside-rehearsal/tests/test_rehearsal.py`） |

## 本地基础设施与作品的当前装配

Container 在迁移和素材临时目录清理之前取得规范化数据库路径旁的 `DatabaseProcessLock`；启动失败与关闭均释放。相同数据库即使使用不同 home 或路径别名，也只能有一个 serve / restore 持有锁。SQLite 的独立只读备份仍可在线执行。

作品 REST 使用 `PublicationService`，独立 `PublicationArtifactStore` 指向 `home/publications`；`SnapshotWorkInstaller` 复用模组导入、重建历史事件/受众/设定与素材映射，并创建独立版本线的下一幕草稿。新草稿有可编辑的空指令且没有预先总结。全部作品端点要求作者视角，公开阅读与完整取用资料分开；详情见[本地作品契约](../30-contracts/05-publications.md)。

角色收到素材推送前，mapper 按对应世界的剧本、分支血统、已知设定和素材可见性计算；不可见素材不通知，绑定变更只携带该角色有权看到的旧/新绑定 id，内容不含秘密知晓范围。作者仍可接收完整素材状态事件。
