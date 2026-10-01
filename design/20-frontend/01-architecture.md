# 01 · Web 应用架构

`@fireside/web` 的内部分层、状态归属、路由、数据流与工程基线。包边界见 `00-monorepo.md`；界面对象的逐页设计见 `05-screens.md`；视图切换见 `06-view-mode.md`。

## 1. 职责与边界

| 负责 | 不负责（归谁） |
|---|---|
| 页面组合、路由、导航守卫 | 视觉基元与令牌（`@fireside/ui`）|
| 用户意图（feature）与服务端状态的绑定 | HTTP / SSE 细节（`@fireside/api-client`）|
| 界面状态（浮层、向导、主题、视图模式）| 领域纯函数与术语（`@fireside/domain`）|
| i18n 资源装载、错误码到文案的映射 | 可见性判定——**前端只隐藏，不过滤**（原则 A9、D-015、INV-1）|
| 长列表虚拟化、乐观更新、加载骨架 | 任何"评分 / 判断"类展示（INV-8）|

## 2. 模型：三类状态及归属

| 类别 | 载体 | 内容 | 持久化 |
|---|---|---|---|
| **服务端状态** | TanStack Query | 一切来自 API 的数据；SSE 事件只做补丁或失效 | 内存（刷新即重拉）|
| **界面状态** | Zustand（两个 store）| `viewModeByChannel`；主题、侧栏折叠、稿纸跟随；打开的浮层与向导步骤；流连接状态 | `viewModeByChannel` → `sessionStorage`；主题 / 侧栏 / 跟随 → `localStorage` 并同步 `PUT /settings/preferences`；浮层等不持久 |
| **URL 状态** | React Router search params | `branch`、`act`（聚焦幕）、对照 `a` / `b`、`tab` / `section`、`kind` | 地址栏（可分享、可回退）|

### 2.1 查询键工厂（D-032）

**规则**：服务端响应随 `as_seat` 变化的查询，键中必须含 `asSeat` 维度；只在作者视图使用的查询由 `canSee` 门控、不在角色视图下发起。

```ts
export type AsSeat = SeatId | 'author';

export const qk = {
  worlds:       () => ['worlds'] as const,
  world:        (id: WorldId) => ['world', id] as const,
  entities:     (worldId: WorldId) => ['entities', worldId] as const,
  graph:        (worldId: WorldId, branchId: BranchId | null) => ['graph', worldId, branchId ?? 'none'] as const,
  facts:        (worldId: WorldId, branchId: BranchId | null, asSeat: AsSeat) => ['facts', worldId, branchId ?? 'none', asSeat] as const,
  channels:     (worldId?: WorldId) => ['channels', worldId ?? 'all'] as const,
  channel:      (id: ChannelId) => ['channel', id] as const,
  seats:        (channelId: ChannelId) => ['seats', channelId] as const,
  permissions:  (channelId: ChannelId) => ['permissions', channelId] as const,
  timeline:     (channelId: ChannelId) => ['timeline', channelId] as const,            // 作者专用
  screen:       (channelId: ChannelId, branchId: BranchId, asSeat: AsSeat) => ['screen', channelId, branchId, asSeat] as const,
  act:          (actId: ActId, asSeat: AsSeat) => ['act', actId, asSeat] as const,
  candidates:   (actId: ActId) => ['candidates', actId] as const,                       // 作者专用
  conflicts:    (channelId: ChannelId) => ['conflicts', channelId] as const,             // 作者专用
  reminders:    (actId: ActId) => ['reminders', actId] as const,                         // 作者专用
  annotations:  (channelId: ChannelId) => ['annotations', channelId] as const,           // 作者专用
  subChannel:   (id: SubChannelId, asSeat: AsSeat) => ['subChannel', id, asSeat] as const,
  compare:      (channelId: ChannelId, a: BranchId, b: BranchId) => ['compare', channelId, a, b] as const,
  diagnostics:  (channelId: ChannelId, branchId: BranchId) => ['diagnostics', channelId, branchId] as const,
  usage:        (scope: { channelId?: ChannelId; branchId?: BranchId; actId?: ActId; period?: string }) =>
                  ['usage', scope.channelId ?? '', scope.branchId ?? '', scope.actId ?? '', scope.period ?? ''] as const,
  models:       () => ['models'] as const,
  settings:     (section: 'providers' | 'routing' | 'preferences' | 'policy') => ['settings', section] as const,
  me:           () => ['me'] as const,
  samples:      () => ['samples'] as const,
  exportJob:    (id: ExportJobId) => ['export', id] as const,
  importJob:    (id: ImportJobId) => ['import', id] as const,
} satisfies Record<string, (...a: never[]) => readonly unknown[]>;
```

