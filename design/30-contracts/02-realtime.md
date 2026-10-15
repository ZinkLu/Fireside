# 02 · 实时连接契约（WebSocket）

本页于 2026-10-14 对齐 `fireside_server/realtime.py`、`realtime_protocol.py`、`broadcaster.py`、`frame_mapping.py`、`authoring_replies.py`（2026-10-15 补 `block_drafts.py`）与前端 `@fireside/api-client` 的 `realtime.ts` / `authoring.ts`、`web/src/shared/api/realtime.ts` / `streamCache.ts`。先列实际传输与恢复行为，再保留尚未完成的契约目标。原先的三条 SSE（剧本流、世界流、创作助手的 POST 流）已由这一条连接取代（D-067）。

## 连接

端点 `GET /api/v1/ws`（WebSocket 升级）。**一个浏览器标签页一条连接**，多路复用这个标签页的全部订阅：剧本（`channel`）、世界（`world`）、创作助手对话（`authoring`）。连接按需建立；同一标签页只有一个身份，客人令牌变了就换一条连接。线上每条消息是一个 JSON 文本帧，按 `type` 区分。

1. **页面来源**：浏览器总会带 `Origin`。服务端只接受同源页面（`Origin` 的 host:port 与请求的 `Host` 相同）或 `server.realtime.allowed_origins` 里列出的来源，否则以 4403 关闭。本机未设口令时回环来源即拥有者，这一步挡住其他网站的页面借用户的浏览器连进来。不带 `Origin` 的非浏览器客户端不受此限。
2. **认证**：连接后的第一条消息必须是 `{type: "auth", token}`（访问口令或客人令牌；本机未设口令时可为空），与 HTTP 的 `Authorization: Bearer` 同一套判定（`deps.authenticate`）。浏览器的 WebSocket 不能带请求头，令牌也不放进 URL（会进访问日志）。失败回一条 `error` 后以 4401 关闭；`server.realtime.auth_timeout_s`（缺省 10 秒）内没有认证以 4401 关闭；第一条不是认证以 4400 关闭。通过后服务端回 `{type: "ready", boot_id}`。
3. **关闭码**：4400 协议错误、4401 认证失败、4403 页面来源不被允许——客户端不重连，全部订阅与在途请求以错误结束；1013 待发消息过多——客户端带游标重连；其余关闭（网络中断、服务重启）按退避重连。

消息模型在 `realtime_protocol.py`，由 `app.py` 并入 OpenAPI 的 `components.schemas`（`RealtimeClientMessage` / `RealtimeServerMessage` 及各成员），前端 `pnpm gen:api` 生成类型，`pnpm check:api` 守护漂移。事件 `data` 的形状随事件而定，见下文事件清单。

| 客户端 → 服务端 | 字段 | 说明 |
|---|---|---|
| `auth` | `token?` | 必须是第一条 |
| `subscribe` | `sub` `topic{kind, id}` `as_seat?` `cursor?` | 订阅号由客户端给；同一个 `sub` 再订阅即替换（切换视角）；`cursor` 是这个订阅上次收到的帧 id |
| `unsubscribe` | `sub` | |
| `authoring.send` | `reply_id` `session_id` `message{AuthoringMessageIn}` | 见 §创作助手回复 |
| `authoring.cancel` | `reply_id` | 显式停止；断开连接从不停止回复 |

| 服务端 → 客户端 | 字段 | 说明 |
|---|---|---|
| `ready` | `boot_id` | 认证通过；`boot_id` 每次进程启动都不同 |
| `subscribed` | `sub` | 订阅已登记；之后先补发、再实时推送 |
| `event` | `sub` `id?` `event` `data` | 一帧事件；`id` 是续传游标，没有 `id` 的帧不进缓冲 |
| `resync` | `sub` `reason: evicted \| restarted` | 游标已不在缓冲里：客户端须重新读取这个订阅涉及的数据 |
| `accepted` | `reply_id` `reply{ReplyState}` | `authoring.send` 已登记（重发的同一条早已登记时同样回它） |
| `error` | `code` `detail` `sub?` `reply_id?` | 某条消息处理失败（订阅被拒、回复被拒、格式不对）；连接保持 |
| `heartbeat` | — | 连接空闲时每 `heartbeat_s`（缺省 20 秒）一次 |

