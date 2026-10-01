# 06 · 作者视图 / 角色视图

PRD §6.3 与待决 #9：同一个人常常既是作者又坐在某个席位上，**视图必须显式切换，且当前处于哪个视图必须无歧义**。原型 v3 的回答是"席位即视图"：点席位"换成我来演"即进入该角色的知情范围，整个界面的信息量收窄，顶部常驻横幅。本篇把这套体验落成可实现、可测试的前端模块。

**分工铁律**（原则 A9 / D-015 / INV-1）：前端隐藏 = 体验；后端按 `as_seat` 过滤 = 正确性。角色视图下前端**从不请求**作者版本的数据，因此浏览器内存中不存在不该看的内容——V-1d 测的正是这一点。

## 1. 职责与边界

| 模块 | 位置 | 负责 |
|---|---|---|
| `ViewStore` | `web/src/shared/store/view.ts`（Zustand，sessionStorage）| `viewModeByChannel`、进入 / 退出 / 锁定 |
| `ClientProvider` | `web/src/app/providers/ClientProvider.tsx` | 按当前剧本的 `viewMode` 派生带 `asSeat` 的客户端实例 |
| `features/switch-view` | 进入 / 退出的编排（占据席位 → 切视图 → 清缓存 → 重连流 → 导航修正）|
| `features/take-seat` | `PATCH /seats/{id}` 换占据者（"换成我来演" / "交给 Agent"），**独立于**视图切换 |
| `widgets/ViewBanner` | 常驻横幅 |
| `app/router` 的 `RoleGuard` | 角色视图下的路由限制 |
| `widgets/HandTray` + `features/human-turn` | 出手托盘：`human-turn` / `skip-turn` |
| `pages/theatre`（P2）| 客人模式下的全屏玩家界面，复用以上全部 |

不负责：任何可见性判断；席位的"受众"计算；总结 / 方向等作者数据的存在性判断（服务端在 `as_seat` 下已不返回）。

## 2. 模型

```ts
export type ViewMode =
  | { kind: 'author' }
  | { kind: 'seat'; seatId: SeatId; entityId: EntityId; displayName: string; locked?: boolean };

interface ViewStore {
  viewModeByChannel: Record<ChannelId, ViewMode>;                // 缺省 author
  viewOf(channelId: ChannelId): ViewMode;
  enterSeat(channelId, seat: { seatId; entityId; displayName }): void;
  exitSeat(channelId): void;
  lockAsGuest(channelId, seat): void;                            // P2：locked = true，exitSeat 无效
}
// 派生
export const asSeatOf = (v: ViewMode): AsSeat => v.kind === 'seat' ? v.seatId : 'author';

interface AwaitingState {                                        // UiStore.awaiting，由 run.awaiting_human 写入
  runId: RunId; actId: ActId; seatId: SeatId; options: Array<'skip' | 'let_agent'>; since: string;
}
```

```mermaid
stateDiagram-v2
  [*] --> author
  author --> seat: enterSeat(seatId)（先确保占据者 = 本人）
  seat --> author: exitSeat()
  seat --> author: seat.changed 且占据者不再是本人 / 席位被删除
  [*] --> locked: GET /me 为 guest（P2）
  locked --> locked: exitSeat() 无效
```

## 3. 端口

### 3.1 依赖

| 来自 | 使用 |
|---|---|
| `@fireside/api-client` | `createClient` / `withAsSeat`、`subscribe`、`ApiError` |
| `@fireside/domain` | `ViewMode`、`asSeatOf`、`canSee`、`terms`、`buildScreenBlocks` |
| `@fireside/ui` | `Banner`、`Popover`、`Textarea`、`Button`、`Skeleton` |
| REST | `GET /me`；`PATCH /seats/{id} {occupant}`；`POST /runs/{id}/human-turn {seat_id, speech?, action?}`；`POST /runs/{id}/skip-turn {seat_id, mode}`；角色视图下的一切读接口自动带 `as_seat` |
| SSE | `run.awaiting_human`、`seat.changed`、`run.*`、`event.appended` |
| TanStack Query | `queryClient.cancelQueries()` / `clear()` |
| Router | `useNavigate`、`RoleGuard` 布局路由 |