视图切换时对整个 `QueryClient` 执行 `cancelQueries()` + `clear()`（见 `06-view-mode.md §4.1`），因此"作者专用"键即便残留也不会在角色视图下被读到。

### 2.2 界面 store

```ts
// sessionStorage：每个标签页独立，避免另一标签页的作者视图被带偏
interface ViewStore {
  viewModeByChannel: Record<ChannelId, ViewMode>;
  enterSeat(channelId: ChannelId, seat: { seatId: SeatId; entityId: EntityId; displayName: string }): void;
  exitSeat(channelId: ChannelId): void;
  lockAsGuest(channelId: ChannelId, seat: ...): void;   // P2
}
// localStorage + 服务端偏好
interface UiStore {
  theme: 'system' | 'desk-dark' | 'desk-light';
  sidebarCollapsed: boolean;
  follow: boolean;                       // 稿纸自动跟随最新
  overlays: { summaryActId?: ActId; seatPopover?: SeatId; nodePopover?: ActId; wizard?: { step: 1 | 2 | 3; worldId?: WorldId; preset?: 'screenwriter' | 'trpg' } };
  stream: { status: 'idle' | 'connecting' | 'open' | 'reconnecting' | 'closed'; lastHeartbeatAt?: number };
}
```

`overlays` 与 `stream` 通过 `partialize` 排除在持久化之外。

## 3. 端口

### 3.1 依赖

| 来自 | 使用 |
|---|---|
| `@fireside/api-client` | `createClient`、`subscribe`、`subscribeWorld`、`ApiError`、`isApiError`、`pollTask`、生成类型 |
| `@fireside/domain` | `terms`、`canSee`、`layoutTrackGraph`、`lineagePath`、`insertEventIntoScreen`、`buildScreenBlocks`、`formatMoney`、`formatQuote`、`looksLikeDialogue`、`actDepthLabel` |
| `@fireside/ui` | `ThemeProvider`、组件库、稿纸排版组件 |
| 第三方 | `react-router`、`@tanstack/react-query`、`@tanstack/react-virtual`、`zustand`、`i18next` / `react-i18next` |

### 3.2 提供

| 导出 | 消费者 |
|---|---|
| `main.tsx` 挂载的应用 | 浏览器、`@fireside/desktop`（P2）|
| `data-testid` 约定与 `window.__fireside.testHooks`（仅 test 构建）| `@fireside/e2e` |

### 3.3 Providers 栈（外 → 内）

```tsx
<AppErrorBoundary>
  <I18nProvider>                       {/* zh-CN 资源 + term 命名空间（来自 @fireside/domain）*/}
    <ThemeProvider theme={uiStore.theme}>   {/* @fireside/ui：注入令牌与材质层（纸 / 桌）*/}
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />  {/* 路由树内：ChannelLayout → ClientProvider → StreamProvider → RoleGuard */}
        <ToastHost />
      </QueryClientProvider>
    </ThemeProvider>
  </I18nProvider>
</AppErrorBoundary>
```

`ClientProvider` 必须位于路由之内：它从当前路由取 `channelId`，再从 `ViewStore` 取该剧本的 `viewMode`，据此 `useMemo` 出带 `asSeat` 的客户端实例（`viewMode` 与客户端在同一次渲染中一起变化，不存在"新视图旧客户端"的帧）。

## 4. 内部结构与算法

### 4.1 FSD 六层

| 层 | 允许 | 禁止 | 例 |
|---|---|---|---|
| `app/` | 入口、Providers、全局布局、路由表、i18n 初始化、错误边界 | 业务逻辑 | `app/router.tsx` `app/providers/*` |
| `pages/` | 路由级组合，只做布局与把 widgets 拼起来 | 直接调 API；持有业务状态 | `pages/stage/StagePage.tsx` |
| `widgets/` | 跨特性的组合块 | 被 features 引用 | `TopBar` `SeatTray` `DriverTray` `ScriptPaper` `TrackGraph` `SummaryOverlay` `ViewBanner` `HandTray` |
| `features/` | 一个用户意图：mutation + 触发它的 UI | 互相 import；渲染整页 | `run-act` `commit-act` `take-seat` `decide-candidate` `resolve-conflict` `pick-fact` `promote-fact` `create-branch` `redraft` `set-canon` `compare-branches` `open-private` `close-private` `human-turn` `switch-view` `export-projection` `load-module` `import-rulebook` `manage-keys` `dismiss-reminder` |
| `entities/` | 领域对象的查询钩子与最小展示件 | mutation；跨实体编排 | `entities/act/{api.ts, useAct.ts, ActHeader.tsx}` `entities/event/EventLine.tsx` `entities/seat/SeatCard.tsx` |
| `shared/` | 客户端实例与查询键、hooks、格式化、i18n 资源、常量 | 任何领域知识 | `shared/api/{client.tsx, qk.ts, realtime/}` `shared/i18n/*` |

