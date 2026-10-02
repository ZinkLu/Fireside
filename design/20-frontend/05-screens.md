# 05 · 界面模块设计

覆盖 PRD §17.2 的 12 个核心界面对象、原型 v3 的全部页面，以及原型验收说明新增的"加载模组并游玩 / 主题与头像 / 存档续玩"。每个界面按固定小节书写：**目的与来源 → 路由 → 布局 → 组件 → 数据 → 动作 → 状态 → 硬约束自查 → 验收**。

文中端点均省略前缀 `/api/v1`；实体与字段名以 `00-foundation/03-domain-model.md` 为准；用户可见文案只用 `06-glossary.md` 的词。

## 0. 总览

### 0.1 路由表

| 路由 | 页面（`pages/`） | 说明 |
|---|---|---|
| `/` | `study` | 书房；`?new=1` 打开新故事向导 |
| `/worlds/:worldId` | `world` | 世界（世界上下文） |
| `/worlds/:worldId/export` | `export` | 导出模组 |
| `/channels/:channelId` | `stage` | 舞台；`?branch=<brn>`（缺省正传）`&act=<act>`（定位） |
| `/channels/:channelId/lines` | `lines` | 平行线 |
| `/channels/:channelId/compare` | `compare` | 对照；`?a=<brn>&b=<brn>` |
| `/channels/:channelId/world` | `world` | 世界（剧本上下文：只显示当前线生效的设定） |
| `/channels/:channelId/insights` | `insights` | 诊断；`?branch=` |
| `/channels/:channelId/export` | `export` | 导出剧本（也可切到模组） |
| `/channels/:channelId/settings` | `settings` | 剧本设置 |
| `/settings` | `global-settings` | 全局设置 |
| `/import` | `import` | 导入；`?into=<wld>` 导入到既有世界 |
| `/theatre/:channelId` | `theatre` | 剧场（P2） |

深链回退：任何未知路径由服务端回退到 `index.html`（AC-SRV-04），前端再解析。

### 0.2 外壳