### 3.2 提供

```ts
export function useViewMode(channelId: ChannelId): ViewMode;
export function useAsSeat(channelId: ChannelId): AsSeat;
export function useSwitchView(channelId: ChannelId): { enter(seat: Seat): Promise<void>; exit(): Promise<void>; busy: boolean };
export function useHumanTurn(runId: RunId): { submit(input: { speech?: string; action?: string }): Promise<void>; skip(mode: 'skip' | 'let_agent'): Promise<void> };
export const ViewBanner: React.FC<{ channelId: ChannelId }>;
export const RoleGuard: React.FC<{ allow: readonly Feature[] }>;        // 布局路由元素
export const HandTray: React.FC<{ channelId: ChannelId }>;
```

## 4. 内部结构与算法

### 4.1 进入角色视图 `enter(seat)`

```
1. me = queryClient.getQueryData(qk.me()) ?? await client.GET('/me')
2. 若 seat.occupant.kind !== 'human' || seat.occupant.principal_id !== me.id
     → await client.PATCH('/seats/{id}', { occupant: { kind: 'human', principal_id: me.id } })   // features/take-seat
     （失败 → 停止，toast，保持作者视图）
3. 同一个同步块内：
     queryClient.cancelQueries()                       // 中止在飞的作者查询，避免其结果晚到污染
     viewStore.enterSeat(channelId, {...})             // 触发 ClientProvider 用 useMemo 派生 asSeat 客户端
     queryClient.clear()                               // D-032：不留任何作者视图数据
4. 流：useChannelStream 的依赖 (channelId, asSeat) 变化 → 旧订阅 close()，新订阅带 as_seat
5. 导航：若当前路由 ∉ 允许清单 → navigate(`/channels/${channelId}`, { replace: true }) + toast
6. sessionStorage 已由 store 持久化
```

**为什么整库 `clear()` 而不是只清带 `asSeat` 维度的键**：作者专用键（`timeline`、`candidates`…）在角色视图下不会被读取，但留在内存里就意味着"不该看的内容仍在浏览器中"；清空的代价只是几次本地重拉，而收益是 V-1d 可以对整个应用状态做断言。

**原子性**：第 3 步三个调用在同一事件处理器内同步执行；React 18 批处理保证下一帧同时看到新 `viewMode`、新客户端与空缓存 → 页面进入骨架态，随后以 `as_seat` 重拉。任何组件都不可能在"新视图 + 旧数据"的组合下渲染一帧（T-FE-VIEW-05 / T-FE-ARCH-07 断言）。

### 4.2 退出 `exit()`

反向：`cancelQueries → exitSeat → clear → 流重连（无 as_seat）→ 横幅消失`。**不**改变席位占据者：本人仍是该席位的人类占据者，run 轮到该席位时会 `awaiting_human`，作者视图的驱动席托盘显示"轮到张三（你）出手——坐进席位以出手，或 跳过 / 让 Agent 代演"。"交给 Agent"是 `features/take-seat` 的独立动作。

### 4.3 常驻横幅 `ViewBanner`

- 固定于视口顶部，高于一切浮层；材质与稿纸对比（桌面暗色），不可折叠。
- 文案（i18n，术语来自 `terms`）："你现在坐在 **{displayName}** 的席位上——只看得见{displayName}看得见的。你不在场的私下交谈、其他线、驱动席的方向，都不在这张纸上。"右侧按钮 `terms.backToAuthor`；`locked` 时无按钮，改为"你是 {displayName}"。
- 顶栏的"作者视图 · 全知"药丸替换为"{displayName} · 你在演"；顶栏累计花费与字符数**隐藏**（`canSee(v, 'usage') = false`）。

### 4.4 信息收窄清单（与 AC-ACC-02 逐条对齐）