eslint 规则形态（`eslint-plugin-boundaries`）：

```js
settings: { 'boundaries/elements': [
  { type: 'app', pattern: 'src/app/**' }, { type: 'pages', pattern: 'src/pages/*' },
  { type: 'widgets', pattern: 'src/widgets/*' }, { type: 'features', pattern: 'src/features/*' },
  { type: 'entities', pattern: 'src/entities/*' }, { type: 'shared', pattern: 'src/shared/**' } ] },
rules: { 'boundaries/element-types': ['error', { default: 'disallow', rules: [
  { from: 'app',      allow: ['pages', 'widgets', 'features', 'entities', 'shared'] },
  { from: 'pages',    allow: ['widgets', 'features', 'entities', 'shared'] },
  { from: 'widgets',  allow: ['features', 'entities', 'shared'] },
  { from: 'features', allow: ['entities', 'shared'] },
  { from: 'entities', allow: ['shared'] },
  { from: 'shared',   allow: ['shared'] } ] }],
  'boundaries/no-private': 'error' }   // 只允许通过切片的 index.ts 公开导出
```

### 4.2 路由表

| 路径 | 页 | 参数 | 角色视图 |
|---|---|---|---|
| `/` | 书房 `StudyPage` | — | 允许 |
| `/new` | 新故事向导（覆盖在书房上的浮层路由）| `?world=` 预选世界 | 允许 |
| `/worlds/:worldId` | 世界 `WorldPage`（世界层：全部人物 / 设定 / 关系图）| `?tab=entities\|facts\|graph` | 允许（仅公共设定）|
| `/channels/:channelId` | 舞台 `StagePage` | `?branch=`（缺省正传）`?act=`（聚焦幕，缺省该线草稿或 tip）| 允许 |
| `/channels/:channelId/lines` | 平行线 `LinesPage` | `?focus=actId` | **重定向到舞台** |
| `/channels/:channelId/compare` | 对照 `ComparePage` | `?a=&b=`（缺省 a=正传、b=最近有草稿的另一条）| 重定向 |
| `/channels/:channelId/world` | 当前线的世界页（生效设定；角色视图下呈现为"我所知"）| `?branch=` | 允许 |
| `/channels/:channelId/insights` | 诊断 `InsightsPage` | `?branch=` | 重定向 |
| `/channels/:channelId/export` | 导出 `ExportPage` | `?kind=script\|module&branch=` | 重定向 |
| `/channels/:channelId/settings` | 剧本设置 `ChannelSettingsPage` | `?section=mode\|seats\|cost\|exits` | 重定向 |
| `/settings` | 全局设置 `GlobalSettingsPage` | `?section=keys\|models\|appearance\|profile` | 允许（拥有者）|
| `/import` | 导入 `ImportPage` | `?kind=module\|rulebook&world=` | 允许 |
| `/theatre/:channelId` | 剧场 `TheatrePage`（P2）| — | 客人唯一入口 |
| `/invite/:token` | 领取邀请（P2）| — | — |
| `*` | 未找到 | — | — |

`channels/:channelId/*` 共用 `ChannelLayout`：负责取 `channel` / `seats` / `timeline`（作者）并挂 `StreamProvider`；`?branch` 无效时回退正传并修正 URL。

### 4.3 数据流

```mermaid
flowchart LR
  U[用户动作] --> F[feature · useMutation]
  F -->|client.POST/PATCH| API[server]
  API -->|200/202| F
  F -->|小决策：乐观补丁| QC[(QueryClient)]
  API -->|SSE| B[realtime binder]
  B -->|setQueryData 补丁 / invalidateQueries| QC
  QC --> R[组件重渲染]
```

- **写路径**：feature 的 mutation 只负责发请求与错误提示；权威状态经 SSE 回流。对 `202` 长任务，不轮询——等 `run.*` / `summary.ready` / `export.ready`；仅当流状态为 `closed` 时降级为 `pollTask`。
- **读路径**：`entities/*/api.ts` 定义 `queryOptions`（键来自 `qk`，`queryFn` 用 `useClient()` 的实例）；页面通过 `useSuspenseQuery` 或 `useQuery` 消费。

### 4.4 乐观更新政策

