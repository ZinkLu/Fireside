# 02 · API 客户端与实时流

`@fireside/api-client` 是契约（`30-contracts/`）的 TypeScript 形态：生成类型、薄封装请求、SSE 订阅器、错误类型。本篇同时规定 `web` 端把流事件绑定到查询缓存的实现（`web/src/shared/api/realtime/`），因为二者必须按同一张表工作。

## 1. 职责与边界

| `@fireside/api-client` 负责 | 不负责 |
|---|---|
| 由 OpenAPI 生成 `paths` / `components` 类型（CI 校验漂移，原则 A8 / D-016）| 缓存（属于 `web` 的 TanStack Query）|
| `createClient` 类型化请求；problem+json → `ApiError` | 任何 React、任何界面状态 |
| `as_seat` 作为**实例维度**自动附加到每个请求与流 | 可见性判断（服务端裁决，A9 / D-015）|
| `subscribe` / `subscribeWorld`：解析、续传、重连、心跳监测 | 决定事件如何影响界面（`web` 的 binder）|
| `pollTask`：长任务的轮询回退 | 业务重试策略 |

## 2. 模型

### 2.1 生成类型

```ts
// packages/api-client/src/generated/schema.d.ts（openapi-typescript 产物，禁止手改）
export interface paths { '/api/v1/channels/{id}/screen': { get: { parameters: { path: { id: string }, query?: { branch?: string; from_act?: string; to_act?: string; as_seat?: string } }, responses: { 200: { content: { 'application/json': components['schemas']['ScreenView'] } } } } }; /* … */ }
export interface components { schemas: { Act: {...}; ActDetail: {...}; Run: {...}; Event: {...}; /* … */ } }
```

`src/types.ts` 以短名再导出：`export type Act = components['schemas']['Act']` 等，`@fireside/domain` 只从这里取类型。

### 2.2 客户端

```ts
export interface ClientOptions {
  baseUrl: string;                 // 缺省 '/api/v1'
  token?: string;                  // 非本机绑定时的 Bearer（05-cross-cutting §11）
  asSeat?: SeatId;                 // 角色视图；undefined = 作者视图
  fetch?: typeof fetch;            // 测试注入
  timeoutMs?: number;              // 缺省 30_000；长任务下单接口也走此值（只等 202）
}
export interface FiresideClient {
  readonly options: Readonly<ClientOptions>;
  GET<P extends GetPath>(path: P, init?: Init<P, 'get'>): Promise<Data<P, 'get'>>;
  POST<P extends PostPath>(path: P, init?: Init<P, 'post'>): Promise<Data<P, 'post'>>;
  PUT / PATCH / DELETE 同形;
  withAsSeat(asSeat: SeatId | undefined): FiresideClient;   // 派生新实例，其余选项不变
}
```

### 2.3 错误

```ts
export class ApiError extends Error {
  readonly code: ServerErrorCode | 'C_NETWORK' | 'C_TIMEOUT' | 'C_PARSE';   // C_* 为客户端本地码，不在 04-errors.md
  readonly status: number;                 // 0 表示未收到响应
  readonly detail?: string;
  readonly errors?: Array<{ path: string; message: string }>;   // E_VALIDATION 字段级
  readonly problem?: unknown;              // 原始 problem+json
}
export const isApiError = (e: unknown): e is ApiError => e instanceof ApiError;
```

### 2.4 流事件