| 服务端在 `as_seat` 下不返回 | 前端对应隐藏 / 变化 | `canSee` 键 |
|---|---|---|
| 方向 | 驱动席托盘 → 出手托盘；稿纸无"本幕方向"条 | `direction` `runControls` |
| 总结 | "本幕收笔 · 看总结"按钮与总结浮层不渲染 | `summary` |
| 候选、冲突 | 同上（在浮层内）| `candidates` `conflicts` |
| 提醒 | 幕前提醒卡不渲染 | `reminders` |
| 批注（线头）| 稿纸红笔批注不渲染 | `annotations` |
| 非成员子 channel | 稿纸上只有服务端返回的降级摘要（舞台提示样式）；本席位所属私聊显示为"私下 · 与周衡"，无"只有你看得见"标签 | `privateInsetOthers` `directorNotes` |
| 秘密设定（不含该角色）| `/channels/:id/world` 呈现为"我所知"：只列服务端返回的设定，无层标记与上提按钮 | `secretFacts` |
| — | 平行线 / 对照 / 诊断 / 导出 / 剧本设置 导航项不渲染，路由重定向 | `lines` `compare` `insights` `export` `channelSettings` |
| — | 席位托盘只展示在场与占据者，不提供换人 / 换视图；要换席位先退出 | `seatSwitch` |
| — | 顶栏花费、按钮报价不显示 | `usage` |

角色视图下 `GET /acts/{id}` 返回契约定义的 **`ActDetailRestricted`**（`01-rest-api.md §12`：`act`、`record.{present_seat_ids, kind}`、精简的 `runs`、`awaiting?`），其余字段不存在；前端直接消费生成的 `ActDetailRestricted` 类型，避免对不存在字段的依赖。

### 4.5 稿纸的渲染差异

`buildScreenBlocks(screen, viewMode, subChannels)`（`03-domain-and-terminology.md §4.4`）在角色视图下：无 `direction-note` 项；`private-inset` 仅本席位所属；降级摘要作为普通主公屏事件以舞台提示样式 `〔…〕` 居中嵌入。稿纸头部无花费、无命门印、无"回到这里换一条路"入口。

### 4.6 出手托盘 `HandTray`

| 状态 | 展示 |
|---|---|
| 无活动 run | "这一幕还没开演——等驱动席开演"（角色不能开跑）|
| run 进行中、非本席位回合 | "{当前席位}在出手…"（来自 `run.progress`）|
| `awaiting.seatId === viewMode.seatId` | 标题"轮到你"；说明"你说的话会写进这一幕，别人的 Agent 接着你演。你只知道{displayName}知道的。"；两栏输入：台词（speech）/ 动作（action），至少填一项；按钮"出手" → `POST /runs/{id}/human-turn {seat_id, speech?, action?}` |
| 提交中 | 按钮 pending；成功后托盘回到"等待"态，事件经 SSE 出现在稿纸 |
| `E_RUN_NOT_AWAITING` | toast "这一回合已经过去了"；刷新 `act` |

作者视图下同一 `awaiting` 状态由 `DriverTray` 呈现："轮到 {name}（人）出手"+ 按钮"跳过（这回合不说话）"/"让 Agent 代演这一回合" → `POST /runs/{id}/skip-turn {seat_id, mode}`；若 `me.id` 就是该席位占据者，再加"坐进席位以出手"（调用 `enter`）。

`run.awaiting_human` 按契约只推给该席位或作者：角色视图订阅（带 `as_seat`）会收到自己的；作者订阅收到全部。

### 4.7 路由守卫 `RoleGuard`

布局路由 `<RoleGuard allow={[...]} />` 包裹各页；在角色视图下若页面所需 `Feature` 不满足 `canSee`，`<Navigate replace to="/channels/:id" />` 并 toast"坐在席位上时看不见这些——回到作者视图再看"。允许：舞台、当前线世界页（我所知，含"我所知道的关系"图）、书房、全局设置、导入；重定向：`lines` `compare` `insights` `export` `channelSettings`。客人（`locked`）额外禁止书房、全局设置、导入，其唯一入口为 `/theatre/:channelId`。

