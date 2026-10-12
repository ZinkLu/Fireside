# 03 · 领域模型

本文是所有模块文档的公共词典：实体、字段、状态机与关键算法在这里**唯一定义**。模块文档只引用与展开，不重复定义、不擅自改名。

## 1. 限界上下文地图

```mermaid
flowchart LR
  subgraph 资产
    W[world<br/>世界 · 实体 · 设定 fact · 终止记录]
  end
  subgraph 运行时
    C[channel<br/>剧本/牌局 · 权限矩阵 · 席位 · 子channel · 事件 event]
    T[timeline<br/>幕 act · 平行线 branch · 正传]
    R[rehearsal<br/>方向 · 推演运行 · 总结 · 设定候选]
    M[memory<br/>hydration · 蒸馏 · 独白]
    AG[agents<br/>档案 · 角色模板 · 工具 · 调用记录]
  end
  subgraph 整理与洞察
    CU[curation<br/>候选决策 · 冲突 · cherry-pick · 上提]
    I[insight<br/>提醒 · 对照 · 五项诊断 · 折叠]
    AU[authoring<br/>创作提案 · 问答 · 小说导入]
  end
  subgraph 出入口
    E[export 导出]
    IM[import 导入]
  end
  subgraph 支撑
    L[llm 模型网关 · 账本]
    MG[mediagen 生成媒体网关]
    A[access 主体 · 邀请 · 视图]
    J[adjudication 裁定]
    TH[theme 主题配置]
  end
  subgraph 素材
    MD[media 素材库<br/>图片 · 音频 · 绑定 · 画风 · 生成作业]
  end
  R --> C & T & M & L & I & W & AG
  AG --> L
  AU --> W & L & AG
  MD --> W & MG & L
  MG --> L
  M --> W & C & T & L
  CU --> W & C & T & L
  I --> W & C & T & L
  E --> W & C & T
  IM --> W & C & T & L
  J --> W & C
  A --> C
```

新增上下文的具体模型见 `10-backend/20-agents.md`、`21-authoring.md`；主题配置见 `backend/libs/fireside-theme`。`ioc` 只负责装配，不作为业务上下文入图。

上下文之间的所有引用都是带 `NewType` 静态类型的 **id 字符串**（原则 A5）；领域、服务、仓储和 HTTP 边界已贯通对应类型，序列化形状仍为字符串。图中箭头表示"读取对方的应用服务或仓储端口"，不表示 import 对方实体类。

## 2. 标识符

全部 id 为 **带类型前缀的 ULID**（`<prefix>_<26 位 Crockford base32>`），字符串比较即时间序。

| 前缀 | 实体 | 前缀 | 实体 |
|---|---|---|---|
| `wld` | World | `act` | Act |
| `ent` | Entity（含角色） | `brn` | Branch |
| `fct` | Fact | `run` | Run（一次推演运行） |
| `trm` | FactTermination | `cnd` | FactCandidate |
| `chn` | Channel | `cfl` | Conflict |
| `seat` | Seat | `rem` | Reminder |
| `sub` | SubChannel | `ann` | Annotation（作者批注） |
| `evt` | Event | `use` | UsageRecord |
| `exp` | ExportJob | `imp` | ImportJob |
| `prn` | Principal | `inv` | Invite |
| `med` | MediaAsset（素材） | `bnd` | MediaBinding（素材绑定） |
| `sty` | StylePreset（画风） | `gen` | GenerationJob（素材生成作业） |
| `itm` | ImportItem | `tsk` | Task |
| `agp` | AgentProfile | `agt` | AgentTrace |
| `thm` | ThemeTemplate | `aus` | AuthoringSession |
| `aum` | AuthoringMessage | `aup` | AuthoringProposal |
| `wrk` | Work（作品） | `wvr` | WorkVersion（固定版本） |
| `vox` | VoiceProfile（声线） | | |

作品与版本由 export 上下文管理，模型、快照和取用约束见 `30-contracts/05-publications.md`。

## 3. world 上下文

### 3.1 World

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `wld_…` | |
| `name` / `description` | str | |
| `origin` | `{kind: blank \| sample \| imported \| forked, source_ref?: str}` | 来源；`imported` 记录交换文档 id，`forked` 记录上游 world id |
| `license_note` | str? | 导入材料的授权说明（PRD §12.1） |
| `created_at` / `updated_at` | datetime | |

### 3.2 Entity 与 CharacterProfile

图的节点、设定的主语与宾语。角色是一种实体。

| Entity 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `ent_…` | |
| `world_id` | | |
| `kind` | `character \| place \| item \| faction \| concept` | |
| `name` / `aliases[]` | str | 别名用于文本提及检测（§9.2 / §9.5） |
| `summary` | str | 一行简介（席位卡、图节点悬浮） |
| `attributes` | dict | 自由属性，不校验（PRD §7.2"属性键可放养"） |
| `avatar_ref` | `med_…`? | 画像：指向 `media` 上下文的一条素材（`19-media.md`）。单值；由 `PATCH /entities/{id}` 写入；素材被引用时不可清除（`E_MEDIA_IN_USE`）。其他素材（场景图 / 图集 / 环境音）通过 `MediaBinding` 挂到实体上，不加字段 |
| `status` | `active \| archived` | |