```ts
export interface Envelope<T> { id: string; ts: string; channel_id: ChannelId; branch_id?: BranchId; act_id?: ActId; run_id?: RunId; payload: T }
export type StreamEvent =
  | { type: 'act.opened';          data: Envelope<{ act: Act; record: ActRecord }> }
  | { type: 'act.committed';       data: Envelope<Act> }
  | { type: 'act.discarded';       data: Envelope<{ act_id: ActId }> }
  | { type: 'run.started' | 'run.succeeded' | 'run.failed' | 'run.cancelled'; data: Envelope<Run> }
  | { type: 'run.progress';        data: Envelope<{ cursor: RunCursor; phase_scope: 'main' | SubChannelId; round: number; seat_id: SeatId }> }
  | { type: 'run.awaiting_human';  data: Envelope<{ seat_id: SeatId; options: Array<'skip' | 'let_agent'> }> }
  | { type: 'event.appended';      data: Envelope<Event> }
  | { type: 'subchannel.opened';   data: Envelope<SubChannel> }
  | { type: 'subchannel.closed';   data: Envelope<{ sub_channel: SubChannel; summary_event: Event }> }
  | { type: 'summary.ready';       data: Envelope<Summary> }
  | { type: 'candidate.decided';   data: Envelope<FactCandidate> }
  | { type: 'conflict.resolved';   data: Envelope<Conflict> }
  | { type: 'fact.created';        data: Envelope<Fact> }
  | { type: 'fact.terminated';     data: Envelope<FactTermination> }
  | { type: 'branch.created';      data: Envelope<Branch> }
  | { type: 'canon.changed';       data: Envelope<{ branch_id: BranchId }> }
  | { type: 'reminder.raised';     data: Envelope<Reminder> }
  | { type: 'usage.updated';       data: Envelope<{ act_usage: Usage; branch_usage: Usage; channel_usage: Usage }> }
  | { type: 'seat.changed';        data: Envelope<Seat> }
  | { type: 'export.ready';        data: Envelope<ExportJob> }
  | { type: 'heartbeat';           data: Envelope<Record<string, never>> };
export type WorldStreamEvent = { type: 'import.progress'; data: Envelope<{ job_id: ImportJobId; done: number; total: number; stage: string }> } | { type: 'heartbeat'; data: Envelope<{}> };

export interface SubscribeOptions { asSeat?: SeatId; branch?: BranchId; lastEventId?: string; signal?: AbortSignal; heartbeatTimeoutMs?: number /* 45_000 */ }
export interface Subscription {
  readonly state: 'connecting' | 'open' | 'reconnecting' | 'closed';
  readonly lastEventId?: string;
  onState(cb: (s: Subscription['state'], info?: { attempt: number; gapMs?: number }) => void): () => void;
  close(): void;
}
```

### 2.5 二进制：上传与取图

```ts
upload<P extends UploadPath>(path: P, file: File | Blob, fields?: Record<string, string>,
       opts?: { onProgress?: (sent: number, total: number) => void; signal?: AbortSignal }): Promise<Data<P, 'post'>>;
blob(path: string, init?: { signal?: AbortSignal }): Promise<Blob>;   // 带 Authorization / as_seat；problem+json → ApiError
```

- `upload` 走 `multipart/form-data`，用 `XMLHttpRequest` 只为拿上传进度（`fetch` 无上传进度事件）；其余管线（错误、超时）与 §4.1 一致。
- **取图不用 `<img src>` 直连**：与 §2.4 不用 `EventSource` 同一个理由——`<img>` 无法携带 `Authorization`，非本机绑定与客人场景会 401。`web/src/shared/lib/media.ts` 提供 `useMediaUrl(assetId, variant?)`：`blob()` → `URL.createObjectURL` → LRU 缓存（≤ 200 个，按最近使用淘汰并 `revokeObjectURL`）；同一 asset 内容不变（内容寻址），缓存键不含时间。音频同法，`<audio src={objectUrl}>` 支持拖动（服务端 `Range` 对 blob 无用，但 blob 已完整在内存；单文件 ≤ 50 MB 可接受）。
- 服务端不发签名 URL（D-044 否决项）。

## 3. 端口

### 3.1 依赖

- 构建期：`openapi-typescript`（输入 `backend` 导出的 `openapi.json`）。
- 运行期：全局 `fetch`、`ReadableStream`、`TextDecoder`、`AbortController`；**不用 `EventSource`**（无法携带 `Authorization` 头，且不能在 `as_seat` 切换时附加自定义头）。
- `@fireside/config`（tsconfig / eslint 预设）。

### 3.2 提供

```ts
export function createClient(opts: ClientOptions): FiresideClient;
export function subscribe(client: FiresideClient, channelId: ChannelId, opts: SubscribeOptions, handler: (e: StreamEvent) => void): Subscription;
export function subscribeWorld(client: FiresideClient, worldId: WorldId, opts: Omit<SubscribeOptions, 'asSeat' | 'branch'>, handler: (e: WorldStreamEvent) => void): Subscription;
export function pollTask<T extends { id: string; status: string }>(fetchOnce: () => Promise<T>, opts: { isTerminal(t: T): boolean; intervalMs?: number; signal?: AbortSignal }): Promise<T>;
export { ApiError, isApiError }; export * from './types';
```

`subscribe` 接收 `client` 是为了复用 `baseUrl` / `token` / `asSeat`（流的 `as_seat` 与请求的 `as_seat` 永远一致）。