### 4.8 客人模式（P2）

- `GET /me` → `{kind:'guest', bound_seat_id}` → `lockAsGuest(channelId, seat)`；`ClientProvider` 仍把 `asSeat = bound_seat_id`（服务端会忽略并强制绑定席位，AC-ACC-03，但保持一致便于本地断言）。
- 剧场页 = 角色视图的全屏排版：对白 / 旁白前景 + "我所知"抽屉 + 出手托盘 + 私聊（向驱动席申请 → `request`）；横幅无退出。
- 邀请领取 `/invite/:token` → `POST /invites/{token}/claim` → 存 session token → 进入剧场。401 → "邀请已失效"。

### 4.9 多标签页

`viewModeByChannel` 存 `sessionStorage`（键 `fireside.view.v1`）：每个标签页独立，另一标签页保持作者视图不受影响。占据者（人 / Agent）是**服务端状态**，跨标签共享；两个标签页同一剧本一页坐席一页作者是合法且常见的组合（PRD 待决 #9 的"同一个人两种身份"）。

## 5. 关键流程

### 5.1 进入角色视图

```mermaid
sequenceDiagram
  participant U as 用户
  participant SV as features/switch-view
  participant TS as features/take-seat
  participant S as server
  participant ST as ViewStore
  participant Q as QueryClient
  participant CP as ClientProvider
  participant SSE as useChannelStream
  U->>SV: 席位弹层 · 换成我来演
  SV->>TS: ensureHuman(seat)
  TS->>S: PATCH /seats/{id} {occupant: human}
  S-->>TS: Seat
  SV->>Q: cancelQueries()
  SV->>ST: enterSeat(channelId, seat)
  SV->>Q: clear()
  ST-->>CP: viewMode 变化 → useMemo 新 client(asSeat)
  CP-->>SSE: (channelId, asSeat) 变化 → close 旧 / open 新（?as_seat=）
  SV->>SV: 路由不在允许清单 → navigate(舞台)
  Note over U: 整页骨架 → 以 as_seat 重拉 → 横幅出现
```

### 5.2 人类回合