| CharacterProfile 字段（`kind = character` 时 1:1） | 说明 |
|---|---|
| `entity_id` | |
| `persona` | 性格、行为倾向（Agent 演法的核心） |
| `voice` | 语言风格 |
| `motivation` | 想要什么 |
| `initial_beliefs[]` | 开局时"以为"的事，**允许为假**（PRD §7.3 错误信念）。它们是信念，不是 fact |
| `play_notes` | 只有驱动席看得见的演法备注 |
| `sheet` | dict? | 角色卡数值（TRPG，供 `adjudication` 读取；编剧模式为空） |

> **秘密不放在档案里。** "周衡是签字人之一"是世界真值，建模为一条 `Fact`，其 `knowledge.known_by = [周衡]`。档案只描述"怎么演"，不描述"什么为真"，以免出现第二个真相来源。

### 3.3 Fact（设定）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `fct_…` | |
| `world_id` | | |
| `layer` | `world \| channel` | **归属层**。决定进不进模组 |
| `channel_id` | `chn_…`? | `layer = channel` 时必填 |
| `born_act_id` | `act_…`? | 出生幕。世界层 fact 若在幕外手写 / 导入则为空。**对 channel 层它决定生效范围；对世界层它只是出处** |
| `statement` | str | 人读的一句话 |
| `structured` | `Triple`? | 结构化三元组（§10），可选但强烈建议；图 / 对照 / 冲突检测的依据 |
| `knowledge` | `{scope: common \| secret, known_by: ent_id[]}` | 谁知道这条设定。`common` = 世界常识，所有角色都知道；`secret` = 只有 `known_by` 中的角色知道（驱动席永远知道） |
| `presentation` | `boxed \| gm_notes` | 模组导出的排版层。缺省由 `knowledge.scope` 推导（common → boxed，secret → gm_notes），驱动席可覆盖 |
| `provenance` | `Provenance` | 出处（见下） |
| `revision_of` | `fct_…`? | 驱动席修订产生的新版本指向旧版本 |
| `tags[]` | str | |
| `created_at` | | |

`Provenance`：

| 字段 | 取值 | 说明 |
|---|---|---|
| `kind` | `import \| handwritten \| driver \| adopted \| picked \| promoted \| revision` | `driver` = 驱动席在幕中确立；`adopted` = 从候选采纳（来源事件作者为席位）；`picked` = 从另一分支 cherry-pick；`promoted` = 从 channel 层上提 |
| `author_role` | `driver \| seat \| system \| importer` | **闸二的输入**（INV-5） |
| `source_event_ids[]` | | 候选的证据事件 |
| `source_fact_id` | | picked / promoted / revision 的来源 |
| `source_candidate_id` | | |
| `import_job_id` | | |

### 3.4 FactTermination（终止记录）

fact 不可变；"不再生效"用独立记录表达（ADR-0001）。

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `trm_…` | |
| `fact_id` | | |
| `act_id` | `act_…`? | 在哪一幕起失效；**为空表示全局失效**（幕外修订 / 撤回） |
| `cause` | `event \| resolution \| revision \| retract` | `event` = 演出导致（守卫被杀）；`resolution` = 冲突裁决选了新值；`revision` = 驱动席改写；`retract` = 驱动席删除 |
| `cause_ref` | id? | 对应 event / conflict / fact id |
| `note` | str? | |

### 3.5 Graph（派生，不存储）

- 节点 = Entity；状态边 = 带 `structured` 的 Fact（生效区间 = 出生幕 → 终止幕，按所查血统计算）；事件边 = 带 `structured` 的 Event（时刻 = 幕）。
- 一致性检查：同一 `(subject, predicate)` 在**单值谓词**上出现两条区间重叠的生效边 → 结构冲突（§9.3，零 LLM）。
- 因果不进图（PRD §7.2）。

## 4. channel 上下文

### 4.1 Channel（用户可见：剧本 / 牌局）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `chn_…` | |
| `world_id` | | |
| `title` | str | |
| `permissions` | `PermissionMatrix` | 模式的全部内容 |
| `status` | `active \| completed \| archived` | |
| `settings` | `ChannelSettings` | 见 §4.7 |
| `created_at` / `updated_at` | | |

### 4.2 PermissionMatrix

| 字段 | 取值 | 编剧预设 | TRPG 预设 |
|---|---|---|---|
| `preset` | `screenwriter \| trpg \| custom` | | |
| `director_channel` | on / off | **on** | **off**（架构层禁 railroad） |
| `narrator` | on / off | on（可关） | **on**（不可关） |
| `adjudication` | on / off | off | **on**（不可关） |
| `ooc_channel` | on / off | off | on |
| `private_channel` | on / off | on | on |
| `direction_kind` | `destination \| obstacle` | destination | obstacle |
| `agent_persona_kind` | `character \| player` | character | player |
| `driver_label` | str（展示用） | "导演" | "GM" |

约束（保存时校验）：`preset = trpg ⇒ director_channel = off ∧ narrator = on ∧ adjudication = on`；`direction_kind = obstacle ⇒ director_channel = off`。`custom` 允许任意组合但仍受上述蕴含约束。

### 4.3 Seat

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `seat_…` | |
| `channel_id` | | |
| `role` | `character \| driver` | 驱动席也是席位（D-019）；每个 channel 恰有一个 `driver` |
| `entity_id` | `ent_…`? | 席位上的角色；`role = driver` 时为空 |
| `occupant` | `AgentOccupant \| HumanOccupant \| Vacant` | 谁在演 |
| `sort_order` | int | 默认发言顺序（`order` 为 SQL 保留字，故用此名） |
| `created_at` | | |

