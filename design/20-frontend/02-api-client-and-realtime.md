# 02 · API 客户端与实时连接

`@fireside/api-client` 负责请求与实时连接协议，`web/src/shared/api/realtime.ts` 负责查询缓存绑定。REST 与实时连接的权威契约在 `design/30-contracts/`（实时连接见 `02-realtime.md`）；本篇区分当前实现与需要补齐的行为。

## 1. 类型与客户端

`src/generated.ts` 由后端 OpenAPI 经 openapi-typescript 生成；`typedClient.ts` 使用 openapi-fetch 按路径推导参数、请求体和响应，作为 `FiresideClient.typed` 暴露，设置查询已接入。`src/types.ts` 仍保留现有手写 DTO 与字符串 ID，旧调用继续使用泛型 GET/POST；并未把所有调用一次性迁到生成客户端。`pnpm gen:api` 生成契约，`pnpm check:api` 检查漂移；负类型编译与运行时客户端测试见 07。

当前主要接口：

```ts
interface ClientOptions {
  baseUrl?: string; token?: string; asSeat?: string;
  fetch?: typeof fetch; timeoutMs?: number;
}
interface RequestInit_ {
  query?: Record<string, QueryValue | QueryValue[]>;
  body?: unknown; signal?: AbortSignal; headers?: Record<string, string>;
}
// GET/POST/PUT/PATCH/DELETE 使用调用方指定的 T，而非从路径推导。
GET<T = unknown>(path: string, init?: Omit<RequestInit_, 'body'>): Promise<T>;
POST<T = unknown>(path: string, init?: RequestInit_): Promise<T>;
withAsSeat(asSeat: string | undefined): FiresideClient;
```

默认 baseUrl 为 `/api/v1`，超时为 30 秒；创作助手派生 180 秒超时客户端。URL 编码 query，支持重复参数；asSeat 是实例维度，存在时写入所有请求的 `as_seat`。`path(template, params)` 可替换并编码路径参数；多数 web 调用直接组装已知 ID 路径。

## 2. 请求与错误

1. 请求设置 Accept；JSON body 设置 Content-Type；token 设置 Authorization: Bearer。
2. AbortController 处理请求 signal 与等待响应头的超时；当前 timer 在 fetch 返回后清理，读取响应体不在该超时窗口内。
3. 204/空响应返回 undefined；JSON 响应交给调用方指定的 T，不做运行时 DTO 验证。
4. JSON 错误映射 ApiError，保留 code/status/detail/errors/problem；HTML 错误页或无法解析的 JSON 为 C_PARSE，网络为 C_NETWORK，超时为 C_TIMEOUT。
5. 客户端不自动重试写请求；读请求由 Query 配置重试。实时连接遇 4400/4401/4403 关闭即结束，其他断线按退避重连。

`ApiError.code` 允许服务器新码；现有错误码数组不等于后端全部码的生成枚举。中文映射位于 web 的 `shared/i18n/errors.ts`，覆盖率仍需契约检查。

## 3. 上传与二进制

`upload(path, file, fields, {signal, fileField, onProgress})` 在提供进度回调时走 XHR，保持身份、错误和取消语义；其他场景仍可用 fetch + FormData。素材上传展示进度并允许取消。`blob(path, {signal, query})` 携带当前身份与视角取二进制。媒体 URL 由 `shared/api/useMediaUrl.ts` 处理：有 token 时复用共享 blob/object URL，无 token 时返回带当前 as_seat 的直接 URL。声音默认由用户操作触发播放。

共享 LRU 默认 32 项/64MiB，替代原先只限 200 项的草图；按 base URL、token、asSeat、路径及参数分键，同资产并发复用一次请求。活动引用保留 URL，空闲条目按最近使用与字节预算淘汰；未完成请求失去引用时取消，显式身份切换及身份失效时清库。多文件拖放仍不是现有上传入口。引用/淘汰/取消与 XHR 路径有 Node 回归，浏览器媒体权限组合尚未全部穷举。