```mermaid
sequenceDiagram
  participant S as server
  participant B as binder
  participant HT as HandTray（角色视图）
  participant DT as DriverTray（作者视图）
  S-->>B: run.awaiting_human {seat_id: 张三}
  B->>B: UiStore.awaiting = {...}
  alt 我坐在张三席
    HT-->>HT: "轮到你"
    HT->>S: POST /runs/{id}/human-turn {seat_id, speech}
    S-->>B: event.appended · run.progress
  else 作者视图
    DT-->>DT: "轮到张三（人）出手" · 跳过 / 让 Agent 代演 / 坐进席位
    DT->>S: POST /runs/{id}/skip-turn {seat_id, mode}
  end
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| `PATCH /seats/{id}` 失败（网络 / `E_NOT_FOUND`）| 不切视图；toast；席位弹层保持 |
| 进入后 `seat.changed`：占据者变为 Agent 或他人（另一标签页 / 另一人操作）| 自动 `exit()` + toast"张三的席位已交给 Agent，你回到了作者视图" |
| 席位被删除 | 同上 |
| 刷新页面 | 从 sessionStorage 恢复 `viewMode`；首屏 `GET /seats` 校验该席位仍由本人占据，否则回到作者视图 |
| 直接输入受限路由 | `RoleGuard` 重定向 |
| URL 中不携带 `as_seat` | 有意为之：视图不是可分享的地址状态，避免"分享一个链接就暗示了可见范围"；深链总是作者视图（客人除外）|
| 切换瞬间在飞的查询 | `cancelQueries()` 先于 `clear()`；晚到的响应被 TanStack 丢弃 |
| 切换瞬间在飞的 mutation | 允许完成；其 `onSuccess` 的失效对已清空缓存是空操作 |
| 角色视图下 run 失败 / 取消 | 托盘回到"这一幕还没开演"；不显示错误细节（成本、模型名属作者信息）|
| 我坐席但退出到作者视图，run 等我 | `DriverTray` 提供跳过 / 让 Agent 代演 / 坐进席位 |
| 客人 token 过期 | 401 → 剧场显示"邀请已失效"，不重连流 |
| 服务端误返回不该见的字段（契约违规）| 前端不做产品级二次过滤（A9）；`console.assert` + E2E 断言暴露问题 |
| 同一标签页快速来回切换 | `busy` 期间按钮禁用；切换编排串行化（队列长度 1，后到者覆盖）|

## 7. 验收与测试

守护：INV-1（A9 / D-015：只请求 `as_seat` 数据；V-1d）、INV-8（横幅与托盘文案走 `terms`）、D-032（切换即清缓存、不共用键）、PRD 待决 #9（视图无歧义：横幅 + 信息量收窄 + 顶栏药丸）。

| 验收 | 说明 |
|---|---|
| AC-FE-VIEW-01 | 切换后全部请求与 SSE URL 带 `as_seat` |
| AC-FE-VIEW-02 | 横幅常驻；方向 / 总结 / 平行线 / 对照 / 批注隐藏；私聊仅剩降级摘要 |
| AC-FE-VIEW-03 | 退出恢复作者视图与数据 |
| AC-FE-STAGE-02 | 席位弹层：换成我来演 / 交给 Agent / 查看档案 |
| AC-FE-STAGE-07 | 角色视图轮到我 → 出手托盘 → 提交后继续 |
| AC-FE-THEATRE-02（P2）| 认领角色后"我所知"只含可见设定与记忆 |

| 测试 | 类型 | 内容 |
|---|---|---|
| T-FE-VIEW-01 | 组件（msw）| `enter(seat)` 后记录的每个请求 URL 含 `as_seat=<seatId>`，包括流 URL；`exit()` 后均不含 |
| T-FE-VIEW-02 | E2E（V-1d）| 夹具剧本含私聊事件文本 P；坐进非成员席位后 `document.body.innerText` 与所有 `queryClient` 缓存序列化均不含 P；降级摘要文本存在 |
| T-FE-VIEW-03 | 组件 | `exit()` 后横幅消失、顶栏花费回归、`timeline` 查询重新发起 |
| T-FE-VIEW-04 | 组件 | 角色视图下访问 `/channels/:id/lines` `/compare` `/insights` `/export` `/settings` 各自重定向到舞台并出现提示 |
| T-FE-VIEW-05 | 单元 | `enter` 执行后 `queryClient.getQueryCache().getAll()` 为空；执行顺序为 `cancelQueries → enterSeat → clear`（spy 调用序）|
| T-FE-VIEW-06 | 单元 | `ViewStore` 使用 `sessionStorage`；模拟两个 storage 实例互不影响 |
| T-FE-VIEW-07 | 组件 | 收到 `seat.changed`（占据者 → agent）后自动退出并 toast |
| T-FE-VIEW-08 | 组件 | `run.awaiting_human {seat_id: 我}` → 托盘"轮到你"；提交 body 为 `{seat_id, speech}`；其他席位的等待不显示托盘 |
| T-FE-VIEW-09 | 组件 | `locked` 视图：横幅无退出按钮；`exitSeat()` 无效；书房 / 全局设置路由被拒 |
| T-FE-VIEW-10 | 组件 | 作者视图下 `awaiting` 他人席位 → `DriverTray` 显示跳过 / 让 Agent 代演；点击发出 `skip-turn` 正确 `mode` |
| T-FE-VIEW-11 | 组件 | 刷新恢复：sessionStorage 有 seat 视图但席位已非本人占据 → 回到作者视图 |
| T-FE-VIEW-12 | 单元 | 横幅、托盘、提示的全部字符串通过禁用词扫描（复用 `no-forbidden-terms`）|