- 判别字段为 `occupant.kind ∈ {agent, human, vacant}`（与交换格式的 `occupant_kind` 一致）。
- `AgentOccupant { kind: agent, persona_kind (继承矩阵), player_persona?: {archetype: fighter \| socializer \| explorer \| breaker \| rules_lawyer, notes} }`
- `HumanOccupant { kind: human, principal_id }`；`Vacant { kind: vacant }`
- **驱动席也是一个 Seat**：`role = driver`、`entity_id = null`，占据者为拥有者（人）或 `AgentOccupant`（自动推进）。它是否显示为席位由前端决定；后端统一建模，使 P3"席位等价"在驱动席上同样成立。

### 4.4 SubChannel

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `sub_…` | |
| `channel_id` / `act_id` | | 挂在哪一幕（幕内开辟、幕结束关闭） |
| `kind` | `private \| director \| adjudication \| ooc` | |
| `member_seat_ids[]` | | `director`：`[驱动席, 目标席位]`；`adjudication`：`[驱动席]`（规则引擎是系统）；`ooc`：全部玩家席位 |
| `status` | `open \| closed` | |
| `opened_by` | `driver \| agent_request` | Agent 只能申请（PRD §6.4） |
| `cue_level` | `none \| observable_cue` | 降级摘要是否附一个受控神态词（PRD 待决 #7，默认 `none`） |
| `place_hint` | str? | 降级摘要的"在哪" |
| `summary_event_id` | `evt_…`? | 关闭时投递到父公屏的降级摘要 |

### 4.5 Event（发生的事）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `evt_…` | |
| `channel_id` | | |
| `sub_channel_id` | `sub_…`? | 空 = 主公屏 |
| `act_id` | | 出生幕 |
| `seq` | int | **幕内全序**：同一幕内主公屏与所有子 channel 共用一个计数器（解决 PRD 待决 #10） |
| `kind` | `narration \| speech \| action \| direction_note \| degraded_summary \| adjudication_process \| adjudication_result \| ooc \| system \| request` | `direction_note` 只在 director 子 channel；`request` = Agent 申请开子 channel（仅驱动席可见） |
| `author` | `{seat_id} \| {role: driver} \| {role: system}` | 闸二读这里。`{role: driver}` 是标签联合：内部解析为本 channel 的驱动席 `seat_id`（D-019），对外序列化保持 `{role: driver}` |
| `content` | `{text, structured?: Triple}` | |
| `audience_seat_ids[]` | | **写入时快照**的受众（INV-1）。主公屏事件 = 本幕在场席位 + 驱动席；子 channel 事件 = 其成员 |
| `run_id` | `run_…`? | 由哪次推演运行产生 |
| `created_at` | | |

### 4.6 降级摘要（DegradedSummary）

关闭 **`private`** 子 channel 时由 `channel` 生成一条 `kind = degraded_summary` 的主公屏事件，受众 = 本幕在场席位 + 驱动席。`director` / `adjudication` / `ooc` 子 channel 关闭时**不投递**摘要：幕前指令与裁定过程不是可观察动作，桌外不在戏内。

**模板**：`〔{成员名，以"与"连接}在{place_hint 或 "一旁"}{action_phrase}〕`

- `action_phrase` 来自**受控词表**（可配置，缺省 8 条）：低声交谈了片刻 / 短暂交谈了几句 / 交换了什么东西 / 起了一阵争执 / 一同离开了片刻 / 默默对视 / 递了张纸条 / 低声笑了几声。
- 选择方式：驱动席关闭时点选；未点选则由便宜模型在**枚举内**分类（受限输出，不产生自由文本）。
- `cue_level = observable_cue` 时追加一个受控神态词（神色紧张 / 面带笑意 / 面色凝重 / 若无其事）。
- **禁止**自由生成任何摘要句（PRD §6.4 ⚠️）。

### 4.7 ChannelSettings

| 字段 | 缺省 | 说明 |
|---|---|---|
| `routing_overrides` | `{}` | purpose → tier 的 channel 级覆盖（分层用模型） |
| `parallel_limit` | 继承 `policy.parallel_limit`（2） | 活动分支上限 |
| `rounds_default` | 2 | 每次运行的缺省轮数 |
| `quote_before_run` | 继承 `policy.quote_before_run`（true） | 开演先报价 |
| `semantic_conflicts` | false | 是否启用语义冲突检测（Q-007） |
| `adjudication` | `{reveal: outcome, rules_engine: generic_d20}` | `reveal ∈ {outcome, numbers}` 决定结果句是否带骰值；`rules_engine` 选择规则引擎（TRPG） |
| `degraded_summary` | `{cue_on_failure: first}` | 分类器失败时神态词取词表首项还是省略 |
| `voice` | `{auto: false}` | 新的旁白、台词与动作落到稿纸后自动配音（`19-media.md §4.9`）|

## 5. timeline 上下文

### 5.1 Timeline（每 channel 一条）

| 字段 | 说明 |
|---|---|
| `channel_id` | |
| `canon_branch_id` | 正传指针 |
| `root_act_id`? | 首个根幕（书房 / 平行线页的默认锚点；尚未开幕时为空）。对第一幕执行 `redraft` 会产生第二个根，因此幕结构严格说是**森林**：`TimelineView.roots[]` 列出全部根；`fork_point` 跨根时返回空，对照报 `E_VALIDATION` |