## 4. 内部结构与算法

```
packages/api-client/src/
├── generated/schema.d.ts   生成
├── types.ts                短名再导出
├── client.ts               createClient：URL 组装、头、超时、problem 解析
├── errors.ts               ApiError
├── sse/parser.ts           行协议解析（id: / event: / data: / 多行 data / 注释行 / CRLF）
├── sse/subscribe.ts        连接生命周期、重连、心跳、Last-Event-ID
├── tasks.ts                pollTask
└── index.ts
```

### 4.1 请求管线

1. 组装 URL：`baseUrl + path`（路径参数编码）+ query；**若 `asSeat` 存在，总是追加 `as_seat=<seatId>`**（对写接口无害，服务端忽略；客人 session 的服务端会强制用绑定席位）。
2. 头：`Accept: application/json, application/problem+json`；有 body 时 `Content-Type: application/json`；`token` → `Authorization: Bearer`。
3. `AbortController` 超时（`timeoutMs`）。
4. 响应：`204` → `undefined`；`2xx` JSON → 数据；`application/problem+json` → `ApiError(code, status, detail, errors)`；非 problem 的非 2xx → `ApiError('E_INTERNAL', status)`；网络异常 → `C_NETWORK`；超时 → `C_TIMEOUT`；JSON 解析失败 → `C_PARSE`。
5. 不做重试——重试策略归 TanStack Query（读）与用户（写）。

### 4.2 长任务约定

| 端点 | 返回 | 主路径（SSE）| 回退轮询 |
|---|---|---|---|
| `POST /acts/{id}/runs` `POST /sub-channels/{id}/run` | `202 Run` | `run.*` | `GET /runs/{id}` |
| `POST /exports`（pdf / foundry）| `202 ExportJob` | `export.ready` | `GET /exports/{id}` |
| `POST /imports/rulebook` | `202 ImportJob` | `import.progress`（世界流）| `GET /imports/{id}` |
| `POST /acts/{id}/summary` `POST /branches/{id}/advance` `POST /channels/{id}/fold` | `202 {task_id}` | `summary.ready` / `act.*` / `run.*` | 回退路径：`pollTask(taskId)` 轮询 `GET /tasks/{id}`；取消走 `POST /tasks/{id}/cancel` |

`pollTask` 只在流状态为 `closed` 且重连连续失败 ≥ 3 次时启用，间隔 2 s，`isTerminal` 由调用方给（`status ∈ {succeeded, failed, cancelled, ready}`）。

### 4.3 SSE 生命周期

```mermaid
stateDiagram-v2
  [*] --> connecting: subscribe()
  connecting --> open: 收到首个字节
  open --> reconnecting: 读流结束 / 网络错误 / 45s 无 heartbeat
  reconnecting --> connecting: 退避到期（1s,2s,4s…≤30s，±20% 抖动）
  connecting --> reconnecting: 连接失败
  open --> closed: close()
  reconnecting --> closed: close() / signal.abort()
  connecting --> closed: close()
```

- 请求：`GET {baseUrl}/channels/{id}/stream?as_seat=&branch=`，头 `Accept: text/event-stream`、`Last-Event-ID: <lastEventId>`（若有）、`Authorization`。
- 解析：按 `\n` / `\r\n` 切行，`:` 开头为注释；`id:` 更新 `lastEventId`；`data:` 多行以 `\n` 拼接；空行派发。`event:` 缺省 `message`（服务端总会给 `event:`，缺省分支只记日志）。
- 心跳：每次收到任何事件（含 `heartbeat`）重置看门狗；超过 `heartbeatTimeoutMs`（45 s，> 服务端 20 s × 2）无数据 → 主动中断并进入 `reconnecting`。
- 续传：重连时带最近 `lastEventId`；服务端环形缓冲 500 条 / 10 分钟。若缓冲已淘汰该 id 或服务重启，服务端首先推送 `stream.resync {reason}`（`02-sse-events.md`），binder 据此**整体失效该剧本的全部查询键**并重拉；客户端另保留 `gapMs > 8 分钟` 的兜底判断以防信号丢失。
- 标签页隐藏：连接保持；`web` 的 binder 在 `document.hidden` 时只累积不应用，`visibilitychange` 回到可见时一次性应用。
- `asSeat` 变化：**不复用连接**——`close()` 旧订阅，新建带新 `as_seat` 的订阅（`web` 的 `useChannelStream` 以 `(channelId, asSeat)` 为 effect 依赖）。
- `close()` 幂等；`signal.abort()` 等价于 `close()`。