| 操作 | 乐观 | 回滚方式 |
|---|---|---|
| 提醒 知道了 / 这幕用它、候选 采纳 / 只留这次、冲突 哪个作数、分支改名 / 标弃稿、批注收线、主题 / 跟随 | **是** | `onMutate` 快照，`onError` 恢复，`onSettled` 失效相关键 |
| 开跑、总结、定稿、重推、分线、回到这里换一条路、捡回正传、收进世界、定正传、换席位占据者、导出、导入、换钥匙 | **否** | 按钮进入 pending；成功后等 SSE 或直接失效 |

原因：后者要么是长任务，要么改变树 / 真值，乐观状态与服务端前置条件（`E_TIP_MOVED` 等）冲突时难以解释。

### 4.5 错误处理

| 来源 | 处理 |
|---|---|
| `ApiError.code` | `t('error.<code>')`；全部 `04-errors.md` 的码在 `shared/i18n/zh-CN/errors.json` 中有条目（测试 T-FE-ARCH-04 校验覆盖）|
| 409 前置条件类 | **先于请求**：读 `ActDetail.capabilities.blockers` 灰置按钮并给 tooltip；请求仍失败时 toast 同一文案 |
| `E_PROVIDER_UNAVAILABLE` / `E_PROVIDER_REJECTED` | toast 带动作"去设置钥匙"→ `/settings?section=keys` |
| `E_VISIBILITY_DENIED`（角色视图下可选面板）| 静默隐藏该面板 |
| `E_NOT_FOUND`（路由级）| 未找到页 |
| `C_NETWORK` / `C_TIMEOUT`（客户端本地码）| 顶栏离线条；查询按默认重试 |
| 401 `E_AUTH_REQUIRED` | 全局拦截 → 令牌输入 |

错误文案不得含技术词（`06-glossary.md §7`），如 `E_TIP_MOVED` → "这一幕所在的平行线已经往前走了，请回到最新一幕"。

### 4.6 加载与骨架

- 页面级 `Suspense` + 与稿纸同材质的骨架（几行淡墨线），不用旋转圈。
- 舞台首屏：`channel` / `seats` 并行，`screen` 只取最近 3 幕（`from_act` = lineage 倒数第 3），更早的幕滚动到顶部时按 `to_act` 分页向上加载。
- 角色视图切换后，直到新的 `screen` 查询 `isFetched` 之前整页骨架，**绝不**展示旧数据（D-032）。

### 4.7 稿纸虚拟化

- `@tanstack/react-virtual`，动态测高；以幕为块、块内事件为行；幕头 sticky。
- `follow = true` 时锚定底部：新事件到达自动滚到底；用户上滚超过一屏自动置 `follow = false` 并显示"有新内容 ↓"芯片。
- SSE 到达按帧批处理（`requestAnimationFrame` 合并一次 `setQueryData`），保证 60fps。

### 4.8 i18n 与禁用词

- `i18next` 初始化：命名空间 `common` `stage` `lines` `compare` `world` `insights` `export` `settings` `import` `errors` `term`；`term` 命名空间直接来自 `@fireside/domain` 的 `terms`。
- 组件不写字面中文；一律 `t()` 或 `terms.*`。`no-forbidden-terms` 规则扫描资源与 JSX（AC-FE-SHELL-03）。

### 4.9 可访问性基线

- 所有浮层焦点陷阱 + `Esc` 关闭 + 关闭后焦点还原到触发元素。
- 稿纸新事件用一个节流的 `aria-live="polite"` 区域播报"{角色}说了一句"，不逐字播报。
- 席位托盘、轨道图节点可键盘遍历（`roving tabindex`）。
- 颜色对比度由 `@fireside/ui` 令牌保证 ≥ 4.5:1；尊重 `prefers-reduced-motion`。

### 4.10 性能预算

| 指标 | 预算 |
|---|---|
| 本机首屏可交互 | < 2 s（冷缓存）|
| 稿纸追加一条事件 | ≤ 16 ms 主线程 |
| 轨道图 200 幕布局 | < 50 ms（纯函数，可缓存）|
| 页面级代码分割 | 每页独立 chunk；`ui` 与 `domain` 进 vendor |

### 4.11 开发模式

`vite.config.ts`：`server.proxy['/api'] = 'http://127.0.0.1:8000'`；`VITE_API_BASE` 缺省 `/api/v1`。生产构建由后端静态托管，深链回退到 `index.html`（AC-SRV-04）。

## 5. 关键流程

### 5.1 启动