### 5.2 Act（幕）——只含结构

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `act_…` | |
| `channel_id` | | |
| `parent_act_id` | `act_…`? | 根为空 |
| `depth` | int | 树深度 = 展示用幕号（两条线可各有"第九幕"） |
| `branch_id` | `brn_…` | 草稿所属分支；定稿后仍保留创建时的分支便于展示，**血统以 parent 链为准** |
| `status` | `draft \| committed \| discarded` | |
| `title` / `scene` | str? / `{time?, place?, setting?: int \| ext}` | 场次页头 |
| `committed_at` | | |

> 方向、席位快照、总结、用量属于 **rehearsal 的 `ActRecord`**（以 `act_id` 为键 1:1）。timeline 只管树与指针，保持纯粹。

### 5.3 Branch（平行线）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `brn_…` | |
| `channel_id` | | |
| `name` | str | 用户命名（"隐忍"）；缺省取首幕方向摘要 |
| `tip_act_id` | `act_…`? | 最后一个 committed 幕；新建空 channel 的首条分支 tip 为空 |
| `forked_from_act_id` | `act_…`? | 分岔点（= 创建时的 tip） |
| `draft_act_id` | `act_…`? | 至多一个草稿 |
| `status` | `active \| abandoned` | `abandoned` 仅是用户标记；"番外"= 非正传，是派生状态 |

**线型派生（供平行线页与术语）**：正传（`id = canon_branch_id`）→ 墨线；非正传且 `draft_act_id ≠ null` 或 `status = active` → 平行线（靛线，"推进中"）；非正传且 `status = abandoned` → 番外 / 弃稿（虚线）。并行上限只计 `status = active` 的分支（含正传）。

## 6. rehearsal 上下文

### 6.1 ActRecord（幕的内容，1:1 Act）

| 字段 | 说明 |
|---|---|
| `act_id` | |
| `direction` | `Direction` |
| `present_seat_ids[]` | 本幕在场席位（受众计算、事前提醒、降级摘要都读它） |
| `kind` | `rehearsal \| tidy`。`tidy` = 为 cherry-pick 自动开的"整理草稿"（D-014）：无方向、无运行、无事件，定稿不要求总结 |
| `plan` | `ActPlan`（最近一次运行的计划） |
| `summary` | `Summary`? |
| `usage` | `Usage`（本幕所有 run 合计） |
| `is_key_act` | bool | 命门标记（用户或 DirectionAssistant 标出；决定模型分层与朱印）。**定稿后仍可切换**——它是展示与路由元数据，是 ActRecord 上唯一定稿后可变的字段 |

### 6.2 Direction（方向）

| 字段 | 说明 |
|---|---|
| `text` | |
| `granularity` | `intent \| scene`（简单方向 / 具体场景） |
| `kind` | 由矩阵推导：`destination \| obstacle`，只读 |
| `placeholders[]` | `{function: str, target?: ent_id}`，如"必须有人背叛张三" |
| `axis` | `information \| agency \| life \| outcome \| cost \| none`?（分歧轴，命门幕选填） |
| `looks_like_dialogue` | bool（引导提示的依据，纯规则：引号 + 说/道） |

### 6.3 ActPlan 与 Run

`ActPlan { phases: Phase[], turn_policy: round_robin \| director_picks, pause_each_round: bool, rounds_default: int, options: PlanOptions }`
`PlanOptions { director_every_round: bool = false, direct_human_seats: bool = false, open_with_narration: bool = true, resolve_after_check: bool = true }`——分别控制：每轮都重发幕前指令 / 人类席位也收幕前指令 / 开跑时先出旁白 / 裁定结果立刻插入回合。
`Phase { scope: main \| sub_channel_id, rounds: int, seat_order: seat_id[] }`——子 channel 幕内**串行**（PRD §6.4）。

| Run 字段 | 说明 |
|---|---|
| `id` / `act_id` / `channel_id` | |
| `branch_id` | 所属分支（"每分支一个活动 run"的锁键，D-009） |
| `status` | `queued \| running \| awaiting_human \| succeeded \| failed \| cancelled` |
| `plan` | 本次运行的 `ActPlan` |
| `cursor` | `{phase_index, round, seat_id}` |
| `awaiting` | `{seat_id, since, options: [skip, let_agent]}`? |
| `first_seq` / `last_seq` | 本 run 产生的事件 seq 区间（回滚依据） |
| `usage` | |
| `error` | `{code, message, stage: perform \| summary}`?。`perform` 阶段失败回滚本 run 事件；`summary` 阶段失败**保留事件**，可用 `POST /acts/{id}/summary` 单独重生成（Q-015） |
| `started_at` / `ended_at` | |

### 6.4 TurnOutput（Agent 一回合的结构化输出）

`{ speech?: str, action?: str, structured?: Triple, request_sub_channel?: {kind, with_seat_ids[]}, check_request?: CheckRequest }`——`check_request` 仅 TRPG（走裁定）。

### 6.5 Summary（总结三项）

| 字段 | 说明 |
|---|---|
| `achievement[]` | `{goal, status: achieved \| partial \| missed, evidence_event_ids[]}` |
| `deviations[]` | `{kind: within_direction \| outside_direction, text, evidence_event_ids[], disposition?: keep_as_thread \| redo}` |
| `candidates[]` | `FactCandidate`（见 6.6） |
| `facts_invoked[]` | 本幕用到的既有 fact id（死设定检测的正样本来源） |
| `model` / `usage` | |

