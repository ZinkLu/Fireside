# 02 · API 客户端与实时流

`@fireside/api-client` 负责请求与流协议，`web/src/shared/api/realtime.ts` 负责查询缓存绑定。REST/SSE 的权威契约在 `design/30-contracts/`；本篇区分当前实现与需要补齐的行为。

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
5. 客户端不自动重试写请求；读请求由 Query 配置重试。SSE 4xx 结束连接，其他断流按退避重连。

`ApiError.code` 允许服务器新码；现有错误码数组不等于后端全部码的生成枚举。中文映射位于 web 的 `shared/i18n/errors.ts`，覆盖率仍需契约检查。

## 3. 上传与二进制

`upload(path, file, fields, {signal, fileField, onProgress})` 在提供进度回调时走 XHR，保持身份、错误和取消语义；其他场景仍可用 fetch + FormData。素材上传展示进度并允许取消。`blob(path, {signal, query})` 携带当前身份与视角取二进制。媒体 URL 由 `shared/api/useMediaUrl.ts` 处理：有 token 时复用共享 blob/object URL，无 token 时返回带当前 as_seat 的直接 URL。声音默认由用户操作触发播放。

共享 LRU 默认 32 项/64MiB，替代原先只限 200 项的草图；按 base URL、token、asSeat、路径及参数分键，同资产并发复用一次请求。活动引用保留 URL，空闲条目按最近使用与字节预算淘汰；未完成请求失去引用时取消，显式身份切换及身份失效时清库。多文件拖放仍不是现有上传入口。引用/淘汰/取消与 XHR 路径有 Node 回归，浏览器媒体权限组合尚未全部穷举。

## 4. SSE 协议与生命周期

实现集中在 `src/sse.ts`：

- fetch + ReadableStream，不用 EventSource；携带 Authorization、as_seat 与 Last-Event-ID。
- 解析 id/event/data、多行 data、CRLF/分块和注释；缺 event 名按 message 处理。服务端业务类型当前由手写 union 表达。
- 断流/网络失败按 1、2、4…秒退避，最多 30 秒并抖动 ±20%；4xx 置 closed。
- 45 秒无数据由看门狗中断，随后重连；收到字节刷新活动时间。
- `close()` 中止连接；切换 `(channelId, asSeat, client)` 关闭旧订阅并建立新订阅。
- 世界流使用同一协议；世界页、当前线 Wiki 与导入审阅等消费者按生命周期订阅。

当前 state 在响应成功并取得流时进入 open，不等待第一个业务事件。服务端 `stream.resync` 及超过 8 分钟的重连间隔触发查询失效。追加事件通过 16ms 定时窗口合并；客户端没有显式按 Page Visibility 后台积累、前台恢复后一次应用的调度器，不能把浏览器对定时器的自然限速当作该策略。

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
| stream.resync | 当前整体 invalidateQueries，范围比单剧本更广 |
| heartbeat | 不修改业务缓存 |

剧本订阅保留最近 2000 个信封 ID 做去重。screen 另有 `(channelId, asSeat)` 级最多 300 条 recent 事件；查询成功后回放以弥补请求与事件同时到达的竞态。追加事件在 16ms 窗口内批量发布，5000 个乱序追加信封的 QueryClient 回归验证一次 screen 写入；非追加消息先冲刷批次，卸载清定时器、待处理事件和该视角缓冲。

## 6. 已知差距与必须保留的验收

| 目标/风险 | 当前实现与检查边界 |
|---|---|
| AC-FE-STAGE-08：失败/取消/重推后的正文不得复活 | 回滚 run 墓碑、recent 清理与 act 重推清理已实现；真实 QueryClient 覆盖旧快照/迟到追加/查询成功回放；summary 阶段失败保留已演正文。浏览器故障/取消/重连用例已建立 |
| run 状态单调（queued < running/awaiting < terminal） | 终态及 run 归属保护已覆盖 progress/awaiting；旧 run 完成不会清新 run 状态。可控序列有回归，仍保留扩大乱序组合的目标 |
| D-032：角色切换旧流及旧查询不污染新视角 | recent、screen 与派生状态按完整视角分开；切换关闭旧订阅并清缓冲/媒体/查询。快速切换与所有在飞 mutation 不等于已穷举 |
| 缺失幕/血统事件触发正确重取 | 纯函数拒绝不在屏幕/指定血统中的幕，binder 使 screen 失效；窗口页与 focus 使用独立键，后端 HTTP 回归验证血统裁剪；更广随机分支序列仍可增加 |
| seat.changed 与刷新后的席位归属 | owner/guest 渲染前校验、换 Agent/另一 human 的浏览器回归已补，见 06；多标签和全部删除/过期时序未穷举 |
| SSE 与性能 | 16ms 定时批处理及 5000 条验证已补；rAF/显式后台缓冲和未知载荷运行时校验仍未实现 |

已验证部分与保留的覆盖边界应分开记录，构建或样例推演不能替代事件序列回归。

## 7. 长任务与费用状态

`pollTask` 提供轮询工具；Web 当前任务状态组件直接用 Query 定时重取：通用任务约 2 秒、导出约 1.5 秒、导入/素材生成约 2 秒，进入终态后停轮询。导入审阅同时订阅世界流的 import.progress，SSE 会让进度更快失效更新。

原目标“优先流，连续重连失败后才降级轮询”尚未实现；当前是 SSE 与轮询并用。后续若调整，必须保留断流时任务最终状态、取消与错误可达，不能只删轮询。预算失败需显示真实终态、保留方向和已确认内容，未知价格不得呈现为免费；预算细节仍以服务端执行结果为准，前端专项回归待补。

## 8. 验证范围

保留解析分片/多行、鉴权/as_seat、错误映射、心跳、退避续传、事件去重/乱序、pending 回放、回滚后不复活、run 单调、失效键映射、角色切换与代码生成漂移等用例（T-FE-API、T-FE-SSE、T-FE-CON）。已有生成客户端、真实 QueryClient、上传/媒体和浏览器恢复测试。Binder 按剧本/视角/幕独立保存最新 run 身份，采用 kernel 单调 RunId 的创建顺序；即使 ActDetail 尚未缓存、HTTP 返回旧快照或旧 started 较晚映射，也不能退回上一 run。尚没有解析器全部分片/心跳边界的独立测试。具体文件与运行方法见 [07-testing.md](07-testing.md)。
