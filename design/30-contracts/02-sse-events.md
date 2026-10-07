# 02 · SSE 事件流契约

本页于 2026-10-07 对齐当前 `fireside_server/sse_mapping.py`、`routers/stream.py`、`sse.py` 与前端 `shared/api/realtime.ts` / `streamCache.ts`。先列实际传输载荷与缓存行为，再保留尚未完成的契约目标；前端手写类型不作为服务端已经发送完整实体的依据。

端点为 `GET /api/v1/channels/{id}/stream?as_seat=` 与 `GET /api/v1/worlds/{id}/stream?as_seat=`，响应为 `text/event-stream`；两端点的 `as_seat` 均可省略。剧本流按 channel 订阅，**当前服务端没有 `branch` 参数或按分支过滤**；客户端 `SubscribeOptions.branch` 虽会作为查询参数发送，不能据此假定收到的事件属于单条线。角色视角在连接建立时裁决，再逐帧按受众过滤。

一个打开的剧本页保持一条剧本连接；世界资料、素材和导入页面按需另订阅世界流。前端使用 fetch + ReadableStream，以便携带 Authorization；通过 `Last-Event-ID` 重连，退避从 1 秒递增至 30 秒并带 ±20% 抖动，4xx 停止重连。服务端每 topic 缓存默认最近 500 条 / 10 分钟；旧游标无法补齐时发 `stream.resync`。

线格式：

```text
id: sse_<ulid>
event: <name>
data: <json>
```

剧本流外层为 `{ts, channel_id, branch_id?, act_id?, run_id?, payload}`，世界流使用 `world_id` 代替 `channel_id`。可选 id 只在 mapper 明确设置时出现；不要从 payload 中存在相同字段推断外层也有该字段。客户端把 SSE 帧 id 加到解析后的 `data.id`，用于连接内去重。heartbeat 不含 id。

## 事件清单（当前载荷）

| event | payload | 触发 / topic | 角色视图过滤 |
|---|---|---|---|
| `act.opened` | `{act, record, reason}`，**不含 quote** | 开草稿 / redraft / 自动推进；channel | 不收 |
| `act.committed` | `Act` | 定稿；channel | 收 |
| `act.discarded` | `{act_id}` | 弃稿；channel | 收 |
| `run.started` | `Run`；查不到时 `{id}` | channel | 收；移除 `plan`、`usage` |
| `run.progress` | `{cursor: {phase_index, round, seat_id}, phase_scope, round, seat_id}` | 每回合推进；channel | 收 |
| `run.awaiting_human` | `{seat_id, options}` | 轮到人类席位；channel | 仅该席位或作者 |
| `run.succeeded` / `run.failed` / `run.cancelled` | `Run`（failed 可含 `error`）；查不到时 `{id}` | channel | 收；移除 `plan`、`usage` |
| `event.appended` | `Event` DTO | 事件写入；channel | 仅订阅席位在 `audience_seat_ids` 中；作者全收 |
| `subchannel.opened` | `SubChannel`，不含事件 | channel | 成员或作者 |
| `subchannel.closed` | `{sub_channel, summary_event}` | channel | 成员或摘要受众；非成员收到的 `sub_channel=null` |
| `summary.ready` | `Summary`（记录不存在时 null） | channel | 不收 |
| `candidate.decided` | `{candidate_id, status}` | channel，外层带 `act_id` | 不收 |
| `conflict.resolved` | `{conflict_id, choice}` | channel，外层带 `act_id` | 不收 |
| `fact.created` / `fact.terminated` | `{fact_id, layer, termination_id}`；created 的 termination_id 为 null，terminated 的 layer 为 null | 世界流；有 channel_id 时也发剧本流 | `knowledge.scope=common` 或 `known_by` 包含该角色 |
| `branch.created` / `branch.updated` | `Branch` | channel | 不收 |
| `canon.changed` | `{branch_id}` | channel | 收 |
| `reminder.raised` | `{reminder_id}` | channel，外层带 `act_id` | 不收 |
| `usage.updated` | `{act_id, branch_id, cost_usd_micros}`，为本次调用信息，不是三层累计用量 | 仅有 channel_id 的调用；同 topic/name 最多每秒发一次 | 不收 |
| `seat.changed` | `{id, occupant: {kind}}`，席位查不到时 occupant 为 null | channel | 收 |
| `export.ready` | `{export_id, status}` | 有 channel_id 时走剧本流，否则世界流 | 不收 |
| `import.progress` | `{job_id, done, total, stage}` | 有 world_id 时走世界流 | 不收 |
| `media.created` / `media.updated` / `media.archived` | `{asset_id}` | 有 world_id 时仅世界流 | 作者全收；角色仅收其可见素材 |
| `binding.changed` | `{target: {kind, id}, slot, old, new}`；old/new 为绑定 id 或 null | 仅世界流 | 作者全收；角色至少能看到旧、新绑定之一才收，不可见的一侧置 null |
| `generation.progress` | `{world_id, job_id, status, stage, done, total}` | 世界流；当前 mapper 未设置合并节流 | 不收 |
| `generation.succeeded` / `generation.cancelled` | `{world_id, job_id}` | 世界流 | 不收 |
| `generation.failed` | `{world_id, job_id, error_code}` | 世界流 | 不收 |
| `heartbeat` | `{}` | 连接空闲时默认每 20 秒；不进入补发缓冲 | 收 |
| `stream.resync` | `{reason: evicted \| restarted}` | Last-Event-ID 无法在缓冲中定位；客户端全量失效并重拉 | 收 |