### 6.6 FactCandidate（设定候选）

| 字段 | 说明 |
|---|---|
| `id` / `act_id` | |
| `statement` / `structured?` | |
| `gate1_reason` | 为什么它约束未来（闸一，模型给出，供人核） |
| `source_event_ids[]` | 证据 |
| `author_role` | 从证据事件作者推导：`driver \| seat \| importer`（**闸二输入**；`importer` 供导入流水线复用同一判定函数）。证据作者混合时取保守值 `seat` |
| `default_layer` | `world \| channel`（纯函数：driver → world，seat → channel） |
| `default_known_by[]` | 证据事件受众对应的角色（角色层候选缺省只被在场者知道） |
| `status` | `pending \| adopted \| discarded \| conflicted` |
| `conflict_ids[]` | |
| `duplicate_of_fact_id` | `fct_…`?：与既有生效 fact 三元组完全相同 ⇒ 重复而非冲突，采纳时跳过 |

### 6.7 Annotation（作者批注，元数据，非资产）

`{ id, channel_id, act_id, kind: thread \| note, text, refs: {event_ids[], fact_ids[]}, status: open \| resolved, resolved_act_id? }`——"留着，记成线头"落在这里。它不进 hydration、不进世界真值；剧本导出时只能进"作者备注"层（INV-4）。

### 6.8 AdvanceTask（自动推进任务）

`{ id, branch_id, status: queued \| running \| succeeded \| failed \| cancelled, acts_requested, acts_done, auto_commit, budget_usd_micros?, spent_usd_micros, current_act_id?, error? }`——`POST /branches/{id}/advance` 返回的任务资源，通过 `GET /tasks/{id}` 查询。

## 7. curation 上下文

### 7.1 Conflict

| 字段 | 说明 |
|---|---|
| `id` / `channel_id` / `act_id` | 发现于哪一幕 |
| `candidate_id` | 新说法 |
| `existing_fact_id` | 既有设定 |
| `kind` | `structural`（单值谓词区间重叠，零 LLM）\| `semantic`（模型判定，附引用） |
| `status` | `open \| resolved` |
| `resolution` | `{choice: keep_existing \| take_new \| both_as_claim \| both_hold, resolved_at}`? |
| `note` | str?（语义冲突的模型说明，供人核） |

`both_as_claim`：既有设定保留，候选不成为 fact——它已经作为 event 存在（"周衡所言，也可能是他在撒谎"），无需第三类资产。
`both_hold`：语义冲突误报——既有设定保留，候选照常采纳为 fact（仅 `kind = semantic` 允许；结构冲突不可能两者都成立）。

### 7.2 决策操作（应用服务，无独立实体）

`adopt(candidate, layer, knowledge?)`、`discard(candidate)`、`resolve(conflict, choice)`、`pick(fact, target_branch)`、`promote(fact)`、`revise(fact, new_statement)`、`retract(fact)`。语义见 §11。

## 8. insight 上下文

### 8.1 Reminder（提醒）

| 字段 | 说明 |
|---|---|
| `id` / `channel_id` / `act_id` | |
| `timing` | `pre \| post` |
| `kind` | `co_presence_relation`（同场宿敌）\| `suspended_item`（悬置的钥匙）\| `open_thread`（未收线头）\| `related_history`（事后关联）|
| `text` | 模板化事实句（"周衡与李四有旧怨——宿敌，第七幕定"） |
| `fact_ids[]` / `entity_ids[]` / `annotation_id?` | |
| `status` | `shown \| dismissed \| used` |

### 8.2 观测结果（只读值对象，不持久化）

- `Comparison { fork_act_id, a: BranchHead, b: BranchHead, per_depth_diff: [{depth, count}], terminal_diffs: [{entity_id, a_facts[], b_facts[]}], exclusive_events: [{branch, act_depth, event_id, fact_ids[]}], fates: [{entity_id, a_status, b_status}] }`——`fact_ids` 是该事件出生的 channel 层 fact，供"捡回正传"直接调用 `pick`
- `Diagnostics { decay: [DecayEntry{fork_act_id, branch_id, other_branch_id, series: [{depth, count}]}], suspensions: Suspension[], dead_facts: Suspension[], open_conflicts: {count, conflict_ids[]}, ooc_signals: OocSignal[], ooc_unclassified: int, thresholds: {suspension_acts} }`
- `DecaySeries = per_depth_diff`（§9.1）
- `Suspension { subject_kind: entity \| fact, subject_id, label, introduced_act_id, introduced_depth, last_referenced_act_id?, last_referenced_depth, suspended_for }`（§9.2 / §9.5）
- `OocSignal { event_id, tag: stuck \| bored \| confused \| meta, quote }`（§9.4）
- 全部字段是计数、幕号、引用与引文；**没有任何评分字段**（INV-8）。

## 9. 其余上下文的实体（详见各模块文档）