```
┌ TopBar ─────────────────────────────────────────────────────────────────────────────────┐
│ 书房 › 雾郡 · 长夜的信 · 正传   │ 舞台 平行线 对照 诊断 世界 导出 设置 │ 累计 ¥3.84 · 12.6万 字符 │ 作者视图 · 全知 ▾ │
├ ViewBanner（仅角色视图，sticky）───────────────────────────────────────────────────────────┤
│ 你现在坐在 张三 的席位上——只看得见张三看得见的。…                              [回到作者视图] │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

- `widgets/TopBar`：面包屑（世界 › 剧本 › 当前线名）、剧本内导航、`CostLine`（`qk.usage(channelId, branchId)` + SSE `usage.updated` 补丁，AC-FE-SHELL-02）、视图状态 pill（点开 = 席位列表，"坐进席位…"）。
- 角色视图下导航只剩"舞台"，其余页签隐藏（能力表见 `06-view-mode.md`）。
- SSE 断线：TopBar 下出现 `Banner tone="muted"`"连接中断，正在重连…"，重连成功自动消失。

### 0.3 查询键（与 `02-api-client-and-realtime.md` 一致；冲突以 02 为准）

| 键 | 端点 | SSE 回流 |
|---|---|---|
| `qk.samples()` | `GET /samples` | — |
| `qk.worlds()` `qk.world(id)` | `GET /worlds` `GET /worlds/{id}` | `import.progress` 完成后失效 |
| `qk.entities(worldId, {kind, q})` | `GET /worlds/{id}/entities` | — |
| `qk.facts(worldId, {channel, branch, layer, effective, q})` | `GET /worlds/{id}/facts` | `fact.created` `fact.terminated` 失效 |
| `qk.fact(id)` | `GET /facts/{id}` | 同上 |
| `qk.graph(worldId, branch)` | `GET /worlds/{id}/graph` | `fact.*` 失效 |
| `qk.channels(worldId?)` `qk.channel(id)` | `GET /channels` `GET /channels/{id}` | `act.committed` `branch.created` `canon.changed` 失效 |
| `qk.permissions(id)` `qk.channelSettings(id)` | `GET /channels/{id}/permissions` `/settings` | — |
| `qk.seats(id)` | `GET /channels/{id}/seats` | `seat.changed` 失效 |
| `qk.screen(channelId, branchId, asSeat)` | `GET /channels/{id}/screen?branch=&as_seat=` | `event.appended` **补丁**（按 `act_id` 找幕，按 `seq` 插入，按 `id` 去重）；`act.committed / act.opened / act.discarded` 失效 |
| `qk.timeline(channelId)` | `GET /channels/{id}/timeline` | `act.*` `branch.created` `canon.changed` 失效 |
| `qk.act(actId, asSeat)` | `GET /acts/{id}` | `run.*` 补丁 `runs[]`；`summary.ready` `candidate.decided` `conflict.resolved` `reminder.raised` 失效 |
| `qk.subChannel(id)` | `GET /sub-channels/{id}` | `event.appended`（带 `sub_channel_id`）补丁；`subchannel.closed` 失效 |
| `qk.requests(actId)` | `GET /acts/{id}/requests` | `event.appended(kind=request)` 失效 |
| `qk.media(worldId, filters)` `qk.mediaAsset(id)` | `GET /worlds/{id}/media` `GET /media/{id}` | `media.*` 失效（世界流）|
| `qk.bindings(target)` `qk.slots(channelId, actId)` | `GET /worlds/{id}/media/bindings?target=` `GET /channels/{id}/slots?act=` | `binding.changed` 失效 |
| `qk.stylePresets(worldId)` | `GET /worlds/{id}/style-presets` | — |
| `qk.generations(worldId)` `qk.generation(id)` | `GET /worlds/{id}/media/generations` `GET /media/generations/{id}` | `generation.*` 补丁 / 失效 |
| `qk.mediaModels()` `qk.mediaRouting()` | `GET /media/models` `GET /settings/media-routing` | — |
| `qk.conflicts(channelId, status)` | `GET /channels/{id}/conflicts` | `conflict.resolved` 失效 |
| `qk.annotations(channelId)` | `GET /channels/{id}/annotations` | — |
| `qk.compare(channelId, a, b)` | `GET /channels/{id}/compare` | `act.committed` 失效 |
| `qk.diagnostics(channelId, branch)` `qk.deadFacts(worldId, branch)` | `GET /channels/{id}/diagnostics` `GET /worlds/{id}/diagnostics/dead-facts` | `act.committed` `fact.*` 失效 |
| `qk.usage(channelId, branchId)` `qk.usageGlobal(period)` | `GET /channels/{id}/usage` `GET /usage` | `usage.updated` 补丁 |
| `qk.export(id)` `qk.import(id)` | `GET /exports/{id}` `GET /imports/{id}` | `export.ready` `import.progress` |
| `qk.models()` `qk.providers()` `qk.routing()` `qk.preferences()` `qk.policy()` `qk.me()` | 对应 `GET /models` `/settings/*` `/me` | — |

角色视图与作者视图**不共用**查询键（`asSeat` 是键的一部分，D-032）。

### 0.4 通用状态与错误文案

| 情形 | 表达 |
|---|---|
| 加载 | 页面 `Skeleton shape="paper"`（舞台）/ `shape="block"`（其他）|
| 空 | 每页各自的空态句（下文各节）|
| 前置条件不满足 | 按钮 `disabled + disabledReason`，原因来自 `ActDetail.capabilities.blockers`（AC-SRV-02），映射表如下 |
| 请求失败 | `Toast tone="danger"` + 按 `code` 的文案 |

`blockers` / 错误码 → 文案（节选，全表在 `shared/i18n/errors.zh-CN.json`，测试覆盖全部 `04-errors.md` 条目）：

| code | 文案 |
|---|---|
| `E_TIP_MOVED` | 这一幕所在的平行线已经往前走了，请回到最新一幕 |
| `E_RUN_ACTIVE` | 这条线正在推演，等它收笔再来 |
| `E_SUMMARY_REQUIRED` | 先看过总结，再定稿 |
| `E_DRAFT_EXISTS` | 这条线上已经有一幕在写了 |
| `E_PARALLEL_LIMIT` | 同时推进的线已到上限（内联展开代价说明与"仍要开"，Q-001）|
| `E_PERMISSION_MATRIX` | 这部剧本的写法不允许这样做（附机关名）|
| `E_PROVIDER_UNAVAILABLE` | 连不上你的钥匙对应的服务，去设置里实测一下 |
| `E_MODEL_OUTPUT_INVALID` | 这一回合没有写出能用的内容，已回到开跑前 |
| `E_BUDGET_EXCEEDED` | 已到你设的花费上限，先停在这里 |
| `E_IMPORT_POLICY` | 官方版本不提供这种文件的导入入口 |

## 1. 书房（Study）

**目的与来源**：首页；PRD §17.2"首次运行"、§13.2"示例世界升为 P0"、§6 两层结构（按世界分组陈列剧本）。原型 v3 书房。

**路由与进入**：`/`；应用启动缺省页；TopBar 面包屑首项。

**布局**
```
┌ 书房  你的世界与剧本，都在这张桌上。                    [导入规则书…] [＋ 新故事] ┐
│ 这一切都存在你自己的机器上——没有账号，也不需要。                                  │
│ ┌ 雾郡  人物 12 · 设定 47 条 · 两部剧本                       [翻看世界 →] ─────┐ │
│ │ ▸ 长夜的信  正传推到第十二幕 · 一条平行线推进中  上次推演 昨夜 · 累计 ¥3.84   │ │
│ │            命门一处（第八幕）· 两条线待对照                                    │ │
│ │ ▸ 雪原来客  已完稿 · 十六幕 · 已导出剧本  收笔于上月 · 累计 ¥6.20             │ │
│ │ ＋ 在雾郡开一部新剧本  沿用这个世界的人物与设定                                  │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ ┌ 灰港  自带示例  一个能直接开局的小世界——不知道往里填什么，就从这里开始          ─┐ │
│ │ [开局 · 灰港的第一夜]  席位与第一幕方向都已备好，开局即演                        │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
```

**组件**：`Page`、`widgets/WorldShelf`（每世界一组）、`entities/channel/ChannelCard`（进度 / 累计 / 命门数 / 待对照）、`ui.Badge`（自带示例）、`ui.Button`。

**数据**：`qk.worlds()`（`WorldSummary[]` 含统计）、`qk.channels()`（`ChannelSummary[]`：正传深度、活动分支数、命门数、累计花费、上次推演时间）、`qk.samples()`（未安装的示例显示为可开局卡）、`qk.policy()`。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `install-sample` | `POST /samples/{name}/install` → `201/200 {world_id, channel_id, branch_id, act_id}`（已安装返回 200 复用既有 id，前端同样处理） | 失效 `worlds` `channels`；导航 `/channels/{channel_id}?act=` |
| `create-channel`（向导） | 见 §2 | |
| 翻看世界 | 导航 `/worlds/{id}` | |
| 导入规则书… | 导航 `/import` | |

**状态**：空库 → 只剩示例卡与"新故事"，首句改为"从自带的小世界开始，或建一个你自己的"；加载 → 两组 `Skeleton`；示例安装中 → 卡片按钮 `loading`；无钥匙且未配本地端点 → 示例卡下一行静默文字"没有钥匙也能开局：先用离线占位内容走一遍，之后在设置里接上"（AC-CLI-03 的界面侧）。角色视图：不适用（进入书房自动退出角色视图并提示）。

**硬约束自查**：①无任何分数 ✓ ②文案只用术语表词（剧本 / 平行线 / 命门 / 对照）✓ ③无席位语境 — ④— ⑤— ⑥累计花费显示 ✓ ⑦"两条线待对照"是事实句 ✓

**验收**：AC-FE-STUDY-01、AC-FE-STUDY-02。

## 2. 新故事向导

**目的与来源**：把"模式"第一次作为用户可见选择呈现（PRD §8.6、§17.2 席位、§13.2 首次运行）；原型 v3 三步向导。

**路由与进入**：`/?new=1`（`ui.Dialog size="lg"`），来自书房"＋ 新故事"或世界卡"＋ 在雾郡开一部新剧本"（预选世界）、导入完成页"在此世界开一部新剧本"。

**布局**：三步页签 `一 · 选世界 → 二 · 选写法 → 三 · 摆席位`，底部 `[上一步] [下一步 / 开局]`，脚注"世界是长期的家当，剧本只是一次演出。"

| 步 | 内容 | 数据 |
|---|---|---|
| 选世界 | 卡片：既有世界（统计）/ 自带示例 / 新建空白世界（内联输入名）/ 从规则书导入（跳 `/import` 并带回） | `qk.worlds()` `qk.samples()` |
| 选写法 | 两卡"编剧""跑团"，各一句说明；跑团按 `policy.trpg_enabled` 决定 `later`（"后续"） | `qk.policy()` |
| 摆席位 | 从世界人物中多选（`SeatCard` 可选态），"＋ 新角色"内联建实体；全部缺省 Agent 演，脚注"开局后随时换人" | `qk.entities(worldId, {kind: character})` |

**动作**：`create-channel` → （若新建空白世界先 `POST /worlds`；若新角色先 `POST /worlds/{id}/entities`）→ `POST /channels {world_id, title, preset, seats: [{entity_id, occupant: {kind: agent}}]}` → `201 Channel` → 失效 `channels` → 导航 `/channels/{id}`（舞台进入"无草稿"状态，驱动席托盘提示"给第一幕一个方向"）。

**状态**：未选世界 → 下一步禁用（`disabledReason`"先选一个世界"）；席位为 0 → 可开局但提示"至少留一个席位给角色，戏才演得起来"（不硬拦，P3 允许全人类席位）；`E_PERMISSION_MATRIX`（策略关着跑团却被绕过）→ Toast。

**硬约束自查**：①✓ ②"写法 / 席位 / 剧本"✓ ③— ④— ⑤— ⑥— ⑦✓

**验收**：AC-FE-STUDY-03。

## 3. 舞台（Stage）

**目的与来源**：一幕正在进行：公屏 + 席位 + 驱动席输入（PRD §17.2 Stage / 席位 / 驱动席的输入 / 幕的总结 / 提醒 / 子 channel；§8.1 推演循环；§8.2 两个悬崖；§8.4 总结三项；§6.4 降级摘要）。原型 v3 Stage 与总结浮层、席位弹层。

**路由与进入**：`/channels/:channelId?branch=&act=`；书房剧本卡、平行线"回看 / 回到舞台"、对照返回。

**布局**（作者视图）
```
┌ TopBar ───────────────────────────────────────────────────────────────────────────────┐
│ 桌面                                                                                   │
│ ┌ 席位托盘 ────────┐ ┌ 稿纸 ────────────────────────────────────────────────┐ ┌ 场次 ┐ │
│ │ 张三  Agent      │ │ 第一至十一幕 ⌄                              (FoldedActs) │ │ 一   │ │
│ │ 铁匠 · 寡言…     │ │ 第十二幕  档案房的邻居   夜 · 内 · 城南酒馆   进行中  [印] │ │ 二   │ │
│ │ 王五  Agent      │ │ ┌ReminderCard 本幕张三随身带着黄铜钥匙…（世界·兄长的钥匙）│ │ …    │ │
│ │ 周衡  Agent      │ │ │                                  [这幕用它] [知道了]│ │ 十二 │ │
│ │ 李四  不在场     │ │ 旁白 · 你   夜里落了雨。酒馆只剩三张桌子还点着灯……        │ └─────┘ │
│ │ 点一个席位，换成 │ │ 周衡 · Agent 「张师傅深夜喝茶，倒是稀客。」…                 │         │
│ │ 你来演，或交还   │ │ ▶ 私下 · 王五与周衡（两条）  只有你看得见      (PrivateInset)│         │
│ └──────────────────┘ │ 〔王五与周衡在柜台后低声交谈了片刻〕              (StageCue) │         │
│                      │ 第二轮 · 周衡在出手                            (RunProgress)│         │
│                      │                              [本幕收笔 · 看总结]          │         │
│                      └──────────────────────────────────────────────────────────┘         │
│ ┌ 驱动席托盘 ──────────────────────────────────────────────────────────────────────────┐ │
│ │ 驱动席 · 你  [简单方向 | 具体场景]                                                    │ │
│ │ 本幕方向： 这一幕结束时，张三必须得知矿难名单的下落；王五开始怀疑……   席位上的角色看不见方向 │ │
│ │ hint: 你写的像是台词。台词由席位上的角色自己说出来——试着只留下意图 [改写成意图]           │ │
│ │ [旁白…] [给某人递话…] [开一段私下…]                    [继续推演 · 约 ¥0.11]  [收笔]   │ │
│ └──────────────────────────────────────────────────────────────────────────────────┘ │
```

**组件**：`TwoPlaneLayout`；`widgets/ScenePlate`（可选：`qk.slots` 的 `scene` 图作为当前幕 `ActHeader` 上方的一块"布景"，高度受限、可折叠；无绑定则不占位；`SeatCard` 显示画像 `avatar_ref` 缩略图）；`widgets/SoundBar`（可选：`bgm` / `ambience` 播放条，**用户点击才播放**，音量与开关记在界面状态；无绑定不显示）；`widgets/SeatTray`（`SeatCard` × n + 席位 `Popover`：换成我来演 / 交给 Agent / 查看角色档案 / 给他递话）；`widgets/ScriptPaper`（`ScriptPaper` + `FoldedActs` + `ActHeader`(+`Stamp`) + `Narration` / `Speech` / `Action` / `StageCue` / `PrivateInset` / `DirectorNote` / `AnnotationMark` + `RunProgress`，用 `@tanstack/virtual` 按事件虚拟化）；`widgets/DriverTray`（`SegmentedControl` 粒度、`Field hint` + `Textarea autoGrow`、`Button cost`、旁白输入 `Dialog sm`、`Popover` 分歧轴建议）；`widgets/SummaryOverlay`（`Dialog size="full"`）；`widgets/HumanTurnTray`（角色视图）；`Rail` 场次条。

**数据**：`qk.channel(id)`、`qk.seats(id)`、`qk.timeline(id)`（定位当前分支的 `tip_act_id` / `draft_act_id`、正传）、`qk.screen(id, branch, asSeat)`、`qk.act(draftActId, asSeat)`（`ActDetail`：record / runs / candidates / conflicts / reminders / quote / capabilities）、`qk.usage(id, branch)`、`qk.requests(actId)`；SSE `GET /channels/{id}/stream?branch=&as_seat=`。稿纸渲染顺序：lineage 各幕按位置、幕内按 `seq`；旧幕缺省折叠成一段 `FoldedActs`（"第一至十一幕 ⌄"），当前幕展开；场次条点击 = 滚到该幕锚点并展开。

**动作**
| feature | 端点 | 回流 / 说明 |
|---|---|---|
| `open-act` | `POST /branches/{b}/acts {direction, present_seat_ids, title?, scene?, is_key_act?}` | `act.opened` → 失效 `timeline`；`ActDetail.reminders` 立即渲染 `ReminderCard` |
| 编辑方向 / 在场 / 命门 | `PATCH /acts/{id}`（防抖 600ms） | 响应 `looks_like_dialogue` → hint 行；不拦截保存 |
| `quote-act` | `POST /acts/{id}/quote` | 方向或计划变化后防抖 800ms 刷新；写到按钮 `cost`（`formatMoney`）|
| `suggest-directions` | `POST /acts/{id}/directions/suggest {axis}` | 弹层列 2–3 条，点选填入方向 |
| `run-act` | `POST /acts/{id}/runs {plan?}` → 202 | `run.started / run.progress` → `RunProgress`；`event.appended` 补丁稿纸；`run.succeeded` → 出现"本幕收笔 · 看总结"；`run.failed` → Toast"这一幕没跑成，已回到开跑前"，稿纸移除本 run 事件（服务端已回滚，前端按 `run_id` 删除）|
| 取消 | `POST /runs/{id}/cancel` | `run.cancelled` |
| `narrate` | `POST /acts/{id}/narration {text}` | `event.appended` |
| 给某人递话 | `POST /acts/{id}/sub-channels {kind: director, member_seat_ids:[driver, seat]}` → `POST /sub-channels/{id}/messages {text}` | 稿纸内 `DirectorNote`（仅作者视图）|
| 给这一幕配一张图 / 一段配乐 | `ActHeader` 溢出菜单 → `features/generate-media`（`purpose: scene \| bgm`，`act_id`，`bind_to: {act, slot}`）或 `features/bind-media`（从素材库挑）| `binding.changed` → 失效 `slots`；生成中在 `ScenePlate` 位置显示 `Skeleton` + 进度 |
| `open-private` | `POST /acts/{id}/sub-channels {kind: private, member_seat_ids, cue_level, place_hint}` → `POST /sub-channels/{id}/run {rounds}` | `subchannel.opened` → `PrivateInset`；事件补丁进内嵌 |
| `close-private` | `POST /sub-channels/{id}/close {action_phrase?, cue?}` | `subchannel.closed` + `event.appended(degraded_summary)` → `StageCue` |
| 处理开辟申请 | `qk.requests(actId)` 显示为托盘角标 → 同 `open-private` | |
| `summary` | `POST /acts/{id}/summary` → 202 | `summary.ready` → 打开 `SummaryOverlay` |
| `decide-candidate` | `POST /candidates/{id}/adopt {layer, knowledge?}` / `discard` | `candidate.decided` → 失效 `act` |
| `resolve-conflict` | `POST /conflicts/{id}/resolve {choice}` | `conflict.resolved` |
| `keep-thread` | `POST /acts/{id}/annotations {kind: thread, text, refs}` | 稿纸出现 `AnnotationMark` |
| `redo-act` | `POST /acts/{id}/redo` | 失效 `act` `screen` |
| `commit-act` | `POST /acts/{id}/commit` | `act.committed` → 失效 `timeline` `channels`；驱动席托盘切到"给下一幕一个方向" |
| 从这里分一条平行线（浮层底部） | 组合：`commit-act` → `POST /channels/{id}/branches {from_act_id}` → `POST /branches/{new}/acts` 预填空方向 | 导航 `?branch=<new>` |
| `discard-act` | `DELETE /acts/{id}` | `act.discarded` |
| `take-seat` | `PATCH /seats/{id} {occupant: {kind: human, principal_id}}` + `switch-view(seat)` | `seat.changed`；进入角色视图（§0.2 横幅）|
| 交给 Agent | `PATCH /seats/{id} {occupant: {kind: agent}}` | |
| `acknowledge-reminder` | `POST /reminders/{id}/dismiss` / `use` | `use` 返回更新后的 `ActDetail`（方向追加提示句）|
| `human-turn`（角色视图） | `POST /runs/{id}/human-turn {seat_id, speech?, action?}` | `run.progress` 继续 |
| 跳过 / 让 Agent 代演（作者视图看到 `awaiting_human` 时） | `POST /runs/{id}/skip-turn {seat_id, mode}` | |

**总结浮层**（`SummaryOverlay`）三栏，偏离栏最宽：
```
┌ 第十二幕 · 总结      报告偏离，不复述剧情                                         ✕ ┐
│ 达成度              │ 偏离  值得看的都在这里                │ 新冒出的设定                  │
│ 達 张三得知名单下落… │ ① 王五没有按常理避嫌…  方向内，换了走法 │ 此「王五欠张远一笔人情」        │
│ 半 王五起了疑，但…   │ ② 周衡说漏一句…  方向外，自己岔出来的 │    只属于这次 [收进世界][只留这次] │
│                     │    [留着，记成线头] [重推这一幕]        │ 世「矿难名单不止两名签字人」     │
│                     │                                       │    由你在幕中确认，写下即属于世界 │
│                     │                                       │ 抵 周衡说「李四三年前离开」与既有 │
│                     │                                       │    相抵。哪个作数？               │
│                     │                                       │    ○ 李四三年前在雾郡（既有·第五幕）│
│                     │                                       │    ○ 李四三年前已离开（本幕·周衡所言）│
│ 定稿之后，随时可以回到这一幕换一条路——和撤销一样便宜。  [从这里分一条平行线] [这一幕定稿] │
```
候选卡的 `Badge glyph`：`此`（只属于这次，`default_layer=channel`）/ `世`（属于世界）/ `抵`（相抵，朱色）。`gate1_reason` 作为静默小字"为什么它约束未来"。冲突第三个选项"两种说法都留着，只当他这么说过"对应 `both_as_claim`。

**状态**
| 状态 | 稿纸 | 驱动席托盘 |
|---|---|---|
| 无草稿（tip 已定稿） | 最后一幕已定稿样式 | "给下一幕一个方向" + [开幕 · 约 ¥] |
| 草稿未跑 | `ActHeader status=draft` + `ReminderCard` | 完整；按钮 [继续推演 · 约 ¥] |
| 运行中 | `RunProgress`；事件持续追加；`aria-live` 播报 | 方向锁定；只剩 [旁白…]（`pause_each_round` 时）与 [停下] |
| 等人出手 | `RunProgress awaitingHuman` "等张三出手" | 作者视图：[跳过] [让 Agent 代演一回] |
| 失败 / 取消 | 本 run 事件移除 | Toast；方向保留；按钮回到可跑（AC-FE-STAGE-08）|
| 总结就绪 | [本幕收笔 · 看总结] | 同上 + [看总结] |
| 已定稿 | 幕头去掉"进行中" | 切到"无草稿"态 |
| 角色视图 | 无 `ReminderCard` / `PrivateInset` / `DirectorNote` / `AnnotationMark`；只剩 `StageCue`；席位托盘该席位标"你在演" | 替换为 `HumanTurnTray`："张三 · 你在演 … 你只知道张三知道的 [出手]"，非轮到时按钮灰置"还没轮到你" |
| 加载 / 错误 | `Skeleton paper` / Toast | |

**硬约束自查**：①稿纸 + 朱批，无分数 ✓ ②"正传 / 平行线 / 定稿 / 收进世界 / 只属于这次"✓ ③角色视图由横幅 + 信息收窄表达 ✓ ④候选、冲突、提醒都是一两下点选 ✓ ⑤浮层脚注明示可回去换路 ✓ ⑥花费长在按钮上 + 顶栏累计 ✓ ⑦总结用"方向内 / 方向外"陈述，不评好坏 ✓

**验收**：AC-FE-STAGE-01 ~ 08、AC-FE-SHELL-02、AC-FE-VIEW-02（角色视图部分）。

## 4. 平行线（Lines）

**目的与来源**：《长夜的信》走过的路；分支树形态 = 画在纸上的竖向轨道图（PRD §10、§17.2 平行线、§17.3 末条；ADR-0001；原型设计决策"轨道图"）。

**路由与进入**：`/channels/:channelId/lines`；TopBar 页签；总结浮层"从这里分一条平行线"之后。

**布局**
```
┌ 平行线  《长夜的信》走过的路。大多数幕只有一条路——只有命门才分岔。点任意一幕，可以回去换一条路；当前的进度会原样留作番外。 ┐
│ 图例：— 正传  — 平行线（推进中）  ┈ 番外 / 弃稿                                                                  │
│      ┌ 第一、二幕 ⌄ ┐                                                                                          │
│      ● 第三幕 铁盒 · 兄长的遗物                                                                                  │
│      ┌ 第四至七幕 ⌄ ┐                                                                                          │
│      ● 第八幕 信 · 对质，还是隐忍 · 两条都推了                                              [命门]（朱印）           │
│     ╱ ╲                                                                                                          │
│    ● 第九幕 对质          ● 第九幕 不动声色        另一种可能 · 隐忍  已花 ¥1.12                                      │
│    ● 第十幕 火            ● 第十幕 码头                                                                            │
│    ● 第十一幕 空屋        ● 第十一幕 复刻 · 推到此处   [＋ 把这条也推到第十二幕 · 约 ¥0.42] 追平后可逐幕对照           │
│    ● 第十二幕 档案房的邻居 [回到舞台]                                                                                │
│ 两条线并行推进时，每往前一幕的花费是单条的 ×2。此剧本累计 ¥3.84，其中平行线 ¥1.12。对照之后，通常把其中一条定为正传……      │
│ 两条线都已推过第八幕的命门，正适合横着比一次。                       [对照两条线]  纯查询 · 不新增花费                     │
```

**组件**：`Page`、`widgets/TrackGraph`（`TrackCanvas` + `TrackNode` / `TrackEdge` / `FoldedRange` / `BranchLabel` / `Stamp`；布局来自 `domain.layoutTrackGraph`）、节点 `Popover`（回看 / 回到这里，换一条路 / 从这里分一条平行线 / 改名）、页脚 `CostLine`。

**数据**：`qk.timeline(channelId)`（`TimelineView`：`acts[]` 含 `is_key_act` `usage` `title` `has_draft`，`branches[]`，`canon_branch_id`）、`qk.usage(channelId, branch)` 各分支、`qk.channelSettings(id)` + `qk.policy()`（并行上限）、`qk.act(tipActId)` 的 `quote`（推进按钮估价基线）。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `create-branch`（节点"从这里分一条平行线"） | `POST /channels/{id}/branches {from_act_id, name?}` → `POST /branches/{new}/acts` | `branch.created` → 失效 `timeline`；导航舞台 `?branch=<new>`；`E_PARALLEL_LIMIT` → 节点弹层内联展开"再开一条，每幕花费 ×3；仍要开" → `?force=true` |
| `redraft`（"回到这里，换一条路"） | `POST /acts/{id}/redraft {name?}` → `201 {branch, draft_act}` | 弹层注明"之后的幕原样留作番外，一步可回；回去换路不删任何东西"；导航舞台 |
| 回看 | 导航 `/channels/{id}?branch=&act=` | |
| `advance-branch`（"把这条也推到第 N 幕"） | 先 `POST /branches/{id}/advance {acts: n, dry_run: true}` → `200 Quote` 得按钮上的"约 ¥"（方向 / 轮数变化时防抖重报，D-041）；点击后 `POST /branches/{id}/advance {acts: n, budget_usd_micros, auto_commit: false}` → 202；驱动席须先为 Agent 占据（否则按钮给出"先把驱动席交给 Agent"的一键切换）| 每幕 `act.opened(+quote) / run.* / summary.ready / act.committed` 逐幕回流 |
| 改名 / 标为弃稿 | `PATCH /branches/{id} {name} / {status: abandoned}` | |
| 对照两条线 | 导航 `/compare?a=&b=`；仅当两线深度都 > 分岔幕深度时可点，否则 `disabledReason`"先把两条线都推过命门" | |

**状态**：只有一条线 → 单列墨线，页脚只说"大多数幕只有一条路"；无命门 → 无印；推进中的线 → `BranchLabel` 加"推进中"字标与 `RunProgress` 缩略；角色视图 → 本页不可达（页签隐藏，直达 URL 重定向到舞台并 Toast"坐在席位上时看不见平行线"）。

**硬约束自查**：①无分数 ✓ ②"正传 / 平行线 / 番外 / 命门 / 对照"，图不像版本控制工具 ✓ ③角色视图不可达 ✓ ④— ⑤每个节点一步"回到这里换一条路"并明示不删 ✓ ⑥×2 说明 + 累计与平行线花费 + 按钮报价 ✓ ⑦"两条线都已推过命门，正适合横着比"是事实句 ✓

**验收**：AC-FE-LINES-01、02、03。

## 5. 对照（Compare）

**目的与来源**：两条线各推几幕后横着比——杀手功能，不是 diff 弹窗（PRD §8.3、§8.5、§9.1、§17.2 对照视图；原型 v3 对照页）。

**路由与进入**：`/channels/:channelId/compare?a=&b=`；平行线页"对照两条线"；书房"两条线待对照"。

**布局**
```
┌ 对照 · 第八幕的命门                                                                          ┐
│ 「读到遗信之后——对质，还是隐忍。」下面是两条线各自推进之后的差别。这里只陈列查得到的差异，不替你判断哪条更好。 │
│ 正传 · 对质  已推到第十二幕          │  平行 · 隐忍  已推到第十一幕                                 │
│ ── 差异项逐幕清点  同一幕里，两边世界不同之处的条数 ──                                              │
│   14 幕九    11 幕十    9 幕十一                                                                 │
│   三幕过去，差异还有九条——这个分歧仍然活着。若逐幕清点降到零，说明两条线已殊途同归：那是一个没有后果的选择。 │
│ ── 此刻的差别 · 终态差异 ──  (Table: 主题 | 正传 | 平行)                                            │
│   李四在哪 │ 出城，去向不明… │ 仍在城中，照常经商…                                                 │
│ ── 只在一条线上发生的事 · 独占事件 ──                                                               │
│   幕九  酒馆当众对质…                                                                            │
│   幕十  张三尾随至码头，目击…   → 把「三号仓由周衡的人看守」捡回正传  / ✓ 已捡回正传——它现在两条线里都成立  │
│ ── 谁的命运岔开了 ──  李四：亡命之人 │ 表面上的旧友    王五：被迫选边 │ 置身事外                        │
│ 定谁为正传，另一条自动留作番外。番外不删——随时回得去，设定也捡得回来。 [先不定，继续并行] [以「隐忍」为正传] [维持「对质」为正传] │
```

**组件**：`Page`、`widgets/CompareHeader`（两侧 `BranchLabel` 墨 / 靛）、`widgets/DiffCountRow`（数字 + 幕号的文字行，**不是柱状图**）、`ui.Table`（终态）、`widgets/ExclusiveEvents`（每条带可选"捡回正传"）、`widgets/FateRow`、底部三按钮。

**数据**：`qk.compare(channelId, a, b)`（`Comparison`：`fork_act_id` `a/b: BranchHead` `per_depth_diff[]` `terminal_diffs[]{entity_id, a_facts[], b_facts[]}` `exclusive_events[]{branch, act_depth, event_id}` `fates[]`）、`qk.timeline(channelId)`（分岔幕标题与方向摘要作页头）、`qk.facts(worldId, {branch})` 解析 fact 全文、`qk.entities` 解析名字。断言：响应头 `X-LLM-Calls: 0`（E2E 校验 AC-INS-03）。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `pick-fact`（终态差异中另一条线的 fact；独占事件旁若 API 提供相关 fact 亦可） | `POST /facts/{id}/pick {target_branch_id: canon}` → `201 Fact`（响应若含自动开的整理草稿，Toast 追加"已开一幕整理草稿，回舞台定稿即生效"） | `fact.created` → 失效 `facts` `compare`；行内状态"✓ 已捡回正传——它现在两条线里都成立" |
| `set-canon`（"以 X 为正传"） | `PUT /channels/{id}/canon {branch_id}` + 对另一条 `PATCH /branches/{id} {status: abandoned}`（D-040："另一条自动留作番外"）| `canon.changed` `branch.updated` → 失效 `timeline` `channels`；页头两侧标签互换墨 / 虚 |
| 先不定 | 返回平行线页 | |

**状态**：任一线未推过分岔幕 → 页面替换为一句"先把两条线都推过第 N 幕的命门，再横着比"+ 返回；`per_depth_diff` 末项为 0 → 文字改为"到第 N 幕，两边已看不出差别——这个分歧没有留下后果"（仍是观测句）；加载 → 三块 `Skeleton`；角色视图 → 不可达。

**硬约束自查**：①差异用条数与事实句，无分数 ✓ ②"对照 / 正传 / 番外 / 捡回"✓ ③不可达 ✓ ④捡回是一下点选 ✓ ⑥"纯查询 · 不新增花费"来自平行线页入口 ✓ ⑦"这个分歧仍然活着"是对计数的陈述，页头明说"不替你判断哪条更好"✓

**验收**：AC-FE-COMPARE-01 ~ 04。

## 6. 世界（World）

**目的与来源**：设定的浏览与编辑；看出"属于世界"与"只属于这次"，以及把后者上提的动作（PRD §7.1、§7.4.2、§10、§17.2 世界；§7.2 Graph；§9.2 / §9.5 内嵌观测）。原型 v3 未覆盖，本设计补全。

**路由与进入**：`/worlds/:worldId`（世界上下文：全部世界层设定 + 各剧本的"只属于这次"分组）与 `/channels/:channelId/world`（剧本上下文：只显示当前线生效的设定，侧栏语义同 README 所述）。

**布局**
```
┌ 雾郡 · 世界   人物 12 · 设定 47 条            [＋ 人物 / 地点 / 物件 / 势力] [＋ 手写一条设定] [导出模组] ┐
│ [人物与地点] [设定] [关系图] [素材]                                                                 │
│ 设定 ── 筛选：属于世界 / 只属于这次 · 谁知道 · 搜索                                                       │
│ 世 周衡与李四是宿敌            第七幕定（正传）  所有人知道          [修订] [撤回] [谁知道]                │
│ 此 王五欠张远一笔没还清的人情   第十二幕 · 长夜的信 · 只属于这次  只有王五、张三知道  [收进世界] [修订]      │
│    从未产生后果 · 已 6 幕                                       (内嵌观测)                          │
│ 世 兄长留下的黄铜钥匙在张三手里  第三幕定  ·  悬置 8 幕                                                  │
│ 世 李四三年前在雾郡  自第十二幕起不再作数（本幕裁决）                                                     │
```

**组件**：`Page`、`Tabs`、`entities/entity/EntityList` + `Drawer`（角色档案：persona / voice / motivation / initial_beliefs / play_notes，`sheet` 仅跑团；顶部画像区：`avatar_ref` 大图 + `[换一张…]`（从素材库挑 / 上传）+ `[生成画像…]`（`features/generate-media`，`purpose: portrait`，见 §6.1）；地点实体多一块"场景图 / 环境音"槽位）、`entities/fact/FactRow`（`Badge glyph="世"|"此"`、来源幕、谁知道、不再作数、内嵌观测句）+ `Drawer`（`FactDetail`：修订链、终止记录、引用情况）、`widgets/RelationGraph`（力导向或分层布局，节点 = 实体，状态边带区间标签、事件边虚线带幕号，冲突边朱色；`modality=believed` 的边用"以为"样式：作者视图点线并附"张三以为"，角色视图下自己的信念实线、他人信念点线）、`Dialog`（手写设定：语句 + 可选三元组 + 谁知道 + 排版层）。

**数据**：`qk.world(id)`、`qk.entities(id, {kind, q})`、`qk.facts(id, {layer, channel, branch, effective: 剧本上下文为 true, q})`、`qk.fact(id)`（`terminations[]` `revision_chain[]` `references{last_depth, count}`）、`qk.graph(id, branch)`（`nodes[] state_edges[] event_edges[] conflicts[]`）、`qk.deadFacts(id, branch)`（内嵌"从未产生后果"）。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `promote-fact`（收进世界） | `POST /facts/{id}/promote {knowledge?, presentation?}` | `fact.created` `fact.terminated` → 失效 `facts` `graph`；Toast `tone="moss"`"已收进世界——所有平行线都作数了" |
| `revise-fact` | `POST /facts/{id}/revise {statement, structured?}` | 行内显示"已修订，旧说法自此不再作数" |
| `retract-fact` | `POST /facts/{id}/retract {note?}` | 确认弹层"这条设定将不再作数（可在修订记录里看到）" |
| 谁知道 / 排版层 | `PATCH /facts/{id}/knowledge {knowledge, presentation}` | |
| `handwrite-fact` | `POST /worlds/{id}/facts {...}` | |
| 实体 / 档案 | `POST /worlds/{id}/entities` `PATCH /entities/{id}` `DELETE /entities/{id}`（归档） | |
| 观测句点击 | 导航到来源幕（舞台 `?branch=&act=`）| |

**状态**：剧本上下文空态"这条线上还没有生效的设定——推一幕，或手写一条"；世界上下文空态"先立几条设定，再上人物"；角色视图（`/channels/:id/world?as_seat`）→ 只显示 `scope=common` 或 `known_by` 含该角色的设定，无层标记、无收进世界、无观测（AC-ACC-02）；关系图页签仍可用，但请求带 `as_seat`，得到的是"我以为的世界"（`RelationGraph` 把 `own=true` 的信念边画实线、他人信念虚线、无冲突高亮，标题改为"我所知道的关系"；AC-WLD-08）；`E_FACT_NOT_CHANNEL_LAYER` → Toast"它已经属于世界了"。

**硬约束自查**：①"悬置 8 幕 / 从未产生后果"是计数 ✓ ②"属于世界 / 只属于这次 / 不再作数 / 收进世界"✓ ③角色视图收窄 ✓ ④收进世界一下点选 ✓ ⑤— ⑥— ⑦✓

**验收**：AC-FE-WORLD-01 ~ 04。

### 6.1 素材（Media Library，世界页页签）

**目的与来源**：一个世界的图片与音频都在这里：上传、打标签、挂到人物 / 地点 / 剧本 / 幕上、按世界画风生成（`19-media.md`、`18-mediagen.md`；原型验收"头像"；本设计 `01-scope.md §5.9`）。它是作者的工作台，角色视图不进入此页。

**路由与进入**：`/worlds/:worldId?tab=media`；人物抽屉"换一张 / 生成画像"、舞台"给这一幕配一张图"都以 `Dialog` 形式打开本页的子组件，不跳页。

**布局**
```
┌ 雾郡 · 素材   图片 23 · 音频 4          画风：水墨 ▾ [管理画风…]     [上传…] [生成…]                    ┐
│ 筛选：全部 / 画像 / 场景图 / 封面 / 配乐 / 环境音 / 音效  ·  只看：上传的 / 生成的 / 导入的  ·  搜索         │
│ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐                                              │
│ │        │ │        │ │  ♪ 3:12 │ │  生成中 │ │        │   ← 网格；音频卡显示波形占位与时长；生成中的卡显示进度   │
│ │ 张三·画像│ │ 城南酒馆 │ │ 雨夜配乐 │ │ ▓▓▓░ 2/2│ │ 封面    │                                              │
│ │ 生成 · 挂在 张三│ 上传 · 第十二幕 │ …                                                                  │
│ └────────┘ └────────┘ └────────┘ └────────┘ └────────┘                                              │
│ 生成记录 ⌄  （最近 20 条：用途、描述前 40 字、模型、张数、约 ¥ / 实际 ¥、状态）                              │
```

**组件**：`widgets/MediaLibrary`（`MediaGrid` 虚拟化网格 + `MediaCard`（缩略图 `useMediaUrl(id, 'thumb')`、出处 `Badge`："上传 / 生成 / 导入"、挂载处、音频 `WaveformPlaceholder` + 时长）+ `Drawer`（`MediaDetail`：大图 / 播放器、标题 / 说明 / 标签 / 授权说明可编辑、出处**只读**（生成的显示模型与描述快照）、"谁在用"列表、`[挂到…]` `[设为画像]` `[归档]` `[彻底删除]`）；`features/upload-media`（`Dropzone`，多文件，进度条，重复文件提示"已经有这一张了"）；`features/generate-media`（`Dialog size="lg"`：用途 `SegmentedControl` → 来源（选人物 / 选幕 / 自由）→ `[从设定生成描述]`（`POST prompt-draft`，`polish=false`，按钮旁显示"不花钱"）→ 描述 `Textarea`（标签"描述"）+ "不要出现的东西" + `[帮我润色 · 约 ¥]`（`polish=true`）→ 画风 `Select` + 张数 / 尺寸 / 时长 → `Button cost`"画 2 张 · 约 ¥0.30"（`dry_run` 防抖报价；`cost_unknown` 时显示"未知价格"）→ 提交后卡片进网格；`E_MEDIA_POLICY` 时整个入口隐藏）；`features/bind-media`（`Popover` 选目标与槽位 + "谁看得见"：所有人 / 只有…（与设定的"谁知道"同一个 `KnowledgePicker` 组件）；缺省"所有人"；给设定配插图时不显示此项并提示"跟着这条设定走"；单槽位替换前确认"会换掉现在这张"）；`features/set-portrait`（`PATCH /entities/{id} {avatar_ref}`）；`features/manage-style-presets`（`Drawer`：列表、新建 / 编辑：名字、前缀、后缀、不要出现的东西、钉定模型（`qk.mediaModels`，允许显示模型名 `glossary-exception`）、参考图（从库里选 `role=reference`）、设为缺省）。

**数据**：`qk.media(worldId, filters)`、`qk.mediaAsset(id)`、`qk.bindings(target)`、`qk.stylePresets(worldId)`、`qk.generations(worldId)`、`qk.mediaModels()`、`qk.policy()`（`media.generation_enabled`）；世界流 `media.*` / `binding.changed` / `generation.*`。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `upload-media` | `POST /worlds/{id}/media`（multipart，`upload()` 带进度）| `media.created` → 失效 `media`；`200 created:false` → Toast"已经有这一张了" |
| `generate-media` | `POST /worlds/{id}/media/prompt-draft` → `POST /worlds/{id}/media/generations`（`dry_run` 报价 / 正式）| `generation.progress` 补丁卡片；`generation.succeeded` → 失效 `media`；`failed(reason=content_policy)` → 卡片内文案"对方拒绝画这个描述，换个说法试试"；部分产出 → "对方过滤掉了 1 张" |
| `bind-media` / 取下 / 改谁看得见 | `POST /worlds/{id}/media/bindings` / `DELETE /media/bindings/{id}` / `PATCH /media/bindings/{id}/knowledge` | `binding.changed` → 失效 `bindings` `slots`；世界页 `FactRow` 溢出菜单"配一张插图"走同一 feature（`target.kind=fact`），`FactDetail` 抽屉显示插图缩略图 |
| `set-portrait` | `PATCH /entities/{id} {avatar_ref}` | 失效 `entities` |
| 编辑元数据 | `PATCH /media/{id}` | 出处字段无编辑控件 |
| 归档 / 彻底删除 | `DELETE /media/{id}` / `?purge=true` | `E_MEDIA_IN_USE` → 抽屉里高亮"谁在用"，不弹错误 |
| `manage-style-presets` | `/worlds/{id}/style-presets` 系列 | 失效 `stylePresets` |

**状态**：空态"还没有素材——上传几张，或按这个世界的画风生成一张"；无任何生成提供方且 `generation_enabled` → 生成对话框顶部 `Banner tone="muted"`"还没有能画画的钥匙，可以接一个 ComfyUI（零花费）或在设置里放一把"；`E_MEDIA_CONTENT_MISSING` → 卡片显示"文件不见了"并链接到"数据在哪"。

**硬约束自查**：①无评分 ✓ ②"描述"而非 prompt、"画风"而非 style preset、"上传的 / 生成的"出处词 ✓ ③角色视图不进入本页；舞台上的素材按可见性过滤（AC-MED-04）✓ ⑥每次生成先看约 ¥（`quote_before_run` 同理）✓ ⑦出处标记永远显示，生成的不能改成上传的 ✓

**验收**：AC-FE-MEDIA-01 ~ 04。

## 7. 诊断（Insights）

**目的与来源**：五项观测——分歧衰减 / 伏笔悬置 / 相抵 / 桌外 / 死设定（PRD §9、§17.1-7、§17.2 诊断报告）。

**路由与进入**：`/channels/:channelId/insights?branch=`；TopBar 页签。

**布局**：`Page` + 五张观测卡（纸材质，楷体红批语气），每卡若干观测句，每句可点定位：
```
┌ 分歧衰减  第八幕「对质 / 隐忍」                     ┐ ┌ 伏笔悬置                                   ┐
│ 幕九 14 · 幕十 11 · 幕十一 9                        │ │ 兄长的钥匙  第三幕埋下，此后 8 幕未再提起 → 第三幕 │
│ 三幕过去差异还有九条                                 │ │ 沈娘子      第五幕出现，此后 6 幕未再出现        │
└──────────────────────────────────────────────────┘ └──────────────────────────────────────────┘
┌ 死设定  写了这么多设定，哪些是活的？                 ┐ ┌ 相抵（待裁决 1）                              ┐ ┌ 桌外（跑团写法）      ┐
│ 「李四对酒精过敏」 第五幕写入，此后 26 幕从未产生后果 │ │ 「李四三年前已离开」与「李四三年前在雾郡」→ 第十二幕 │ │ 「这个谜题我看不懂…」stuck │
└──────────────────────────────────────────────────┘ └──────────────────────────────────────────┘ └────────────────────┘
```

**组件**：`widgets/ObservationCard`（标题 + 观测句列表 + 空态句）、`AnnotationMark` 语气的句子、`DiffCountRow`（复用对照页）。

**数据**：`qk.diagnostics(channelId, branch)`（`decay[]`（每个分岔点一组）`suspensions[]` `dead_facts[]` `open_conflicts` `ooc_signals[]`）、`qk.permissions(channelId)`（`ooc_channel=off` 时桌外卡不渲染）、`qk.timeline` 解析幕标题。

**动作**：观测句点击 → 舞台 `?branch=&act=`（幕）或世界页 `FactDetail` 抽屉（设定）；相抵卡的"去裁决" → 舞台该幕总结浮层。无写操作。

**状态**：无分岔 → 分歧衰减卡空态"还没有命门——只有一条路的时候，谈不上分歧活不活"；一切为空 → 整页一句"暂时没有值得指出的：设定都在被用，没有悬着的线头"；角色视图不可达。

**硬约束自查**：①卡内没有任何评分 / 星级 / 百分比 UI，只有计数与幕号 ✓ ②"相抵 / 桌外 / 命门"✓ ③不可达 ✓ ④— ⑤— ⑥— ⑦每句都是"第 N 幕写入，此后 M 幕…"的事实句；不出现"设计得不好"✓

**验收**：AC-FE-INSIGHT-01、02。

## 8. 导出（Export）

**目的与来源**：两种投影——剧本（设定 + 发生的事）与模组（只取属于世界的设定）；三层格式（PRD §7.4、§7.4.6、§17.2 导出；原型验收"下载 JSON / Markdown，或通过浏览器打印保存 PDF"）。

**路由与进入**：`/channels/:channelId/export`（缺省剧本，分支缺省正传）与 `/worlds/:worldId/export`（模组）；剧本设置"出口"；世界页"导出模组"。

**布局**
```
┌ 出口  同一个世界，两种拿走的方式                                                        ┐
│ ┌ 导出剧本 ─────────────────────────────┐ ┌ 导出模组 ────────────────────────────────┐ │
│ │ 设定 + 发生的事，按叙述顺序——这部剧本完整的样子 │ │ 只取属于世界的设定——守卫会回到门口站着，这条演出里 │ │
│ │ 平行线：[正传 · 对质 ▾]                  │ │ 发生的事不跟着走                              │ │
│ └───────────────────────────────────────┘ └──────────────────────────────────────────┘ │
│ 格式： (●) JSON  ( ) Markdown  ( ) 打印为 PDF   ( ) Foundry VTT  后续                          │
│ [ ] 润色成散文（可选，会产生花费）                                                              │
│ ┌ 预览 ───────────────────────────────────────────────────────────────────────────────┐ │
│ │ （iframe：GET /exports/{id}/preview，纸样式，读给玩家听的加框 / 只有主持人看的灰底）              │ │
│ └─────────────────────────────────────────────────────────────────────────────────────┘ │
│ [下载]  [打印…]   打印为 PDF：在浏览器的打印对话框里选"存储为 PDF"                                  │
```

**组件**：`Page`、两张投影卡（`SegmentedControl` 语义）、`Select` 分支、格式 `SegmentedControl`（Foundry `later`）、`Toggle`（润色）、预览 `iframe`（引用 `ui/print.css`）、`Button`。

**数据**：`qk.timeline(channelId)`（分支列表）、`qk.export(id)`（`ExportJob`：status / artifact_ref）、`qk.policy()`。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `export-projection` | `POST /exports {kind, world_id\|branch_id, format, options: {prose_polish}}` → `201 ExportJob`（json / markdown 同步 `ready`；pdf / foundry 202） | `export.ready` → 预览刷新、下载可用 |
| 预览 | `GET /exports/{id}/preview`（html） | iframe |
| 下载 | `GET /exports/{id}/download` | 浏览器下载 |
| 打印 | `iframe.contentWindow.print()`（预览文档已含 `@media print`） | |

**状态**：渲染中 → 按钮 `loading` + 预览 `Skeleton`；`E_EXPORT_FAILED` → Toast 附 renderer 名（内部词以括注形式仅在"查看原因"里出现）；润色开启时预览顶部静默一行"这份文字经过润色；结构与内容仍完全来自你的设定与发生的事"；角色视图不可达。

**硬约束自查**：①✓ ②"剧本 / 模组 / 属于世界 / 发生的事 / 读给玩家听的 / 只有主持人看的"✓ ③— ④— ⑤— ⑥润色会产生花费已明示 ✓ ⑦✓

**验收**：AC-FE-EXPORT-01 ~ 03、AC-FE-SETTINGS-04（入口）。

## 9. 剧本设置（Settings）

**目的与来源**：设置页 = 权限矩阵的用户形态（PRD §8.6、§10.2"权限矩阵显示为模式设置"、§13.3 成本、P3 席位；原型 v3 设置页）。

**路由与进入**：`/channels/:channelId/settings`；TopBar 页签。

**布局**：`Page` 四节。
```
写法  编剧与跑团，是同一张桌子的两种坐法
  [编剧 ✓ 当前] 你给目的地……偏离是意外收获      [跑团  后续] 你给障碍……角色不听话，才测得出模组扛不扛得住
  旁白      由驱动席描述环境、推进场景——所有席位都看得见                         [开]
  幕前指令  开幕前给单个角色递话——只有收令的角色看得见。编剧写法的核心               [开]
  私下交谈  角色可以背着旁人说话；同场的人只看见「有事发生」，看不见内容             [开]
  桌外说话  角色跳出戏来议论（「这谜题我看不懂」）——跑团写法的诊断口                [关]
  裁定      骰子与难度判定，结果公开、过程不公开                                    [关]
  换成跑团写法时，幕前指令会被关死——预设了结局，就测不出玩家会不会绕开你的第二幕。
席位  谁在桌上，由谁来演
  张三 铁匠 · 寡言，认死理。他以为兄长死于矿难。  [角色档案] [改由我演] [Agent 演]   …   [＋ 空席  后续]
花费与模型  花的是你自己的钥匙，所以每一笔都让你看见
  你的钥匙  sk-····  实测可用 · 本月已花 ¥10.04   [换一把 →（全局设置）]
  分层用模型  命门幕用好模型，过场幕用省的                                          [开]
  本地模型    接一个跑在你自己机器上的模型：零花费的入口，数据也不出这台机器  [接一个…]  [关]
  并行上限    同时最多推进 两条 线；开第三条时会先问你一次                             [改]
  开演先报价  每幕推演前，先告诉你这一幕大约要花多少                                  [开]
出口  同一个世界，两种拿走的方式   [导出剧本…] [导出模组…]
```

**组件**：`Page`、写法两卡（`later` 由 `policy.trpg_enabled`）、`Toggle`（五机关；被矩阵蕴含约束关死的用 `locked`）、`SeatCard` 列表 + `Drawer` 档案、`Field` 数字步进（并行上限 / 默认轮数）、`Toggle`、`Button`。

**数据**：`qk.permissions(id)`（`PermissionMatrix`）、`qk.channelSettings(id)`（`ChannelSettings`：分层覆盖、并行上限、默认轮数、报价）、`qk.seats(id)`、`qk.entities(worldId, {kind: character})`（加席位）、`qk.providers()`（掩码与可用性摘要）、`qk.usageGlobal('month')`、`qk.models()`（本地端点列表）、`qk.policy()`。

**动作**
| feature | 端点 | 回流 / 说明 |
|---|---|---|
| `edit-permissions` | `PUT /channels/{id}/permissions` | 切到 `preset=trpg` 时先在客户端按蕴含约束改写：`director_channel=off` `narrator=on` `adjudication=on`，并把幕前指令 `Toggle` 置 `locked`；服务端仍校验，`E_PERMISSION_MATRIX` → Toast 并回滚开关（AC-FE-SETTINGS-01）|
| 改机关 | 同上（单字段） | `preset` 自动变为 `custom` 并在写法卡上标"自定" |
| `edit-seats` | `POST /channels/{id}/seats` `PATCH /seats/{id} {occupant}` `DELETE /seats/{id}` | `seat.changed`；`E_SEAT_IN_USE` → Toast"这个席位已经演过戏了，可以换人，不能撤掉" |
| 空席 / 邀请（P2） | `POST /channels/{id}/invites {seat_id, expires_in}` → `{url}` | 复制链接；`later` 直到 M8 |
| 花费与模型 | `PUT /channels/{id}/settings` | 钥匙本身在全局设置改（`manage-keys`），此处只读摘要 + 跳转 |
| 出口 | 导航 `/channels/{id}/export` | |

**状态**：`trpg_enabled=false` → 跑团卡 `later`，其下开关仍可读；保存中 → 行内 `loading`；角色视图不可达。

**硬约束自查**：①✓ ②"写法 / 机关 / 幕前指令 / 私下 / 桌外 / 裁定 / 你的钥匙"——"模型"仅出现在本页花费与模型节（术语表例外）✓ ③— ④— ⑤— ⑥本月已花、报价开关 ✓ ⑦✓

**验收**：AC-FE-SETTINGS-01 ~ 04、AC-FE-STAGE-02（席位换人的另一入口）。

## 10. 全局设置（Global Settings）

**目的与来源**：钥匙、路由、外观、个人档案、货币（PRD §13.3 成本透明、§12.3 本地模型；原型验收"主题 / 头像 / 继续体验"）。

**路由与进入**：`/settings`；TopBar 右上头像菜单；剧本设置"换一把 →"。

**布局**：`Page` + `Tabs`：`钥匙与服务` / `用哪些模型` / `外观` / `我` / `货币与语言` / `数据在哪`。

| 页签 | 内容 | 数据 / 端点 |
|---|---|---|
| 钥匙与服务 | 每个提供方一行：掩码、`kinds` 标记（文字 / 画与音）、`[实测]`（延迟）、`[换一把]`（内联输入，提交后只回显掩码）；本地端点列表 `[接一个…]`（名称 + 地址；类型：对话模型 / ComfyUI） | `qk.providers()`；`PUT /settings/providers`；`POST /settings/providers/{name}/test` |
| 用哪些模型 | 一、缺省模型（D-057）：三个槽位（缺省 / 便宜 / 嵌入）的模型选择（目录下拉 + 可手填任意 `provider:model`），空 = 自动并显示此刻实际会用的模型，强制模型（FIRESIDE_MODEL）时提示；二、Agent 角色模板：每个角色一张卡（演员 / 导演 / 旁白 / 总结 / 方向助手 / 驱动席）——模型、命门幕模型、系统提示词、缺省工具、技能（从可用技能里勾选）、工具结果外溢与自动压缩的开关和阈值，`[保存]` `[恢复缺省]`；三、画与音：用途（画像 / 场景图 / 封面 / 配乐 / 环境音 / 音效）→ 模型下拉（按模态与可用性过滤）+ "本地可用时优先本地" 开关 | `qk.modelDefaults()` `qk.agentTemplates()` `qk.models()` `qk.mediaRouting()` `qk.mediaModels()`；`PUT /settings/model-defaults`、`PUT / DELETE /agent-templates/{role}`、`PUT /settings/media-routing` |
| 外观 | 明暗（跟随系统 / 亮 / 暗）、视觉方向（书房 / 世界手札 / 雾中剧场）——切换即时生效（`ThemeRoot` 改根属性，不重挂载） | `qk.preferences()`；`PUT /settings/preferences` |
| 我 | 显示名、头像（`POST /media` 全局上传 → `PUT /settings/preferences {avatar_ref}`；或从内置的几枚里选，内置头像随包分发为 `provenance.kind=sample` 的全局素材）| `qk.preferences()`；`POST /media`；`PUT /settings/preferences` |
| 货币与语言 | 显示货币、汇率（手工，Q-016）、语言（zh-CN；en 后续） | 同上 |
| 数据在哪 | 只读："这一切都存在你自己的机器上"+ 数据目录路径（数据库与素材两行）+ 备份说明（"备份请连 `blobs/` 一起"）；`[检查一下]` → `/doctor` 结果表；`[清理没人用的素材文件]`（先 `dry_run` 显示"可释放 xx MB"再确认）| `GET /doctor`；`POST /media/gc` |

**动作**：`manage-keys`（PUT providers → 失效 `providers` `models`）、`test-provider`、`save-preferences`（乐观更新：先改根属性，失败回滚并 Toast）。

**状态**：无任何钥匙且无本地端点 → 页顶 `Banner tone="muted"`"还没有钥匙。可以先用离线占位内容体验，或接一个本地模型（零花费）"；实测失败 → 行内 `E_PROVIDER_UNAVAILABLE / E_PROVIDER_REJECTED` 文案。

**硬约束自查**：①✓ ②本页允许"模型"一词（术语表例外，注释 `glossary-exception`）✓ ⑥本月已花可从"钥匙与服务"看到 ✓ 其余不适用。

**验收**：AC-FE-SHELL-04、AC-FE-SETTINGS-03（钥匙与本地模型部分）。

## 11. 导入（Import）

**目的与来源**：加载模组 → 新世界 → 开桌（原型验收 P0）；规则书导入落世界层（PRD §11.1）；官方版不开任意 PDF 入口（PRD §12.1 / §12.4）。

**路由与进入**：`/import?into=<wld>`；书房"导入规则书…"、向导"从规则书导入"、世界页"导入到这个世界"。

**布局**
```
┌ 导入                                                                                             ┐
│ ┌ 加载模组 ──────────────────────────┐ ┌ 从规则书 / 设定集导入 ───────────────────────────────────┐ │
│ │ 别人分享的、或你自己导出的模组文件（.json）│ │ 开放授权的规则书（如 SRD）、你自己的设定笔记（.md / .txt）         │ │
│ │ 会变成一个新的世界；这次演出里发生的事  │ │ 拆成属于世界的设定，导入前逐条给你看                                 │ │
│ │ 不会跟着来                            │ │ 关于 PDF：官方版本不提供任意 PDF 的导入入口——这个项目不为洗稿而建。你 │ │
│ │ [选择文件…]  导入到：(●) 新世界 ( ) 雾郡 │ │ 自己的材料请先转成文字。                                            │ │
│ └────────────────────────────────────┘ └──────────────────────────────────────────────────────┘ │
│ 审阅  已读 12 / 40 段                                                                                │
│ [✓] 世 阿兹拉之潮每十年涨一次      (提议)     [✓] 人物 灯塔看守人  (提议)     [!] 相抵：与既有「…」        │
│ [全部接受] [只接受勾选] [放弃这次导入]                                                                  │
```

**组件**：`Page`、两卡 + 文件选择（`accept` 由 `policy.import.allow_pdf` 决定是否含 `.pdf`）、`ImportProgress`（"已读 n / total 段"文字，非百分比条）、`Table`（`ImportItem`：`Badge` 世 / 人物 / 地点、状态 proposed / conflicted、勾选）、`Button`。

**数据**：`qk.policy()`、`qk.worlds()`（导入到既有世界）、`qk.import(id)`（`ImportJob` + `items[]` 分页）；进度：订阅 `GET /worlds/{world_id}/stream` 的 `import.progress`（`world_id` 取自 202 响应），无 SSE 时每 2 秒轮询 `qk.import(id)`。

**动作**
| feature | 端点 | 回流 |
|---|---|---|
| `load-module` | `POST /imports/module`（multipart；`into_world_id?`）→ `201 ImportJob(done) + world_id` | 失效 `worlds`；Toast"已加载为新世界"+ 导航 `/worlds/{world_id}`，页顶 CTA"在此世界开一部新剧本"（向导预选） |
| `import-rulebook` | `POST /imports/rulebook`（multipart）→ `202 ImportJob` | `import.progress` → `ImportProgress`；`status=proposed` → 审阅表 |
| `accept-import` | `POST /imports/{id}/accept {all: true}` / `{item_ids}`；`POST /imports/{id}/reject` | 失效 `facts` `entities` `worlds`；Toast"已收进世界 N 条设定、M 个人物" |
| 相抵项 | 行内展开两侧文本，选"用导入的 / 留既有的"（走 accept / reject 单项） | |

**状态**：`E_IMPORT_INVALID` → Toast 附路径（"文件第 … 处不合格式"）；`E_IMPORT_POLICY` → Toast + 立场说明保留在卡内；导入到既有世界时相抵项以 `Badge tone="vermilion" glyph="抵"` 标出；角色视图不可达。

**硬约束自查**：①✓ ②"模组 / 世界 / 属于世界的设定"✓ ⑦"这个项目不为洗稿而建"是立场句而非评判 ✓ 其余不适用。

**验收**：AC-FE-IMPORT-01、02。

## 12. 剧场（Theatre，P2）

**目的与来源**：以角色身份游玩：全屏视觉小说舞台、认领角色、"我所知"、行动与私聊、存档续玩（原型验收说明方向 C 与验收路径 3–4、8–9；PRD §3.2 真人受邀、P3 席位等价、§6.3 角色视图）。

**路由与进入**：`/theatre/:channelId`；客人从邀请链接 `POST /invites/{token}/claim` 后进入；拥有者从舞台席位弹层"进剧场演"。

**布局**（`data-direction="theatre"` 强制）
```
┌ 你是 张三 · 铁匠                                   〔第十二幕 · 夜 · 城南酒馆〕    [我所知] [退出] ┐
│                                                                                              │
│                     周衡：「张师傅深夜喝茶，倒是稀客。」                                        │
│                     〔王五与周衡在柜台后低声交谈了片刻〕                                        │
│                                                                                              │
│ ┌ 该你了 ─────────────────────────────────────────────────────────────────────────────┐ │
│ │ 说： ______________________________   做： ______________________   [出手]  [找人私下说…] │ │
│ └─────────────────────────────────────────────────────────────────────────────────────┘ │
```

**组件**：`TwoPlaneLayout`（纸退为字幕带）、`Speech` / `Narration` / `StageCue` 大字号变体、`Drawer`"我所知"（两栏：我知道的设定 / 我记得的事）、`HumanTurnTray`、`Popover` 私下对象选择（仅在场席位）。

**数据**：`qk.me()`（客人：`bound_seat_id`；拥有者：从席位弹层带入 `seatId`）、`qk.screen(channelId, branch, asSeat)`、`qk.act(draftActId, asSeat)`（只含 `runs` 状态与 `capabilities`）、`qk.facts(worldId, {branch})` 带 `as_seat`（"我知道的设定"）、`qk.seats(channelId)`；SSE `?as_seat=`（只收 `run.awaiting_human` 给本席位、`event.appended` 受众含本席位）。

**动作**：`human-turn`（`POST /runs/{id}/human-turn`）；私下：`POST /acts/{id}/sub-channels` 由驱动席开辟——玩家侧只能**申请**：按钮"向主持人申请私下说" → `POST /acts/{id}/requests {kind: private, with_seat_ids}`（产生仅驱动席可见的 `request` 事件），随后等待 `subchannel.opened`；私聊开通后在其中发言走 `POST /sub-channels/{id}/messages`；存档续玩：服务端本就持久，前端只在 `localStorage` 记最后路由，重进直达（AC-FE-THEATRE-04）。

**状态**：未轮到 → 托盘灰置"还没轮到你"；`E_VISIBILITY_DENIED` → 静默（不提示存在被隐藏的内容）；客人请求带其他 `as_seat` → 服务端忽略（AC-ACC-03），前端不提供切换入口；断线 → 顶部一行"连接中断，正在重连"。

**硬约束自查**：①✓ ②"我所知 / 私下 / 主持人"✓ ③整页即角色视图，退出按钮常驻 ✓ ④— ⑤— ⑥角色视图不显示花费（花费是作者私事）✓ ⑦✓

**验收**：AC-FE-THEATRE-01 ~ 04、AC-FE-VIEW-01。

## 13. PRD §17.1 硬约束 × 界面

| 界面 | ① 不像评分工具 | ② 零技术词 | ③ 视图显式切换 | ④ 小决策非队列 | ⑤ 换路像撤销 | ⑥ 代价与花费可见 | ⑦ 观测不评判 |
|---|---|---|---|---|---|---|---|
| 书房 | ✓ | ✓ | 进入即退出角色视图 | — | — | 累计 | "两条线待对照" |
| 向导 | ✓ | ✓ | — | — | — | — | ✓ |
| 舞台 | 稿纸 + 朱批 | ✓ | 横幅 + 信息收窄 + 出手托盘 | 候选 / 冲突 / 提醒一下点选 | 浮层脚注 | 按钮报价 + 顶栏 | 方向内 / 方向外 |
| 平行线 | ✓ | 不像版本控制图 | 不可达 | — | 每节点一步且明示不删 | ×2 + 累计 + 推进报价 | ✓ |
| 对照 | 条数与事实句 | ✓ | 不可达 | 捡回一下点选 | 番外不删 | "不新增花费" | 页头声明不判优劣 |
| 世界 | 计数 | ✓ | 角色视图只见所知 | 收进世界一下点选 | — | — | 悬置 / 从未产生后果 |
| 诊断 | 无评分 UI | ✓ | 不可达 | — | — | — | 全部事实句 |
| 导出 | ✓ | ✓ | 不可达 | — | — | 润色会产生花费 | ✓ |
| 剧本设置 | ✓ | 例外：花费与模型节 | 不可达 | — | — | 本月已花 / 报价开关 | ✓ |
| 全局设置 | ✓ | 例外：模型页签 | — | — | — | 本月已花 | ✓ |
| 导入 | 计数进度 | ✓ | 不可达 | 批量接受 + 相抵单审 | — | — | 立场句 |
| 剧场 | ✓ | ✓ | 整页即角色视图 | — | — | 不显示（作者私事） | ✓ |

守护的不变式：INV-1（所有角色视图数据只走 `as_seat`，D-032 独立查询键）、INV-8（全部文案走术语表；无评分组件）、INV-9（报价与累计常驻）。