### 4.4 事件 → 缓存绑定（`web/src/shared/api/realtime/binder.ts`）

严格实现 `30-contracts/02-sse-events.md` 的对应表：

| 事件 | 动作 |
|---|---|
| `event.appended` | `setQueryData(qk.screen(channelId, branchId, asSeat), s => insertEventIntoScreen(s, e, lineageIndex))`；返回 `null`（幕不在缓存中）→ `invalidateQueries(qk.screen(...))` |
| `run.started` / `run.progress` / `run.awaiting_human` / `run.succeeded` / `run.failed` / `run.cancelled` | `setQueryData(qk.act(actId, asSeat), d => mergeRun(d, run))`，状态**单调合并**（见 4.5）；`awaiting_human` 额外写入 `UiStore.awaiting` 供出手托盘 |
| `summary.ready` `candidate.decided` `conflict.resolved` `reminder.raised` | `invalidateQueries(qk.act(actId, asSeat))`；作者视图下同时失效 `candidates(actId)` / `conflicts(channelId)` / `reminders(actId)` |
| `act.opened` `act.committed` `act.discarded` `branch.created` `canon.changed` | `invalidateQueries(qk.timeline(channelId))`、`qk.channels()`；`act.committed` 还失效 `qk.screen(*)`（幕头状态由"进行中"变定稿）|
| `fact.created` `fact.terminated` | `invalidateQueries(['facts', worldId])`、`['graph', worldId]`（前缀匹配）|
| `usage.updated` | `setQueryData(qk.usage({channelId}), …)`、`qk.usage({channelId, branchId})`、`qk.usage({actId})` 直接补丁 |
| `seat.changed` | `invalidateQueries(qk.seats(channelId))`；若变化的席位是当前角色视图席位且占据者不再是本人 → 通知 `switch-view`（`06-view-mode.md §6`）|
| `subchannel.opened` / `subchannel.closed` | 失效 `qk.act(actId, asSeat)`；`closed` 的 `summary_event` 按 `event.appended` 同样插入 screen |
| `export.ready` | `setQueryData(qk.exportJob(id), job)` |
| `heartbeat` | 只更新 `UiStore.stream.lastHeartbeatAt` |

`branchId` 的来源：`Envelope.branch_id`；缺失时用事件的 `act_id` 在 `timeline` 缓存中反查其所属分支；仍未知 → 失效所有 `['screen', channelId]` 前缀。

**批处理**：binder 把一帧内到达的事件放入队列，`requestAnimationFrame` 一次性应用（同一查询键的多次 `setQueryData` 合并为一次）。

### 4.5 幂等与顺序

- **至少一次**：以 `Envelope.id` 去重（最近 2000 个 id 的环形集合）。
- `event.appended`：插入位置由 `(lineageIndex[act_id], seq)` 决定，同 `id` 忽略；`seq` 相同而 `id` 不同视为服务端错误，记日志保留先到者。
- `run.*` 单调：`queued(0) < running(1) = awaiting_human(1) < succeeded | failed | cancelled(2)`；同级之间 `running ⇄ awaiting_human` 允许来回；收到级别更低的事件丢弃。
- 事件早于首屏查询到达：binder 在 `screen` 查询处于 `pending` 时把 `event.appended` 暂存，查询 `success` 后按顺序回放再应用。

### 4.6 世界级流

`subscribeWorld(client, worldId, …)` 请求 `GET /worlds/{id}/stream`（与剧本流同线格式），只在导入页 / 书房导入进度可见时打开；`import.progress` → `setQueryData(qk.importJob(job_id))` 与进度条。

## 5. 关键流程

### 5.1 一次请求

```mermaid
sequenceDiagram
  participant W as web (entities/*/api.ts)
  participant C as client.ts
  participant S as server
  W->>C: client.GET('/channels/{id}/screen', {path, query})
  C->>C: 拼 URL（+ as_seat）· 头 · 超时
  C->>S: fetch
  alt 2xx
    S-->>C: JSON
    C-->>W: 数据（类型来自 paths）
  else problem+json
    S-->>C: {code, status, detail, errors}
    C-->>W: throw ApiError
  else 网络 / 超时
    C-->>W: throw ApiError(C_NETWORK | C_TIMEOUT)
  end
```