| 上下文 | 实体 | 要点 |
|---|---|---|
| `llm` | `ModelSpec { id, provider, tier: strong \| standard \| cheap \| local, context_window, price_in/out, capabilities }`、`UsageRecord { id, ts, purpose, provider, model, tokens_in, tokens_out, cost_usd_micros, latency_ms, outcome: ok \| error \| cancelled, channel_id?, branch_id?, act_id?, run_id?, seat_id?, job_id? }`（`job_id` 归因导入 / 导出 / 自动推进任务）、`Quote { calls: [{purpose, model, est_tokens_in, est_tokens_out, est_usd_micros}], total_usd_micros, basis: history \| default, parallel_factor }` | 账本是 INV-9 的载体 |
| `adjudication` | `CheckRequest { actor_seat_id, intent, skill, difficulty?, modifiers[], target_entity_id? }`（`intent` 是结果句的素材："说服守卫"）、`CheckResult { roll, total, success, margin, breakdown }` | 过程进裁定子 channel，结果进主公屏 |
| `access` | `Principal { id, kind: owner \| guest, display_name, avatar_ref: med_…? }`（头像是 `world_id = null` 的全局素材）、`Invite { id, channel_id, seat_id, token_hash, expires_at, claimed_by? }`、`Session { token_hash, principal_id, bound_seat_id?, expires_at }` | 客人只能以其席位为 `as_seat` 读 |
| `export` | `ExportJob { id, kind: module \| script, target: {world_id} \| {branch_id}, format, options, status, artifact_ref }` | 交换文档结构见 `30-contracts/03` |
| `import` | `ImportJob { id, kind: module \| rulebook \| script, source, status, world_id?, stats }`、`ImportItem { id, job_id, payload: Entity \| Fact, status: proposed \| accepted \| rejected \| conflicted }` | 规则书导入走批量审阅 |
| `media` | `MediaAsset { id, world_id?, kind: image \| audio, role: portrait \| scene \| cover \| bgm \| ambience \| sfx \| voice \| reference \| other, blob_ref(sha256), mime, size_bytes, width?, height?, duration_ms?, title, caption?, tags[], provenance: {kind: uploaded \| generated \| imported \| sample, generation_id?, model?, prompt_snapshot?, import_job_id?, origin?, license_note?}, status }`、`MediaBinding { id, asset_id, target: {kind: world \| entity \| channel \| act \| fact, id}, slot: cover \| scene \| bgm \| ambience \| gallery \| illustration, knowledge?: {scope, known_by}（语义 = Fact.knowledge；fact 目标继承），sort_order }`、`StylePreset { id, world_id, name, prompt_prefix, prompt_suffix, negative?, model?, options, reference_asset_ids[], is_default }`、`GenerationJob { id, world_id, purpose, prompt, draft?, style_preset_id?, model?, options, count, bind_to?, status: queued \| running \| succeeded \| failed \| cancelled, progress, output_asset_ids[], usage?, quote, error? }` | 素材是**附件**不是资产（INV-4）；出处不可变；可见性按绑定的 `knowledge` 裁决，与 fact 同一谓词（`19-media.md §4.6`）。另有 `VoiceProfile { id: vox_, world_id, entity_id?（空=旁白）, model?, options, sample_text, sample_asset_id? }` 与 `VoiceLine { event_id, speaker_entity_id?, status, asset_id?, signature? }`：配音的可见性跟那条记录的受众快照走（§4.9）|
| `mediagen` | `MediaModelSpec { id, provider, modality: image \| audio, capabilities, options, price: {unit: image \| second \| character \| request, usd_micros_per_unit?, by_option}, local, max_count }`、`MediaQuote { lines: [{purpose, model, count, unit, units, est_usd_micros, cost_unknown}], total_usd_micros, cost_unknown }` | 账本记录复用 `llm.UsageRecord`（`modality` / `units` / `job_id` / `world_id` 字段）|

## 10. 结构化三元组与受控词表

`Triple { subject: ent_id, predicate: Predicate, object: ent_id \| {literal: str}, qualifier?: str }`

| 谓词 | 含义 | 单值？ | 例 |
|---|---|---|---|
| `located_in` | 位于 | **是** | 守卫 located_in 门口 |
| `status_is` | 状态是 | **是** | 李四 status_is "已死" |
| `owns` | 拥有 | 否 | 张三 owns 黄铜钥匙 |
| `related_to` | 亲缘 / 关系是（qualifier 写关系名） | 否 | 李四 related_to 张三 (兄长) |
| `knows` | 知道（某人 / 某事） | 否 | |
| `believes` | 以为（可为假） | 否 | 张三 believes "兄长死于矿难" |
| `wants` | 想要 | 否 | |
| `hostile_to` | 敌对于 | 否 | 周衡 hostile_to 李四 |
| `allied_with` | 结盟 / 勾连 | 否 | |
| `member_of` | 属于（组织） | 否 | |
| `has_trait` | 特质（过敏、恐高） | 否 | 李四 has_trait "酒精过敏" |
| `owes` | 欠（人情 / 债） | 否 | 王五 owes 张远 (人情) |
| `holds` | 持有信息 / 物证 | 否 | 周衡 holds "名单" |

- 单值谓词是**结构冲突检测**的对象：同一 `(subject, predicate)` 两条生效区间重叠且 object 不同 ⇒ 冲突。
- 词表可配置扩展，但每次扩展需登记到 `06-glossary.md`；**不含 `caused`**（因果不进图）。
- **谓词注册表（`PredicateRegistry`）属于 `world`**。`channel` 不依赖 `world`，因此事件写入点只校验三元组的**形状**；谓词是否在词表由 `rehearsal` / `curation` 在调用 `AppendEvent` / 采纳前用注册表校验。
- 文本提及检测（悬置 / 死设定）用 `Entity.name + aliases` 精确匹配，零 LLM。