## 4. 实时连接协议与生命周期

实现集中在 `src/realtime.ts`（D-067）：

- 一个标签页一条 WebSocket（`/api/v1/ws`），由 `web/src/shared/api/connection.ts` 的 `useRealtime()` 按当前身份共享；客人令牌变了就关掉旧连接换一条。`realtimeUrl(baseUrl, location.href)` 由 REST 的 baseUrl 推出地址（http→ws、https→wss）；Vite 开发代理已开 `ws: true`。
- 按需连接；第一条消息 `auth{token}`（浏览器 WebSocket 不能带请求头，令牌也不进 URL），`ready` 之后才发订阅。每个订阅单独携带 `as_seat`。
- 每个订阅记最后收到的帧 id（`lastEventId`）。断线按 1、2、4…秒退避，最多 30 秒并抖动 ±20%；重连认证后带各自游标重新订阅。4400/4401/4403 关闭时全部订阅以错误结束、不重连；某个订阅被拒只关掉它自己。
- 45 秒没有任何消息（含服务端心跳）由看门狗断开，随后重连。
- 服务端 `resync` 或「重连时没有游标可带」都合成一个 `stream.resync` 交给订阅者；超过 8 分钟的重连间隔另外触发查询失效。
- `subscribe(rt, channelId, {asSeat}, …)` / `subscribeWorld(rt, worldId, …)` 保留原有的类型化事件回调；`Subscription.close()` 发 `unsubscribe`；切换 `(channelId, asSeat)` 关闭旧订阅并建立新订阅，连接不重建。
- 创作助手：`streamAuthoringMessage(client, rt, sessionId, body, onEvent, {replyId, signal})` 先订阅对话再发 `authoring.send`；`followAuthoringReply` 接上已在生成的回复；中止只停止等待，服务端照常生成。断线恢复先看订阅快照，补不齐时重读 `GET /authoring/sessions/{id}` 的 `latest_reply`（见 30-contracts/02 §创作助手回复）。

订阅状态在收到 `subscribed` 后进入 open，不等待第一个业务事件。追加事件通过 16ms 定时窗口合并；客户端没有显式按 Page Visibility 后台积累、前台恢复后一次应用的调度器，不能把浏览器对定时器的自然限速当作该策略。

## 5. 当前事件 → 缓存绑定

| 事件 | 当前 binder 行为 |
|---|---|
| event.appended | 按 act/seq/id 批量插入当前视角 screen 缓存；已回滚 run 的正文拒绝入缓冲/缓存；幕不存在时失效 screen；失效事件图；request 另失效 requests |
| run.started/succeeded/failed/cancelled | 合并 act.runs（这四类经 rank 检查）；终态清 awaiting/progress；失败/取消移除本 run 稿纸事件，summary 阶段失败保留正文 |
| run.progress | 通过终态与当前活动 run 归属检查后写 runProgress、清同 run awaiting |
| run.awaiting_human | 通过终态与归属检查后写 awaiting；不接受旧 run 覆盖新 run 等待 |
| summary.ready/candidate.decided/conflict.resolved/reminder.raised | 失效 act 与 conflicts |
| subchannel.opened/closed | 失效 act/subChannel；closed 有 summary_event 时插入稿纸、失效事件图 |
| act.opened/committed/discarded | 失效 screen、eventGraph、timeline、channels、相关 act |
| branch.created/updated、canon.changed | 失效 eventGraph、timeline、channels |
| fact.created/terminated | 失效 facts、graph、fact 详情 |
| usage.updated | 当前载荷是增量通知；失效 usage 和相关 act，由服务端重新计算累计 |
| seat.changed | 失效 seats/eventGraph；当前席位任何占据者变化均复核 owner/guest 身份，包括换给另一 human |
| export.ready | 失效 export 查询 |
| media/binding/generation | 失效素材、挂载、slots、entities、生成任务等相关键 |
| voice.changed | 失效 `voiceLines(channel)`；配音状态不再每 1.5 秒轮询 |
| stream.resync（客户端合成） | 当前整体 invalidateQueries，范围比单剧本更广 |

