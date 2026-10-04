# 02 · API 客户端与实时流

`@fireside/api-client` 负责请求与流协议，`web/src/shared/api/realtime.ts` 负责查询缓存绑定。REST/SSE 的权威契约在 `design/30-contracts/`；本篇区分当前实现与需要补齐的行为。

## 1. 类型与客户端

当前 `src/types.ts` 手写契约 DTO 和字符串 ID；`src/errors.ts` 手写错误码及 ApiError。没有 `generated/schema.d.ts` 或 `openapi-typescript` 生成链路。类型生成和漂移检查仍是 A8 / D-016 的工程目标，见 00 与 07。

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

当前 `upload(path, file, fields, {signal, fileField})` 用 fetch + FormData；无 XHR 上传进度回调。`blob(path, {signal, query})` 携带当前身份与视角取二进制。媒体 URL 由 `shared/api/useMediaUrl.ts` 处理：有 token 时取 blob、创建 object URL，卸载或身份变化时撤销；无 token 时返回带当前 as_seat 的直接 URL。声音默认由用户操作触发播放。

原设计的跨组件 LRU（最多 200 项）、相同资产复用 blob、多文件拖放及上传进度还未实现。现有生命周期撤销不能当作已经实现共享缓存。任何增加缓存的工作仍必须按身份/视角隔离，防止切换后复用受限字节。

## 4. SSE 协议与生命周期

实现集中在 `src/sse.ts`：

- fetch + ReadableStream，不用 EventSource；携带 Authorization、as_seat 与 Last-Event-ID。
- 解析 id/event/data、多行 data、CRLF/分块和注释；缺 event 名按 message 处理。服务端业务类型当前由手写 union 表达。
- 断流/网络失败按 1、2、4…秒退避，最多 30 秒并抖动 ±20%；4xx 置 closed。
- 45 秒无数据由看门狗中断，随后重连；收到字节刷新活动时间。
- `close()` 中止连接；切换 `(channelId, asSeat, client)` 关闭旧订阅并建立新订阅。
- 世界流使用同一协议；世界页、当前线 Wiki 与导入审阅等消费者按生命周期订阅。

当前 state 在响应成功并取得流时进入 open，不等待第一个业务事件。服务端 `stream.resync` 及超过 8 分钟的重连间隔触发查询失效。客户端尚未实现后台标签页积累、前台恢复后批处理。

## 5. 当前事件 → 缓存绑定

| 事件 | 当前 binder 行为 |
|---|---|
| event.appended | 按 act/seq/id 插入当前视角的所有 screen 缓存；幕不存在时失效 screen；失效事件图；request 另失效 requests |
| run.started/succeeded/failed/cancelled | 合并 act.runs（这四类经 rank 检查）；终态清 awaiting/progress；失败/取消移除本 run 稿纸事件，summary 阶段失败保留正文 |
| run.progress | 写 runProgress、清 awaiting；当前未做 run 终态或归属检查 |
| run.awaiting_human | 写 awaiting；当前未做终态检查 |
| summary.ready/candidate.decided/conflict.resolved/reminder.raised | 失效 act 与 conflicts |
| subchannel.opened/closed | 失效 act/subChannel；closed 有 summary_event 时插入稿纸、失效事件图 |
| act.opened/committed/discarded | 失效 screen、eventGraph、timeline、channels、相关 act |
| branch.created/updated、canon.changed | 失效 eventGraph、timeline、channels |
| fact.created/terminated | 失效 facts、graph、fact 详情 |
| usage.updated | 当前载荷是增量通知；失效 usage 和相关 act，由服务端重新计算累计 |
| seat.changed | 失效 seats/eventGraph；当前席位 occupant.kind 不再 human 时回调退出/重验访客 |
| export.ready | 失效 export 查询 |
| media/binding/generation | 失效素材、挂载、slots、entities、生成任务等相关键 |
| stream.resync | 当前整体 invalidateQueries，范围比单剧本更广 |
| heartbeat | 不修改业务缓存 |

剧本订阅保留最近 2000 个信封 ID 做去重。screen 另有 channel 级最多 300 条 recent 事件；screen 查询成功后回放以弥补请求与事件同时到达的竞态。当前实现每事件立即应用，不是按帧合并同一查询键。

## 6. 已知差距与必须保留的验收

| 目标/风险 | 当前差距与检查方法 |
|---|---|
| AC-FE-STAGE-08：失败/取消/重推后的正文不得复活 | recent 缓冲未随 run 回滚清除。已确认最小序列：append → failed → 权威空 screen → replayRecent，旧事件重新出现。需要删除或墓碑化回滚事件，并覆盖再次查询/重连 |
| run 状态单调（queued < running/awaiting < terminal） | rank 只覆盖四类 run 事件；迟到 progress/awaiting 仍能污染派生缓存。须按 run 归属和终态拒绝迟到状态 |
| D-032：角色切换旧流及旧查询不污染新视角 | close/clear 已有；recent 当前按 channel 而非完整视角键保存，仍须验证快速切换、卸载清理与在飞请求 |
| 缺失幕/血统事件触发正确重取 | 当前 screen 插入只校验幕是否存在；需要未知幕、分支切换及 lineage 边界回归 |
| seat.changed 与刷新后的席位归属 | 当前未完整覆盖换给另一 human、删除和拥有者刷新恢复，见 06 |
| SSE 与性能 | 保留 requestAnimationFrame 批处理、后台标签页缓冲、未知事件/契约违规检测；尚未落实 |

这些是实现欠账，不因已有构建或样例推演通过而视为完成。

## 7. 长任务与费用状态

`pollTask` 提供轮询工具；Web 当前任务状态组件直接用 Query 定时重取：通用任务约 2 秒、导出约 1.5 秒、导入/素材生成约 2 秒，进入终态后停轮询。导入审阅同时订阅世界流的 import.progress，SSE 会让进度更快失效更新。

原目标“优先流，连续重连失败后才降级轮询”尚未实现；当前是 SSE 与轮询并用。后续若调整，必须保留断流时任务最终状态、取消与错误可达，不能只删轮询。预算失败需显示真实终态、保留方向和已确认内容，未知价格不得呈现为免费；预算细节仍以服务端执行结果为准，前端专项回归待补。

## 8. 验证范围

保留解析分片/多行、鉴权/as_seat、错误映射、心跳、退避续传、事件去重/乱序、pending 回放、回滚后不复活、run 单调、失效键映射、角色切换与代码生成漂移等用例（T-FE-API、T-FE-SSE、T-FE-CON）。当前没有这些领域的持续前端测试文件；现有纯函数测试和执行方法见 [07-testing.md](07-testing.md)。
