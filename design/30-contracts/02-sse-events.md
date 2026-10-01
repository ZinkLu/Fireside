# 02 · SSE 事件流契约

端点：`GET /api/v1/channels/{id}/stream?as_seat=&branch=`，`text/event-stream`。一个打开的剧本页保持一条连接；断线由客户端以 `Last-Event-ID` 重连，服务端从环形缓冲（最近 500 条 / 10 分钟）补发。

线格式：

```
id: <ulid>
event: <name>
data: <json>
```

`data` 统一外层：`{ "ts": ISO, "channel_id", "branch_id"?, "act_id"?, "run_id"?, "payload": {...} }`。

## 事件清单

| event | payload | 触发 | as_seat 过滤 |
|---|---|---|---|
| `act.opened` | `Act + record (+ quote?)` | 开草稿 / redraft / 自动推进开幕（附本幕报价）| 角色视图不收 |
| `act.committed` | `Act` | 定稿 | 收（用于刷新稿纸）|
| `act.discarded` | `{act_id}` | 弃稿 | 收 |
| `run.started` | `Run` | | 收（去掉 plan 细节）|
| `run.progress` | `{cursor, phase_scope, round, seat_id}` | 每回合开始 | 收 |
| `run.awaiting_human` | `{seat_id, options}` | 轮到人类席位 | **只推给该席位或作者** |
| `run.succeeded` / `run.failed` / `run.cancelled` | `Run`（failed 含 `error`）| | 收 |
| `event.appended` | `Event` | 任何事件写入 | **仅当订阅席位 ∈ audience_seat_ids**；作者视图全收 |
| `subchannel.opened` | `SubChannel`（无事件）| | 成员或作者 |
| `subchannel.closed` | `{sub_channel, summary_event}` | | 摘要事件按 audience 推；sub_channel 本身仅成员或作者 |
| `summary.ready` | `Summary` | 总结生成完成 | 角色视图不收 |
| `candidate.decided` | `FactCandidate` | | 不收 |
| `conflict.resolved` | `Conflict` | | 不收 |
| `fact.created` / `fact.terminated` | `Fact` / `FactTermination` | 定稿物化、手写、上提 | 角色视图仅当 scope=common 或 known_by 含该角色 |
| `branch.created` | `Branch` | | 不收 |
| `branch.updated` | `Branch` | 改名 / 标番外 | 不收 |
| `canon.changed` | `{branch_id}` | | 收 |
| `reminder.raised` | `Reminder` | 事前 / 事后 | 不收 |
| `usage.updated` | `{act_usage, branch_usage, channel_usage}` | 每次模型调用后合并推送（≤1 次/秒）| 不收（角色视图不显示花费）|
| `seat.changed` | `Seat` | 换人 | 收 |
| `export.ready` | `ExportJob` | | 不收 |
| `import.progress` | `{job_id, done, total, stage}` | 导入是世界级事件，走 `GET /worlds/{id}/stream`（同格式）| — |
| `media.created` / `media.updated` / `media.archived` | `MediaAsset` / `{asset_id}` | 素材上传、生成落库、元数据改动、归档；世界级流 | `as_seat` 仅当素材可见 |
| `binding.changed` | `{target: {kind, id}, slot, old?: MediaBinding, new?: MediaBinding}` | 挂上 / 替换 / 取下 / 改谁看得见；世界级流 | `as_seat` 仅当 `known(new.knowledge, entity)`（插图按所属 fact）|
| `generation.progress` | `{job_id, status, stage, done, total}` | 作业推进（≤1 次/秒）；世界级流 | 不收 |
| `generation.succeeded` / `generation.failed` / `generation.cancelled` | `GenerationJob` | | 不收 |
| `heartbeat` | `{}` | 每 20 秒 | 收 |
| `stream.resync` | `{reason: evicted \| restarted}` | 客户端携带的 `Last-Event-ID` 已被环形缓冲淘汰或服务重启，补发不完整；客户端必须全量失效并重拉 | 收 |

## 顺序与幂等

- `event.appended` 的 `payload.seq` 与 `act_id` 构成幕内全序；客户端按 `(act 在 lineage 的位置, seq)` 插入并去重（同 id 幂等）。
- `run.*` 状态单调：客户端忽略比当前已知状态更早的转移。
- 重连补发保证**至少一次**，客户端必须幂等。

## 与查询缓存的对应（前端）

| 事件 | 失效 / 补丁 |
|---|---|
| `event.appended` | 补丁 `screen(branch)` 查询（追加），不重拉 |
| `run.*` | 补丁 `act(id).runs` |
| `summary.ready` `candidate.decided` `conflict.resolved` `reminder.raised` | 失效 `act(id)` |
| `act.committed` `branch.created` `branch.updated` `canon.changed` `act.opened` `act.discarded` | 失效 `timeline(channel)`、`channels` 列表 |
| `fact.*` | 失效 `facts(world, branch)`、`graph` |
| `usage.updated` | 补丁 `usage` |
| `seat.changed` | 失效 `seats(channel)` |
| `media.*` | 失效 `media(world, filters)`、`mediaAsset(id)`；`media.created` 且 `provenance.generation_id` → 补丁 `generation(id).output_asset_ids` |
| `binding.changed` | 失效 `bindings(target)`、`slots(channel, act)`；目标为 entity 时失效 `entities(world)` |
| `generation.*` | 补丁 `generation(id)`；`succeeded / failed` 失效 `generations(world)`、`usage`（全局）|