## 11. 关键算法（规范性定义）

以下伪码是各模块实现必须满足的规范，测试直接对照它们写。

### 11.1 血统与分岔点

```
lineage(act_id):        沿 parent_act_id 回溯到根，返回 [root … act]（含自身）
fork_point(a, b):       lineage(a) 与 lineage(b) 的最后一个公共幕（LCA）
depth(act) = len(lineage(act)) - 1 + 1  →  第一幕 depth = 1
```

### 11.2 生效设定（effective facts）

```
effective_facts(world W, channel C, act X):
  L = set(lineage(X)) ∪ {X 若为草稿}
  F = { f ∈ facts(W) :
          f.layer = world
        ∨ (f.layer = channel ∧ f.channel_id = C ∧ f.born_act_id ∈ L) }
  T = { t ∈ terminations : t.fact_id ∈ F ∧ (t.act_id = null ∨ t.act_id ∈ L) }
  return F \ { t.fact_id : t ∈ T }
```

要点：**世界层 fact 对本世界所有 channel、所有分支立即生效**（"收进世界后所有平行线生效"，PRD §10）；channel 层 fact 只在包含其出生幕的血统上生效；终止只在包含终止幕的血统上生效，`act_id = null` 的终止全局生效。

### 11.3 模组的出生值（birth values）

```
module_facts(W):
  F = { f : f.layer = world }
  T = { t : t.fact_id ∈ F ∧ t.cause ∈ {revision, retract} }     ← 忽略 cause ∈ {event, resolution}
  return F \ { t.fact_id : t ∈ T }
```

"守卫被杀"是 `cause = event` 的终止，模组里守卫回到门口（PRD §7.4.2）；驱动席后期修订取最新版（PRD 待决 #12）。`cause = resolution` 的终止属于某条演出中的裁决，同样不影响模组。

### 11.4 受众快照与可见事件

```
audience(new_event):
  若 sub_channel_id = null:  present_seat_ids(act) ∪ {driver_seat}
  否则:                       sub_channel.member_seat_ids（含驱动席当且仅当它是成员）
  特例 kind = request:        {driver_seat}                              ← Agent 的开辟申请只有驱动席看得见
  → 写入 event.audience_seat_ids（不可变）

visible_events(seat S, acts A[], upto_seq?):
  { e : e.act_id ∈ A ∧ S ∈ e.audience_seat_ids ∧ (e.act_id ≠ 当前幕 ∨ e.seq ≤ upto_seq) }
  按 (lineage 位置, seq) 排序
author_view_events(acts A[]) = { e : e.act_id ∈ A }        ← UI 层 join，不是任何 Agent 的输入
```

### 11.5 幕内序号

`seq` 由 `channel.append_event()` 在事务内分配：`seq = max(seq where act_id = X) + 1`。子 channel 幕内串行，因此无并发竞争；但实现仍必须在事务内分配以保证幂等。

### 11.6 定稿（commit）

```
commit(act X):
  前置: X.status = draft
        branch(X).tip_act_id = X.parent_act_id        否则 E_TIP_MOVED
        无 status ∈ {running, awaiting_human} 的 run   否则 E_RUN_ACTIVE
        ActRecord(X).kind = rehearsal ⇒ summary ≠ null 否则 E_SUMMARY_REQUIRED（tidy 草稿免此项）
  事务:
    关闭所有 open 子 channel（仅 private 投递降级摘要；director / adjudication / ooc 静默关闭）
    对每个 status = adopted 的候选: 创建 Fact(born_act_id = X, layer = 决策层, provenance = adopted|driver)
    对每个 resolution = take_new 的冲突: 创建 FactTermination(existing, act_id = X, cause = resolution)
    X.status = committed; X.committed_at = now
    branch.tip_act_id = X; branch.draft_act_id = null
    发布 ActCommitted(X)
```

### 11.7 开平行线与"回到这里换一条路"

```
branch_from(act F, name):            Branch(tip = F, forked_from = F)
redraft(act X, name):                B = branch_from(X.parent); draft = open_draft(B, direction 预填 X 的方向)
                                     X 为首幕（parent = null）时 B.tip = null，新草稿成为第二个根（§5.1 roots[]）
前置：X.status = committed，否则 E_ACT_NOT_COMMITTED
open_draft(branch B):                前置 B.draft_act_id = null；Act(parent = B.tip, depth = depth(tip)+1, status = draft)
```

任何操作都不删除已定稿内容（P5）。

### 11.8 cherry-pick 与上提

```
pick(fact f, branch B):        Fact(layer = channel, channel_id = B.channel, born_act_id = B.draft ?? open_tidy_draft(B),
                                    statement/structured/knowledge 复制, provenance = {picked, source_fact_id = f})
promote(fact f):               前置 f.layer = channel
                               Fact(layer = world, born_act_id = f.born_act_id (仅出处), provenance = {promoted, source_fact_id = f})
                               FactTermination(f, act_id = null, cause = retract, note = "promoted")   ← 避免同一设定双份生效
revise(fact f, new):           Fact(revision_of = f, provenance = {revision}); FactTermination(f, act_id = A, cause = revision)
                               A 按层决定：f.layer = world ⇒ null（全局；否则其他血统上新旧并存自相矛盾）；f.layer = channel ⇒ 当前草稿幕（无草稿则 null）
retract(fact f):               FactTermination(f, act_id = null, cause = retract)
```