`usage.updated` 当前使用节流：窗口内后续通知可能被跳过，不累计被跳过调用的金额，也没有窗口结束后的补发。消费者必须重新查询账本，不能把 SSE 的 `cost_usd_micros` 逐条相加当作准确累计费用。世界级媒体用量也没有通过此 channel 通知完整覆盖。

## 素材与绑定的过滤范围

`media.*` 与 `binding.changed` 不复制到剧本流；角色要接收这些通知，必须订阅对应世界流。剧本路由通过 `ensure_view_channel` 拒绝受限视角订阅另一部剧本；世界路由解析视角后直接订阅 world topic，目前没有在路由入口另做世界归属检查。素材 mapper 只为目标世界内各剧本的席位计算权限，并按连接的 `(seat_id, entity_id)` 匹配；另一世界的席位或不匹配的角色不能收到该世界的素材、绑定通知。这个过滤范围不代替其他世界事件各自的受众规则。

权限计算采用席位所属剧本的 `canon_branch_id`，优先使用该线的 `draft_act_id`，否则使用 `tip_act_id`，再取该幕的完整血统。它不采用客户端当前选择的分支或幕；主线没有当前幕时血统为空。可见素材包括实体画像，以及符合目标范围和 knowledge 的绑定：channel 目标限本剧本，act 目标限上述血统，fact 目标须在该角色沿此血统知道的有效事实中，其余绑定按 `common` 或 `known_by` 判断。仅上传、尚未成为角色可见画像或绑定的素材不会向该角色发送 `media.created`。

`binding.changed` 先检查目标范围，再分别使用事件保存的旧、新 knowledge 判断两侧可见性，因此删除旧绑定后仍能发送撤除通知。角色原来可见、新绑定变为秘密时会收到 `{old: 可见旧绑定id, new: null}`；两侧均不可见时不发送帧，也不暴露绑定 id 或 knowledge 名单。作者收到完整的旧、新 id；`generation.*` 仍只发作者。

素材权限在领域事件映射时计算，缓冲重放沿用该帧保存的权限；连接视角与已缓冲帧的权限不会在每次重放时重新查询。上述通知是查询失效信号，客户端收到后应按自己的视角重新获取素材或绑定。

## 顺序与幂等

当前广播器以单个后台任务按队列处理领域事件，映射时现查数据库补全实体；载荷是映射时的记录快照，未必是事件产生瞬间的完整状态。重连在缓冲范围内补发，超范围要求 resync，不提供无限历史重放。

前端剧本连接按最近 2000 个帧 id 去重，`event.appended` 每 16ms 合批；事件按 id 幂等插入并按幕位置/seq 排序。最近事件缓冲按 `(channel, asSeat)` 隔离，查询旧快照返回后重放；切换身份或卸载时清理对应范围。

`streamCache.ts` 为每个 run 记录终态和回滚标记：终态后迟到的 progress / awaiting 不能恢复忙碌或等待状态，旧 run 的通知不能覆盖同幕新 run；失败/取消同步删除 screen 与 recent 缓冲中的回滚事件，重放和迟到追加也受回滚标记约束。总结阶段失败保留已演出事件。真实 QueryClient 回归及浏览器失败/重连场景已覆盖这些修复。

仍需演进的契约：同等级不同终态的乱序覆盖仍未穷举验证、开幕通知携带报价、缩减载荷的完整刷新协议、生成进度节流、用量通知的最终刷新与跨 topic 覆盖。当前只承诺本表实际发送字段，不能逐帧累加费用或假设缺失实体已包含在载荷中。

## 与查询缓存的对应（当前前端）

| 事件 | 当前失效 / 补丁 |
|---|---|
| `event.appended` | 补丁已加载的 `screen(channel, branch, asSeat)`；没有命中可插入快照时失效 screen；失效 eventGraph，request 另失效 requests |
| `run.*` | 生命周期尝试合并 `act(id).runs`，缺 id/status 时失效；终态另失效 act 与 eventGraph；progress / awaiting 写独立状态缓存，并受 run 终态与同幕当前 run 身份检查约束 |
| `summary.ready` `candidate.decided` `conflict.resolved` `reminder.raised` | 失效 act 与 conflicts |
| `subchannel.opened` / `subchannel.closed` | 失效 act、subChannel；closed 的摘要可补入 screen，并失效 eventGraph |
| `act.committed` `act.opened` `act.discarded` | 失效 screen、eventGraph、timeline、channels、对应 act |
| `branch.created` `branch.updated` `canon.changed` | 失效 eventGraph、timeline、channels |
| `fact.*` | 失效 facts、graph、fact；世界流使用世界范围的查询键 |
| `usage.updated` | **失效 channel usage 后重取**；当前 act_id 在 payload 中，不能把外层 act_id 的可选刷新当成每次必然发生 |
| `seat.changed` | 失效 seats、eventGraph；当前人类席位失去占据资格时通知上层 |
| `export.ready` | 剧本流 binder 失效 export；世界流 binder 当前未处理此事件 |
| `media.*` | 世界流失效 `media(world)`；不补丁完整 asset / generation 实体 |
| `binding.changed` | 作者与有权限的角色收到后，世界流失效 bindings、entities(world)、eventGraph；slots 刷新覆盖仍需完善 |
| `generation.*` | 失效 `generations(world)`；终态另失效 `media(world)`，尚未统一刷新全局 usage |
| `import.progress` | 失效对应 import 查询。ImportPage 已直接调用 subscribeWorld，并在 uploaded / parsing / accepting 状态持续每 2 秒轮询，不是仅断线时轮询 |
| `stream.resync` | 全量失效查询并重拉 |

实体详情、绑定槽位、费用和跨 topic 终态刷新仍应按上述目标补齐；当前以失效通知为主，不应依赖未发送的完整实体进行本地补丁。