## 订阅与视角

每个 `subscribe` 各自裁决一次视角，之后逐帧按受众过滤（`broadcaster.allows`，INV-1 在推送侧的唯一判定点）：

| topic | 谁能订阅 | 视角 |
|---|---|---|
| `channel` | 剧本须存在；受限视角只能订阅自己的剧本（`ensure_view_channel`） | 拥有者按 `as_seat` 切角色视角；客人忽略 `as_seat`，固定为绑定席位 |
| `world` | 世界须存在；客人只能订阅自己席位所在剧本的世界 | 同上 |
| `authoring` | 只有作者；对话须存在 | 作者视图 |

单条连接最多同时 `server.realtime.max_subscriptions`（缺省 32）个订阅。视角在订阅时裁决，之后不随席位变更自动重算；客人身份过期或席位改给别人后，新订阅会被拒绝。

## 续传与恢复

- 服务端每个话题保留最近 `ring_size`（缺省 500）帧、`ring_ttl_s`（缺省 600 秒）。订阅带 `cursor` 时先补发游标之后、该视角看得见的帧；游标不在缓冲里时回 `resync`（缓冲里还有帧为 `evicted`，否则 `restarted`）。
- 客户端为每个订阅记最后收到的帧 id。断线后退避重连（1s、2s、4s…≤30s，±20% 抖动），认证后带各自游标重新订阅；收到 `resync` 清掉游标并让调用方全量失效重拉。断线前没收到过帧的订阅重连时没有游标可带，确认后客户端合成一次 `stream.resync`，避免静默漏掉断线期间的变化。
- 心跳看门狗：45 秒没有任何消息即主动断开重连。断线超过 8 分钟后恢复，剧本订阅另外全量失效查询。
- 单条连接待发消息超过 `queue_max`（缺省 256）即以 1013 断开，由客户端带游标重连。

## 事件清单（当前载荷）

`event` 消息的 `data` 是信封：剧本话题为 `{ts, channel_id, branch_id?, act_id?, run_id?, payload}`，世界话题用 `world_id` 代替 `channel_id`，创作助手话题见 §创作助手回复。可选 id 只在 mapper 明确设置时出现；不要从 payload 中存在相同字段推断外层也有该字段。客户端把帧 id 加到 `data.id`，用于订阅内去重。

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
| `block.draft` | `{unit_id, block_id, kind, author, recipient_seat_id, sub_channel_id, sub_kind, text}`：一块的累计全文；**不进续传缓冲、没有 id** | 模型正在写稿纸块（演员的念头、台词、动作，旁白，幕前指令）；channel，外层带 `act_id` `run_id` | 与这一块落库后的事件相同的受众；作者全收。见 §块草稿 |
| `subchannel.opened` | `SubChannel`，不含事件 | channel | 成员或作者 |
| `subchannel.closed` | `{sub_channel, summary_event}` | channel | 成员或摘要受众；非成员收到的 `sub_channel=null` |
| `summary.ready` | `Summary`（记录不存在时 null） | channel | 不收 |
| `candidate.decided` | `{candidate_id, status}` | channel，外层带 `act_id` | 不收 |
| `conflict.resolved` | `{conflict_id, choice}` | channel，外层带 `act_id` | 不收 |
| `fact.created` / `fact.terminated` | `{fact_id, layer, termination_id}`；created 的 termination_id 为 null，terminated 的 layer 为 null | 世界话题；有 channel_id 时也发剧本话题 | `knowledge.scope=common` 或 `known_by` 包含该角色 |
| `branch.created` / `branch.updated` | `Branch` | channel | 不收 |
| `canon.changed` | `{branch_id}` | channel | 收 |
| `reminder.raised` | `{reminder_id}` | channel，外层带 `act_id` | 不收 |
| `usage.updated` | `{act_id, branch_id, cost_usd_micros}`，为本次调用信息，不是三层累计用量 | 仅有 channel_id 的调用；同 topic/name 最多每秒发一次 | 不收 |
| `seat.changed` | `{id, occupant: {kind}}`，席位查不到时 occupant 为 null | channel | 收 |
| `export.ready` | `{export_id, status}` | 有 channel_id 时走剧本话题，否则世界话题 | 不收 |
| `import.progress` | `{job_id, done, total, stage}` | 有 world_id 时走世界话题 | 不收 |
| `media.created` / `media.updated` / `media.archived` | `{asset_id}` | 有 world_id 时仅世界话题 | 作者全收；角色仅收其可见素材 |
| `binding.changed` | `{target: {kind, id}, slot, old, new}`；old/new 为绑定 id 或 null | 仅世界话题 | 作者全收；角色至少能看到旧、新绑定之一才收，不可见的一侧置 null |
| `generation.progress` | `{world_id, job_id, status, stage, done, total}` | 世界话题；当前 mapper 未设置合并节流 | 不收 |
| `generation.succeeded` / `generation.cancelled` | `{world_id, job_id}` | 世界话题 | 不收 |
| `generation.failed` | `{world_id, job_id, error_code}` | 世界话题 | 不收 |
| `voice.changed` | `{event_ids}`：状态变了的稿纸记录（排队、开始、完成、失败、撤下） | channel | 作者全收；角色只收到自己在受众里的那些记录 id，一条都不在时不发 |