剧本订阅保留最近 2000 个信封 ID 做去重。screen 另有 `(channelId, asSeat)` 级最多 300 条 recent 事件；查询成功后回放以弥补请求与事件同时到达的竞态。追加事件在 16ms 窗口内批量发布，5000 个乱序追加信封的 QueryClient 回归验证一次 screen 写入；非追加消息先冲刷批次，卸载清定时器、待处理事件和该视角缓冲。

## 6. 已知差距与必须保留的验收

| 目标/风险 | 当前实现与检查边界 |
|---|---|
| AC-FE-STAGE-08：失败/取消/重推后的正文不得复活 | 回滚 run 墓碑、recent 清理与 act 重推清理已实现；真实 QueryClient 覆盖旧快照/迟到追加/查询成功回放；summary 阶段失败保留已演正文。浏览器故障/取消/重连用例已建立 |
| run 状态单调（queued < running/awaiting < terminal） | 终态及 run 归属保护已覆盖 progress/awaiting；旧 run 完成不会清新 run 状态。可控序列有回归，仍保留扩大乱序组合的目标 |
| D-032：角色切换旧流及旧查询不污染新视角 | recent、screen 与派生状态按完整视角分开；切换关闭旧订阅并清缓冲/媒体/查询。快速切换与所有在飞 mutation 不等于已穷举 |
| 缺失幕/血统事件触发正确重取 | 纯函数拒绝不在屏幕/指定血统中的幕，binder 使 screen 失效；窗口页与 focus 使用独立键，后端 HTTP 回归验证血统裁剪；更广随机分支序列仍可增加 |
| seat.changed 与刷新后的席位归属 | owner/guest 渲染前校验、换 Agent/另一 human 的浏览器回归已补，见 06；多标签和全部删除/过期时序未穷举 |
| 实时推送与性能 | 16ms 定时批处理及 5000 条验证已补；rAF/显式后台缓冲和未知载荷运行时校验仍未实现 |

已验证部分与保留的覆盖边界应分开记录，构建或样例推演不能替代事件序列回归。

## 7. 长任务与费用状态

`pollTask` 提供轮询工具；Web 当前任务状态组件直接用 Query 定时重取：通用任务约 2 秒、导出约 1.5 秒、导入/素材生成约 2 秒，进入终态后停轮询。导入审阅同时订阅世界话题的 import.progress，推送会让进度更快失效更新。稿纸配音不再轮询，靠 `voice.changed`。

原目标“优先推送，连续重连失败后才降级轮询”尚未实现；当前是实时推送与轮询并用。后续若调整，必须保留断流时任务最终状态、取消与错误可达，不能只删轮询。预算失败需显示真实终态、保留方向和已确认内容，未知价格不得呈现为免费；预算细节仍以服务端执行结果为准，前端专项回归待补。

## 8. 验证范围

保留认证顺序/as_seat、致命关闭不重连、心跳看门狗、退避后带游标重新订阅、事件去重/乱序、pending 回放、回滚后不复活、run 单调、失效键映射、角色切换、助手回复的快照与重读恢复以及代码生成漂移等用例（T-FE-API、T-FE-RT、T-FE-CON）。已有生成客户端、真实 QueryClient、上传/媒体和浏览器恢复测试。Binder 按剧本/视角/幕独立保存最新 run 身份，采用 kernel 单调 RunId 的创建顺序；即使 ActDetail 尚未缓存、HTTP 返回旧快照或旧 started 较晚映射，也不能退回上一 run。连接协议由 `api-client/src/realtime.test.mjs`（替身 WebSocket + 模拟计时器）与 `authoring.test.mjs` 覆盖。具体文件与运行方法见 [07-testing.md](07-testing.md)。
