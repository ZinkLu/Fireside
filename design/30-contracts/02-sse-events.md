# 02 · SSE 事件流契约

本页于 2026-10-04 对齐当前 `fireside_server/sse_mapping.py`、`routers/stream.py`、`sse.py` 与前端 `shared/api/realtime.ts`。先列实际传输载荷与缓存行为，再保留尚未完成的契约目标；前端手写类型不作为服务端已经发送完整实体的依据。

端点为 `GET /api/v1/channels/{id}/stream?as_seat=` 与 `GET /api/v1/worlds/{id}/stream`，响应为 `text/event-stream`。剧本流按 channel 订阅，**当前服务端没有 `branch` 参数或按分支过滤**；客户端 `SubscribeOptions.branch` 虽会作为查询参数发送，不能据此假定收到的事件属于单条线。角色视角在连接建立时裁决，再逐帧按受众过滤。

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
| `media.created` / `media.updated` / `media.archived` | `{asset_id}` | 世界流 | **当前全部作者专用** |
| `binding.changed` | `{target: {kind, id}, slot, old, new}`；old/new 为绑定 id 或 null | 世界流 | **当前全部作者专用** |
| `generation.progress` | `{world_id, job_id, status, stage, done, total}` | 世界流；当前 mapper 未设置合并节流 | 不收 |
| `generation.succeeded` / `generation.cancelled` | `{world_id, job_id}` | 世界流 | 不收 |
| `generation.failed` | `{world_id, job_id, error_code}` | 世界流 | 不收 |
| `heartbeat` | `{}` | 连接空闲时默认每 20 秒；不进入补发缓冲 | 收 |
| `stream.resync` | `{reason: evicted \| restarted}` | Last-Event-ID 无法在缓冲中定位；客户端全量失效并重拉 | 收 |

`usage.updated` 当前使用节流：窗口内后续通知可能被跳过，不累计被跳过调用的金额，也没有窗口结束后的补发。消费者必须重新查询账本，不能把 SSE 的 `cost_usd_micros` 逐条相加当作准确累计费用。世界级媒体用量也没有通过此 channel 通知完整覆盖。

## 顺序与幂等

当前广播器以单个后台任务按队列处理领域事件，映射时现查数据库补全实体；载荷是映射时的记录快照，未必是事件产生瞬间的完整状态。重连在缓冲范围内补发，超范围要求 resync，不提供无限历史重放。

前端剧本连接按最近 2000 个帧 id 去重，稿纸事件按事件 id 幂等插入；同时暂存最近 300 个事件，查询旧快照返回后重放。Run 合并使用 `queued=0`、`running/awaiting_human=1`、终态=2 的等级，阻止低等级覆盖高等级。

以下仍是必须满足、尚未完成验收的目标：

- `(幕在线上的位置, event.seq)` 应确定显示全序；跨分支、乱序、查询并发与重连下都要保持同样结果，不能只验证追加成功。
- 终态后迟到的 `run.progress` / `run.awaiting_human` 不得恢复忙碌或等待状态；同等级的不同终态也应有明确处理。目前等级判断只包围 Run 实体合并，尚未覆盖全部进度和等待状态。
- run 失败或取消后，应同步清除该 run 在稿纸与近期事件缓冲中的内容，避免旧查询完成后的重放把回滚事件带回；总结阶段失败应保留已演出事件。当前稿纸删除逻辑与 recent 缓冲尚未完整联动。
- 角色可见素材 / 绑定变化的实时通知仍待补齐。目标是依据目标可见性和 knowledge 过滤后投递，而不是把当前 `AUTHOR_ONLY` 当成最终产品要求。
- 开幕报价随通知提供、完整实体载荷或明确的刷新协议、生成进度节流、准确的用量通知与最终刷新仍需完成接口演进及验收；当前缩减载荷只承诺本表字段。

## 与查询缓存的对应（当前前端）

| 事件 | 当前失效 / 补丁 |
|---|---|
| `event.appended` | 补丁已加载的 `screen(channel, branch, asSeat)`；没有命中可插入快照时失效 screen；失效 eventGraph，request 另失效 requests |
| `run.*` | 生命周期尝试合并 `act(id).runs`，缺 id/status 时失效；终态另失效 act 与 eventGraph；progress / awaiting 写独立状态缓存 |
| `summary.ready` `candidate.decided` `conflict.resolved` `reminder.raised` | 失效 act 与 conflicts |
| `subchannel.opened` / `subchannel.closed` | 失效 act、subChannel；closed 的摘要可补入 screen，并失效 eventGraph |
| `act.committed` `act.opened` `act.discarded` | 失效 screen、eventGraph、timeline、channels、对应 act |
| `branch.created` `branch.updated` `canon.changed` | 失效 eventGraph、timeline、channels |
| `fact.*` | 失效 facts、graph、fact；世界流使用世界范围的查询键 |
| `usage.updated` | **失效 channel usage 后重取**；当前 act_id 在 payload 中，不能把外层 act_id 的可选刷新当成每次必然发生 |
| `seat.changed` | 失效 seats、eventGraph；当前人类席位失去占据资格时通知上层 |
| `export.ready` | 剧本流 binder 失效 export；世界流 binder 当前未处理此事件 |
| `media.*` | 世界流失效 `media(world)`；不补丁完整 asset / generation 实体 |
| `binding.changed` | 世界流失效 bindings、entities(world)、eventGraph；角色视图当前收不到此通知，slots 刷新覆盖仍需完善 |
| `generation.*` | 失效 `generations(world)`；终态另失效 `media(world)`，尚未统一刷新全局 usage |
| `import.progress` | 失效对应 import 查询。ImportPage 已直接调用 subscribeWorld，并在 uploaded / parsing / accepting 状态持续每 2 秒轮询，不是仅断线时轮询 |
| `stream.resync` | 全量失效查询并重拉 |

实体详情、绑定槽位、费用和跨 topic 终态刷新仍应按上述目标补齐；当前以失效通知为主，不应依赖未发送的完整实体进行本地补丁。