### 5.2 断线续传

```mermaid
sequenceDiagram
  participant B as binder
  participant Sub as subscribe.ts
  participant S as server
  Sub->>S: GET /stream (Last-Event-ID: 01J…X)
  S-->>Sub: 重放 01J…X 之后的事件
  Sub-->>B: onState('open', {attempt: 2, gapMs: 30000})
  B->>B: gapMs ≤ 8min → 正常应用重放事件
  Note over B: gapMs > 8min 或 attempt ≥ 3 → invalidateQueries(['*', channelId]) 全量刷新
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 服务端返回非 problem 的 HTML（代理错误页）| `C_PARSE`，`status` 保留 |
| `401` | 抛 `E_AUTH_REQUIRED`；`web` 全局拦截 |
| 流连接被服务端以 4xx 拒绝（`E_VISIBILITY_DENIED` / `E_NOT_FOUND`）| 不重连，`state = closed`，`onState` 附错误；`web` 退出角色视图或跳未找到 |
| 服务端重启 | 流断 → 重连；进行中的 run 由服务端回滚并推 `run.failed(E_INTERRUPTED)`；若重启前推送已丢，重连后 `gapMs` 触发全量失效 |
| 重复事件 | id 去重 |
| 事件的 `act_id` 未知（例如别处开的新草稿）| `insertEventIntoScreen` 返回 `null` → 失效 screen 与 timeline |
| 收到 `as_seat` 不该收到的事件 | 不应发生（服务端过滤）；binder 不做二次过滤（A9），但以 `console.assert` 记录 `audience_seat_ids` 不含当前席位的情形供测试捕获 |
| 切换 `asSeat` 时旧连接的尾部事件 | 旧订阅 `close()` 后其 handler 被解绑，晚到事件丢弃 |
| 超大 `screen` 首屏 | 由 `web` 用 `from_act` 窗口控制；client 不分页 |
| 代码生成漂移 | CI `pnpm gen:api && git diff --exit-code`；运行期 `GET /health.version` 提示 |

## 7. 验收与测试

守护：INV-1（`as_seat` 作为实例维度，流与请求一致；不做客户端过滤）、INV-9（`usage.updated` 补丁路径）、A8 / D-016（生成类型）、D-032（切换 `asSeat` 重建连接）。

| 验收 | 说明 |
|---|---|
| AC-FE-STAGE-01 | `event.appended` 幂等按 (act, seq) 插入 |
| AC-FE-SHELL-02 | `usage.updated` 补丁顶栏 |
| AC-FE-VIEW-01 | `asSeat` 存在时全部请求与流 URL 含 `as_seat` |
| AC-SRV-03（客户端侧）| 重连携带 `Last-Event-ID` |

| 测试 | 类型 | 内容 |
|---|---|---|
| T-FE-API-01 | 单元 | SSE 解析器：多行 `data`、CRLF、注释行、无 `event:`、分片到达（一个事件跨两个 chunk）|
| T-FE-API-02 | 单元 | `createClient({asSeat})` 下 GET / POST / 流 URL 均含 `as_seat`；`withAsSeat(undefined)` 后不含 |
| T-FE-API-03 | 单元（msw）| problem+json → `ApiError` 字段完整；HTML 错误页 → `C_PARSE`；超时 → `C_TIMEOUT` |
| T-FE-API-04 | 单元（手写流夹具）| 断流后重连带 `Last-Event-ID`；退避序列 1/2/4…≤30 s（假时钟）|
| T-FE-API-05 | 单元 | 45 s 无 heartbeat 触发 `reconnecting`；期间收到任何事件重置看门狗 |
| T-FE-API-06 | 单元 | binder：同 id 事件两次只插一次；乱序 seq 插入后有序；`run.progress` 晚于 `run.succeeded` 到达被丢弃 |
| T-FE-API-07 | 单元 | binder：`screen` 查询 pending 期间的事件被暂存并在 success 后回放 |
| T-FE-API-08 | 单元 | binder 对照表：每种事件类型至少一条断言其失效 / 补丁的键集合与契约表一致（快照）|
| T-FE-API-09 | 单元 | `gapMs > 8 min` 触发该剧本全量失效 |
| T-FE-API-10 | CI | 代码生成漂移检查 |
| T-FE-API-11 | 单元 | `document.hidden` 期间事件累积，可见后一次性应用 |