```mermaid
sequenceDiagram
  participant B as 浏览器
  participant A as app
  participant Q as QueryClient
  participant S as server
  B->>A: 加载 index.html + chunk
  A->>A: 读 localStorage(theme) / sessionStorage(viewModeByChannel)
  A->>S: GET /me · GET /settings/preferences · GET /settings/policy（并行）
  A->>A: 解析路由 → 若为 /channels/:id → ChannelLayout
  A->>S: GET /channels/{id} · GET /channels/{id}/seats · GET /channels/{id}/timeline（作者）
  A->>S: GET /channels/{id}/screen?branch=&from_act=&as_seat?
  A->>S: 打开 SSE /channels/{id}/stream?as_seat?
  A-->>B: 首屏（骨架 → 内容）
```

### 5.2 一次推演（前端视角）

```mermaid
sequenceDiagram
  participant U as 用户
  participant F as features/run-act
  participant S as server
  participant R as realtime binder
  participant Q as QueryClient
  U->>F: 点"继续推演 · 约 ¥0.11"
  F->>S: POST /acts/{id}/runs
  S-->>F: 202 Run(queued)
  F->>Q: 补丁 act.runs（pending 态）
  S-->>R: run.started / run.progress / event.appended ×N
  R->>Q: 合并 run；按 (act, seq) 插入 screen
  S-->>R: summary.ready
  R->>Q: 失效 act(id)、candidates、conflicts、reminders
  Q-->>U: 稿纸逐条出现 → 总结浮层可打开
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 服务端不可达 | 顶栏离线条；查询 3 次指数重试；SSE 自动重连（`02-api-client-and-realtime.md`）|
| 服务端版本与客户端契约不一致 | 启动时 `GET /health.version` 与构建时写入的契约版本比对，不一致给醒目提示但不阻塞 |
| `?branch=` 指向不存在 / 已归档分支 | 回退正传并 `replace` URL |
| `?act=` 不在该线血统 | 忽略并聚焦 tip |
| 深链到不存在的剧本 | 未找到页 + 返回书房 |
| 稿纸上万条事件 | 只加载最近 3 幕 + 向上分页；虚拟化 |
| 多标签页 | 每页一条 SSE；`viewModeByChannel` 在 sessionStorage，互不影响；同一剧本两页同时打开时以服务端为准 |
| 标签页休眠后恢复 | 流 heartbeat 超时 → 重连 → 失效该剧本的全部键 |
| 用户在角色视图直接输入 `/channels/:id/lines` | `RoleGuard` 重定向舞台并 toast |
| 提供方离线（本地模型未启动）| 开跑按钮仍可点，失败后 toast 引导到设置 |

## 7. 验收与测试

守护：INV-8（文案禁用词 / 无评分 UI）、INV-9（花费常驻可见）、A9 / INV-1（前端不做可见性过滤，只请求 `as_seat` 版本数据）、D-020、D-032。

| 编号 | 验收 |
|---|---|
| AC-FE-SHELL-01 | 路由表全部可达；`viewMode` 会话内保持 |
| AC-FE-SHELL-02 | `usage.updated` → 顶栏实时变化 |
| AC-FE-SHELL-03 | 禁用词 0 命中 |
| AC-FE-SHELL-04 | 主题 / 头像刷新恢复 |
| AC-FE-STAGE-01 | SSE 事件按 (act, seq) 插入、不重复 |
| AC-FE-STAGE-08 | run 失败提示且方向保留 |

| 测试 | 类型 | 内容 |
|---|---|---|
| T-FE-ARCH-01 | 架构 | `eslint-plugin-boundaries` 全绿；故意从 `entities` import `features` 的夹具文件必须报错 |
| T-FE-ARCH-02 | 单元 | `qk` 中 `screen` / `act` / `facts` / `subChannel` 的键包含 `asSeat`；类型层面 `AsSeat` 参数不可省略 |
| T-FE-ARCH-03 | 单元 | 乐观更新白名单：遍历 `features/*` 的 mutation 声明，非白名单者不得含 `onMutate` 补丁（AST 扫描）|
| T-FE-ARCH-04 | 单元 | `errors.json` 覆盖 `04-errors.md` 全部错误码 + `C_NETWORK` / `C_TIMEOUT` |
| T-FE-ARCH-05 | 快照 | 路由表与 `RoleGuard` 允许清单快照 |
| T-FE-ARCH-06 | 组件 | 稿纸 5000 条事件下滚动帧时间 ≤ 16 ms（jsdom 下以渲染次数近似；E2E 下用 Performance API）|
| T-FE-ARCH-07 | 组件 | 角色视图切换后首帧为骨架，不出现任何旧作者数据文本 |
| T-FE-ARCH-08 | E2E | 深链 `?branch=` 无效回退正传；`/lines` 在角色视图重定向 |