`usage.updated` 当前使用节流：窗口内后续通知可能被跳过，不累计被跳过调用的金额，也没有窗口结束后的补发。消费者必须重新查询账本，不能把推送的 `cost_usd_micros` 逐条相加当作准确累计费用。世界级媒体用量也没有通过此 channel 通知完整覆盖。

## 块草稿

模型写到哪里，稿纸就显示到哪里（D-070）。每个由模型写、落库后成为一条事件的稿纸块，在写的过程中以 `block.draft` 发到剧本话题，载荷是**这一块的累计全文，不是增量**：

| 来源 | `unit_id`（一次模型调用） | `block_id` / `kind` | 受众 |
|---|---|---|---|
| 演员回合 | 一个回合 | `inner:0`、`inner:1`…（`inner_monologue`，含每回合先想的一次与回合中经工具想的）、`speech`、`action` | 念头只给本席位；台词与动作给落库后同样的受众（主公屏为登记在场者 ∪ 驱动席，私下场次为成员） |
| 旁白 | 一段旁白 | `narration` | 主公屏 |
| 幕前指令 | 写给一个席位的一条 | `direction_note`，`recipient_seat_id` 为收令者，`sub_kind=director`（子场次可能还没开出来，`sub_channel_id` 为 null） | {驱动席, 收令者} |

- **受众**：调模型之前按这一块将要落下的事件计算（与 `append_event` 同一条规则，INV-1），作者全收。`author` 为 `{seat_id}` 或 `{role: "driver"}`。
- **不是事实**：草稿只供显示，不落库、不进续传缓冲、不进任何角色的上下文；结果以完整验证后的输出为准（重试时草稿会变短再长回来）。断线期间漏掉的帧不补发，下一帧本身就是全文；一组写完后才连上的看不到草稿，只看到落库的事件。
- **节奏**：同一块两帧至少隔 `server.realtime.draft_interval_s`（缺省 0.06 秒），压着的那段由定时器补发；模型返回后、写事务之前发出这一组每块的最后一段。所以同一组的草稿总排在它的 `event.appended` 之前。
- **客户端**：一个 run 同时只显示一组（新一组的块替换这个 run 的旧组，同一块原位更新）。这一组的事件落库即整组移除——演员块看同 run、同作者席位的念头、台词或动作；旁白与幕前指令看同 run、驱动席写的同 kind 事件；之后同一 `unit_id` 的迟到帧忽略。run 结束（成败、取消）、弃稿、`resync` 时清空。稿纸的显示方式见 [12](../20-frontend/12-story-shell-and-stage.md) §4.3。

## 创作助手回复

回复经这条连接发起，但在服务端后台任务里生成（`authoring_replies.py`）：**断开连接不会打断它**，只有 `authoring.cancel` 或进程退出才会停。