`pick` 在目标分支有草稿时出生于草稿幕（定稿时随之固化），否则出生于 tip——但 tip 已不可变，因此实现为：**没有草稿时自动开一个"整理草稿"**并提示用户定稿，或者禁止在无草稿时 pick（决策 D-014 取前者）。

### 11.9 归属层与知晓者（闸二，零 LLM）

```
default_layer(candidate):     author_role = driver | importer → world ; seat → channel
default_known_by(candidate):  ∪ 证据事件 audience 对应的 entity_id（驱动席除外）
default_scope:                layer = world 且由驱动席写 → 驱动席在采纳时选 common | secret（缺省 common）
                              layer = channel → secret, known_by = default_known_by
```

### 11.10 hydration 输入集合

```
hydrate(seat S, act X, upto_seq):
  L = lineage(X)
  profile = CharacterProfile(S.entity)
  facts_known = { f ∈ effective_facts(W, C, X) : f.knowledge.scope = common ∨ S.entity ∈ f.knowledge.known_by }
  events = visible_events(S, L, upto_seq)
  → 交给 memory 做分段蒸馏 / 独白 / 预算装填（`10-backend/06-memory.md`）
```

### 11.11 对照与衰减（结构集合差）

```
state(branch, depth d) = { triple(f) : f ∈ effective_facts(…, act_at_depth(branch, d)) ∧ f.structured ≠ null }
                        ∪ { (e, status_is, literal) 由事件边推导的实体状态 }
diff_count(d) = | state(A, d) Δ state(B, d) |
decay_series = [ (d, diff_count(d)) for d in fork_depth+1 … min(depth(A.tip), depth(B.tip)) ]
```

无 `structured` 的 fact 用 `normalize(statement)` 的哈希参与集合差；可选地用嵌入相似度 ≥ 阈值合并等价项（不调用生成模型）。

### 11.12 悬置与死设定

```
references(entity E, act X) = ∃ event/fact born at X 提及 E（structured 含 E 或 text 匹配 name/alias）
last_ref_depth(E, lineage)   = max depth(X) s.t. references(E, X)
suspension(E)                = depth(tip) - last_ref_depth(E)

referenced(fact f, act X)    = f ∈ Summary(X).facts_invoked ∨ (structured 主宾同时被 X 的某事件提及)
dead(f)                      = ∀ X ∈ lineage 且 depth(X) > depth(born(f)) : ¬referenced(f, X)
```

### 11.13 弃稿与重推的清理语义

```
discard(draft X):   删除 X 的全部事件、子 channel、候选、冲突、提醒、批注；
                    删除 born_act_id = X 的 fact（picked / adopted 物化前不存在，picked 已存在）与 act_id = X 的终止记录；
                    X.status = discarded；账本记录保留（钱已经花了）
redo(draft X):      删除本幕全部事件、子 channel、总结、候选、冲突、事后提醒；
                    保留方向、在场席位、事前提醒的处置、以及 **picked fact**（它们不是演出产物）
run 失败/取消:      仅删除 [first_seq, last_seq] 内本 run 的事件与本 run 开的子 channel；总结阶段失败不删事件（§6.3）
```

## 12. 状态机

```mermaid
stateDiagram-v2
  direction LR
  state Act {
    [*] --> draft: open_draft / redraft
    draft --> committed: commit
    draft --> discarded: discard
    committed --> [*]
  }
```

```mermaid
stateDiagram-v2
  direction LR
  state Run {
    [*] --> queued
    queued --> running
    running --> awaiting_human: 轮到人类席位
    awaiting_human --> running: human_turn / skip / let_agent
    running --> succeeded: 计划完成 + 总结就绪
    running --> failed: 演出阶段失败 → 回滚本 run 事件
    running --> failed: 总结阶段失败 → 保留事件，可重生成总结
    running --> cancelled: cancel → 回滚本 run 事件
    awaiting_human --> cancelled
  }
```

```mermaid
stateDiagram-v2
  direction LR
  state FactCandidate {
    [*] --> pending
    pending --> conflicted: 检出冲突
    pending --> adopted: adopt
    pending --> discarded: discard
    conflicted --> adopted: resolve(take_new)
    conflicted --> discarded: resolve(keep_existing | both_as_claim)
  }
```

`SubChannel`：`open → closed`（关闭时投递降级摘要；幕定稿时强制关闭）。`Branch` 无状态机，只有 `tip` 指针前移与 `abandoned` 标记。`ImportJob`：`uploaded → parsing → proposed → (accepting) → done | failed`。`ExportJob`：`queued → rendering → ready | failed`。

## 13. 与 PRD 待决问题的对应

| PRD 待决 | 本模型的处理 |
|---|---|
| #3 每幕开始角色知道什么 | §11.10：由 lineage × 受众快照 × knowledge 推导 |
| #7 降级摘要粒度 | §4.6：缺省最小模板，`cue_level` 可选一个受控神态词 |
| #10 幕内回写时序 | §4.5 / §11.5：幕内单一 `seq` 计数器 + 子 channel 串行 |
| #11 归属层准确率 | §11.9：纯函数，零 LLM |
| #12 模组取哪个切片 | §11.3：出生值，忽略 event / resolution 终止，尊重 revision |
| #5 知晓集合 | §3.3 `knowledge`：不做独立"知晓集合"实体，作为 fact 的属性并由受众推导缺省值 |