1. 客户端为这次发送生成 `reply_id`（`reply-` + 32 位十六进制；重发同一条时不变），先订阅 `{kind: "authoring", id: session_id}`，再发 `authoring.send`。服务端按序处理同一连接的消息，这条回复的帧不会漏。
2. 服务端登记后回 `accepted{reply_id, reply}`。同一个 `reply_id` 再发只回确认、不再生成；同一段对话已有回复在生成时，另一个 `reply_id` 以 `E_AUTHORING_CONFLICT` 拒绝。
3. 进度帧发到 authoring 话题，信封为 `{ts, session_id, reply_id, payload}`：

| event | payload | 进续传缓冲 |
|---|---|---|
| `reply.status` | `{message}`：读取资料、检索、生成和保存进度 | 是 |
| `reply.answer` | `{content}`：当前累计正文（不是增量） | 否（太频繁；断线后由快照补齐） |
| `reply.complete` | `MessageResult`：已原子保存的这一轮 | 是 |
| `reply.error` | `{code, detail}`；显式停止时 `E_CANCELLED` | 是 |
| `reply.snapshot` | `ReplyState` 或 `null`：这段对话最近一次回复此刻的状态 | 否；每次订阅 authoring 话题时发一次 |

4. 回复状态 `ReplyState{reply_id, status: running|succeeded|failed|cancelled, content, status_message, answer, error?, result?, started_at, ended_at?}` 留在服务端内存，保留 `ring_ttl_s`。`GET /authoring/sessions/{id}` 的 `latest_reply` 返回同一份状态，供刷新页面或换了标签页后重读。
5. 只有完整验证并保存后才发 `reply.complete`；失败、超时、停止都不保存半轮对话。

客户端恢复（`followReply`）：订阅快照里有这条回复就据此补齐正文或直接结束；`resync`、快照里不再有这条（过期或服务重启）、或 `timeoutMs` 内没有任何进度时，重读对话详情——`latest_reply` 仍是这条就接着等，否则按断线处理（`C_NETWORK`），由页面再确认这一轮是否已保存。页面卸载只停止等待；重新进入对话时，`latest_reply.status == running` 即接上同一条回复显示。服务端重启丢了在途回复时，标签页里记下的草稿（sessionStorage）还回输入框。


## 素材与绑定的过滤范围

`media.*` 与 `binding.changed` 不复制到剧本话题；角色要接收这些通知，必须订阅对应世界话题。受限视角订阅另一部剧本或另一个世界都会被拒绝（见 §订阅与视角）。素材 mapper 只为目标世界内各剧本的席位计算权限，并按连接的 `(seat_id, entity_id)` 匹配；另一世界的席位或不匹配的角色不能收到该世界的素材、绑定通知。这个过滤范围不代替其他世界事件各自的受众规则。

权限计算采用席位所属剧本的 `canon_branch_id`，优先使用该线的 `draft_act_id`，否则使用 `tip_act_id`，再取该幕的完整血统。它不采用客户端当前选择的分支或幕；主线没有当前幕时血统为空。可见素材包括实体画像，以及符合目标范围和 knowledge 的绑定：channel 目标限本剧本，act 目标限上述血统，fact 目标须在该角色沿此血统知道的有效事实中，其余绑定按 `common` 或 `known_by` 判断。仅上传、尚未成为角色可见画像或绑定的素材不会向该角色发送 `media.created`。

`binding.changed` 先检查目标范围，再分别使用事件保存的旧、新 knowledge 判断两侧可见性，因此删除旧绑定后仍能发送撤除通知。角色原来可见、新绑定变为秘密时会收到 `{old: 可见旧绑定id, new: null}`；两侧均不可见时不发送帧，也不暴露绑定 id 或 knowledge 名单。作者收到完整的旧、新 id；`generation.*` 仍只发作者。

素材权限在领域事件映射时计算，缓冲重放沿用该帧保存的权限；连接视角与已缓冲帧的权限不会在每次重放时重新查询。上述通知是查询失效信号，客户端收到后应按自己的视角重新获取素材或绑定。

## 顺序与幂等

当前广播器以单个后台任务按队列处理领域事件，映射时现查数据库补全实体；载荷是映射时的记录快照，未必是事件产生瞬间的完整状态。登记订阅与取补发帧在同一把锁里，之后的帧只走实时推送，补发与实时帧不会重复。重连在缓冲范围内补发，超范围要求 resync，不提供无限历史重放。

前端剧本订阅按最近 2000 个帧 id 去重，`event.appended` 每 16ms 合批；事件按 id 幂等插入并按幕位置/seq 排序。最近事件缓冲按 `(channel, asSeat)` 隔离，查询旧快照返回后重放；切换身份或卸载时清理对应范围。

`streamCache.ts` 为每个 run 记录终态和回滚标记：终态后迟到的 progress / awaiting 不能恢复忙碌或等待状态，旧 run 的通知不能覆盖同幕新 run；失败/取消同步删除 screen 与 recent 缓冲中的回滚事件，重放和迟到追加也受回滚标记约束。总结阶段失败保留已演出事件。真实 QueryClient 回归及浏览器失败/重连场景已覆盖这些修复。

仍需演进的契约：同等级不同终态的乱序覆盖仍未穷举验证、开幕通知携带报价、缩减载荷的完整刷新协议、生成进度节流、用量通知的最终刷新与跨 topic 覆盖。当前只承诺本表实际发送字段，不能逐帧累加费用或假设缺失实体已包含在载荷中。

## 与查询缓存的对应（当前前端）

| 事件 | 当前失效 / 补丁 |
|---|---|
| `event.appended` | 补丁已加载的 `screen(channel, branch, asSeat)`；没有命中可插入快照时失效 screen；失效 eventGraph，request 另失效 requests；移除写出这条事件的那一组块草稿；记为「新到」（首次出现时接着草稿铺开或淡入） |
| `block.draft` | 写本地派生的 `liveBlocks(channel, asSeat)`（每个 run 一组，同一块原位更新）；终态 run 与已落库组的帧忽略。稿纸在对应位置逐字铺开正在写的块 |
| `run.*` | 生命周期尝试合并 `act(id).runs`，缺 id/status 时失效；终态另失效 act 与 eventGraph；progress / awaiting 写独立状态缓存，并受 run 终态与同幕当前 run 身份检查约束 |
| `summary.ready` `candidate.decided` `conflict.resolved` `reminder.raised` | 失效 act 与 conflicts |
| `subchannel.opened` / `subchannel.closed` | 失效 act、subChannel；closed 的摘要可补入 screen，并失效 eventGraph |
| `act.committed` `act.opened` `act.discarded` | 失效 screen、eventGraph、timeline、channels、对应 act |
| `branch.created` `branch.updated` `canon.changed` | 失效 eventGraph、timeline、channels |
| `fact.*` | 失效 facts、graph、fact；世界订阅使用世界范围的查询键 |
| `usage.updated` | **失效 channel usage 后重取**；当前 act_id 在 payload 中，不能把外层 act_id 的可选刷新当成每次必然发生 |
| `seat.changed` | 失效 seats、eventGraph；当前人类席位失去占据资格时通知上层 |
| `export.ready` | 剧本 binder 失效 export；世界 binder 当前未处理此事件 |
| `media.*` | 世界订阅失效 `media(world)`；不补丁完整 asset / generation 实体 |
| `binding.changed` | 作者与有权限的角色收到后，世界订阅失效 bindings、entities(world)、eventGraph；slots 刷新覆盖仍需完善 |
| `generation.*` | 失效 `generations(world)`；终态另失效 `media(world)`，尚未统一刷新全局 usage |
| `import.progress` | 失效对应 import 查询。ImportPage 直接订阅世界话题，并在 uploaded / parsing / accepting 状态持续每 2 秒轮询，不是仅断线时轮询 |
| `voice.changed` | 失效 `voiceLines(channel)`；配音状态不再轮询 |
| `stream.resync`（客户端合成） | 全量失效查询并重拉 |

实体详情、绑定槽位、费用和跨 topic 终态刷新仍应按上述目标补齐；当前以失效通知为主，不应依赖未发送的完整实体进行本地补丁。
