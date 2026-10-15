# 07 · rehearsal —— 方向、推演运行、总结与定稿编排

| | |
|---|---|
| **包名** | `fireside-rehearsal` / `fireside_rehearsal` |
| **一句话** | 实现 PRD §8.1 的推演循环：驱动席给方向 → 角色实例演出 → 总结三项 → 定稿；以及它的可取消、可回滚、可报价的后台运行 |
| **允许依赖** | `kernel`、`memory`、`curation`、`insight`、`adjudication`、`llm`，以及更低层的 `world` `channel` `timeline`（见 `10-backend/00-monorepo.md §2` 层合同） |
| **守护的不变式** | INV-1（方向不进角色上下文，D-010）、INV-2（每回合重新 hydrate）、INV-3（只读矩阵字段，不读模式枚举）、INV-5（候选归属由 curation 纯函数算）、INV-6（定稿编排的前置条件）、INV-9（一切模型调用带 `run_id` 归账） |
| **验收** | AC-REH-01 ～ AC-REH-14 |

## 1. 职责与边界

**做什么**

- 幕的内容记录 `ActRecord`（方向、在场、计划、总结、用量、命门标记）——`timeline.Act` 只存树结构（D-003）。
- `Run` 状态机与 `RunExecutor`：后台执行一次推演（阶段 → 轮 → 席位），每回合 `hydrate → take_turn → append_event`，一回合一事务，进度事件，失败 / 取消回滚（原则 A12）。
- 三职能的执行：导演（`DirectorAgent` → 幕前指令子 channel）、旁白（`NarratorAgent` → 主公屏）、裁定（转交 `adjudication`）。哪些职能开着**只读 `PermissionMatrix` 字段**（INV-3）。
- 总结：`SummaryAgent` 产出三项 + `facts_invoked`（D-025）；候选的出处 / 归属 / 知晓者由 `curation` 的纯函数补全（INV-5）；冲突检测委托 `curation`。
- 定稿编排 `CommitAct`：前置校验 → 关子 channel → 物化候选 → `timeline.commit` → 发布事件，一个写事务（组合层的 `@transaction` / `transaction_scope()`，D-056）。
- 报价 `Quote`、方向建议 `DirectionAssistant`（沿轴取值，D-026）、Agent 驱动席自动推进 `AdvanceBranch`。
- 实现 `channel` 的 `ActCastProvider` 端口（本幕在场席位来自 `ActRecord.present_seat_ids`），供受众快照计算。

`present_seat_ids`是作者配置的本幕参与名单，用于计划和受众规则，不会随自然语言中的离场动作自动更新。演员、导演摘要、内心独白和`look_around`将其称为“本幕参与角色（登记席位）”，不据此断言人物此刻同处一地或全都能听到当前子场发言。人物位置、离场和道具状态仍须承接可见的已发生事件；此区分不改变名单、行动顺序或受众权限。

**不做什么**

- 不算可见性、不写受众、不分配 `seq`（`channel`）；不动树与指针（`timeline`）；不创建 fact / 终止记录（`curation`）；不做提醒与诊断（`insight`）；不摸提供方 SDK（`llm`）；不持久化（`store` 实现本包声明的仓储端口）。
- 不持有 Agent 实例对象：`ActorAgent` 是无状态服务，输入全部来自本回合的 `HydratedContext`（INV-2）。

## 2. 领域模型（本模块特有部分）

实体字段以 `03-domain-model.md §6` 为准，以下是补充定义。

### 2.1 Direction 的派生字段

- `kind` 只读派生：`matrix.direction_kind`（`destination | obstacle`），保存时写入以便导出 / 展示。
- `looks_like_dialogue` 纯规则，不调模型：**文本中存在成对引号**（`「」` `“”` `""` `『』`）**且**引号外 12 字内出现 `说 | 道 | 问 | 答 | 喊 | 低声` 之一，或文本以 `A：…` / `A:…`（人名 + 冒号）行开头 ≥ 2 行。只提示不拦截（AC-REH-09）。
- `axis ∈ {information, agency, life, outcome, cost, none}`；轴的取值表（D-026）：

| 轴 | 允许取值 |
|---|---|
| `information` | 说了 / 没说 / 说了一半 / 说了假的 |
| `agency` | 甲主导 / 乙主导 / 第三方插入 |
| `life` | 杀 / 不杀 |
| `outcome` | 达成 / 失败 / 惨胜 |
| `cost` | 由谁付账（取值为在场实体，须 ≥ 2 个不同实体） |

### 2.2 ActPlan 的缺省与选项

```
ActPlan {
  phases: [Phase]                 # 缺省 [ Phase(scope='main', rounds=rounds_default, seat_order=在场席位按 Seat.sort_order) ]
  turn_policy: 'round_robin' | 'director_picks'      # 缺省 round_robin
  pause_each_round: bool = False
  rounds_default: int = 2
  options: PlanOptions {
    director_every_round: bool = False       # IBSEN 风格逐轮下指令；缺省仅幕前一次（成本）
    direct_human_seats:   bool = False       # 是否也给人类席位开幕前指令
    open_with_narration:  bool | None = None # None ⇒ 推导：matrix.narrator=on ∧ (direction.kind='obstacle' ∨ granularity='scene')
    resolve_after_check:  bool = True        # 裁定结果后同一席位补一个"承接"回合
  }
}
```

子 channel 内推演（`POST /sub-channels/{id}/run {rounds}`）= `ActPlan(phases=[Phase(scope=sub_id, rounds, seat_order=成员中的非驱动席)])`。
只做总结（`POST /acts/{id}/summary`）= `ActPlan(phases=[])`（"summary-only run"，见 §4.6）。

### 2.3 Run 状态机（全部转移）

| 从 | 事件 | 到 | 副作用 |
|---|---|---|---|
| — | `StartRun` | `queued` | 校验（§4.2）；持久化；返回 202 |
| `queued` | 执行器领取 | `running` | `RunStarted`；`first_seq = 当前幕 max(seq)+1` |
| `running` | 轮到人类席位 | `awaiting_human` | `RunAwaitingHuman(seat)`（只推该席位与作者） |
| `awaiting_human` | `HumanTurn` / `SkipTurn(skip)` / `SkipTurn(let_agent)` | `running` | 写事件 / 无 / Agent 代演一回合 |
| `running` | 所有阶段完成且总结就绪 | `succeeded` | `RunSucceeded`、`SummaryReady`、事后提醒 |
| `running` | 演出阶段错误（重试后） | `failed` | 回滚本 run 事件与子 channel；`error.stage='perform'` |
| `running` | 总结阶段错误（重试后） | `failed` | **不回滚**演出事件；`error.stage='summary'`；可用 summary-only run 重生成（Q-015 缺省的细化，见 §6） |
| `running` / `awaiting_human` | `Cancel` | `cancelled` | 回滚本 run 事件与子 channel；`error.code='E_CANCELLED'` |
| `running` / `awaiting_human` | 进程重启 | `failed` | 由 `store` 恢复：回滚 + `E_INTERRUPTED`（AC-STO-06） |
| 终态 | 任何 | 终态 | 幂等：重复 `Cancel` 返回当前状态 |

`Run.error = { code, message, stage: 'perform' | 'summary' }`（见 `03-domain-model.md §6.3`）。

### 2.3b ActRecord.kind 与整理草稿（D-014）

`ActRecord.kind ∈ {rehearsal, tidy}`。`tidy` 草稿由 `curation` 的 Pick / 迟采纳在目标分支无草稿时通过 `timeline.OpenDraft(branch, reason="tidy")` 自动开出；`timeline` 发布 `ActOpened(reason="tidy")`，本包订阅并创建 `ActRecord(kind=tidy, direction=None, present_seat_ids=父幕在场, summary=Summary(空三项), plan=None)`。tidy 草稿不能开 run（`E_VALIDATION`，blocker `tidy_draft`），`CommitAct` 对它免 `E_SUMMARY_REQUIRED`；用户可把它 `PATCH` 成普通草稿（填入方向后 `kind` 变为 `rehearsal`）。若读取时 `ActRecord` 尚未创建（订阅与请求竞争），`GetActDetail` 容忍缺失并即时创建。

### 2.4 TurnOutput（受限输出 schema，D-029）

```json
{ "type": "object", "additionalProperties": false,
  "properties": {
    "speech":  { "type": ["string","null"], "maxLength": 1200 },
    "action":  { "type": ["string","null"], "maxLength": 600 },
    "structured": { "$ref": "#/$defs/Triple" },
    "request_sub_channel": { "type": ["object","null"],
        "properties": { "kind": { "enum": ["private","ooc"] }, "with_seat_ids": { "type": "array", "items": {"type":"string"} } } },
    "check_request": { "type": ["object","null"],
        "properties": { "skill": {"type":"string"}, "difficulty": {"type":["integer","null"]}, "modifiers": {"type":"array"} } }
  },
  "anyOf": [ {"required":["speech"]}, {"required":["action"]} ] }
```

`speech` / `action` 至少一项非空；`with_seat_ids` 只能是在场席位；`kind` 不含 `director` / `adjudication`（Agent 不能申请这两类）。校验失败由 `llm` 网关做一次修复重试，仍失败抛 `E_MODEL_OUTPUT_INVALID`。

### 2.5 Summary 的产出约束

- 三项结构见 `03-domain-model.md §6.5`；每个 `candidate.source_event_ids` 与 `achievement.evidence_event_ids` **必须**是本幕作者视图事件 id 的子集，`facts_invoked ⊆` 传入的生效设定 id；越界 id 直接丢弃，候选若因此无证据则整条丢弃。
- 导演指令（`direction_note`）与内心独白（`inner_monologue`）不是世界里发生的事：候选的证据 id 只要含任一此类事件，整条候选在校验时被确定性拒收（记日志，不算模型重试）；`achievement` / `deviations` 的证据不受此限。
- 候选自己的陈述承认事项未决（含"未认/未否/未确认/未答/未定/未决/待对/待落/待定/尚未/悬而未决"）而三元组用 `status_is` / `holds` 给出无未决标记的肯定宾语时，三元组被剥离（降级为纯文字候选，保留陈述），避免未决身份被登记为既成状态。更一般的"说法 vs 事实"判断仍靠提示词，不能全靠规则。
- 提示词必须写入：闸一（"它约不约束未来？"，PRD §7.1，附正反例）、"报告偏离，不复述剧情"（PRD §8.4）、偏离两类的定义、`facts_invoked` 的含义（"本幕哪些既有设定实际起了作用"）。
- 模型**不输出**归属层与知晓者；它们由 `curation.default_layer / default_known_by` 从证据事件的 `author` 与 `audience_seat_ids` 算出（INV-5）。
- 每条输入保留事件ID、序号、种类、作者种类/席位/可解析实体与姓名、子场合及实际受众快照，原文单列，不改写或重排。姓名从本通道全部席位解析，不能只依赖当前在场名单；未知身份保留ID、不猜名字。无子场合不等于全员可见（如仅给驱动席的请求），知晓范围仍以受众快照为准。
- 候选可以来自主场或私下证据；总结仍排除全部 `inner_monologue`。提示明确区分直接自述与转述/引文、人物说法与已证实事实、承诺/意图与已完成动作；导演指令也不等于已执行、不能作为候选证据 id。条件句、意愿与未决事项必须保留原状态，`status_is`/`holds` 只用于当场已发生或本人已确认的状态。不得引用无关公开事件扩大受众，不能把既有秘密补写进证据不支持的候选。上述输入与提示规则不构成语义准确率的保证。

### 2.6 StateDigest（驱动席侧的全知摘要）

供 `DirectorAgent` / `NarratorAgent` / `DriverAgent` / `DirectionAssistant` 使用。基础摘要是作者视图；生成角色指令前按收令者知晓范围重建，旁白则使用公屏投影，防止模型输出把作者信息传入角色视角：

```
StateDigest {
  effective_facts: [statement…]            # EffectiveFactsQuery(world, channel, lineage)，按 born_depth 降序取前 N（TokenCounter 限长）
  recent_summaries: [ {depth, achievement, deviations} ]   # 血统上最近 3 个 ActRecord.summary
  current_act_events: [EventView…]          # 本幕作者视图全部事件（含子 channel）
  cast: [ {seat_id, entity name, persona} ]
  director_execution_context: string = "" # 仅导演 instruct 渲染，普通 as_text 不包含
}
```

零模型调用，由 `DigestService` 拼装。角色指令的摘要只含收令者已知设定、本幕可见事件和有界前幕可见原文，不带作者总结或其他人的内心独白；历史根据导演实际模型的窗口、输出预留及固定提示剩余预算裁剪。

执行器另外向导演提供实际主场计划的行动席位及当前阶段：幕前使用本次主场计划，逐轮指令使用当前主场阶段。人类席位标明需要人类操作；未调度人物没有自动回应回合，幕中也不会自动插入 NPC 或旁白回合。导演应给收令者自身能执行的意图，不能把未调度人物必须回应设为推进前提，或要求角色代写他人回应。这里只描述既有执行边界；作者仍可手动插入旁白。

这项元信息不含私聊阶段、成员或其他角色指令，只由 `director_text()` 加入导演输入，并计入上述固定提示预算；普通摘要、旁白和角色 hydration 不直接携带它。指令生成仍受 `direct_human_seats` 控制。

创建 run 前校验主场计划：已存在且非空缺的行动席位必须属于本频道，并是本幕在场角色；否则在模型调用前报错。不存在或空缺席位仍按既有规则跳过，私聊及仅总结计划沿用各自的校验。

### 2.7 Quote 的组成

```
planned_calls(plan, matrix, cast, act):
  agent_seats = 在场且 occupant.kind == 'agent' 的席位
  for phase in plan.phases: for _ in rounds: for seat in phase.seat_order ∩ agent_seats:
      + actor_turn(seat)         est_in = memory.estimate(seat, act).est_tokens ; est_out = 历史均值
      + memory.estimate 中 pending_distills × distill、pending_monologues × monologue（仅首回合计入）
  if matrix.director_channel: + director_instruct × |agent_seats| × (options.director_every_round ? rounds : 1)
  if open_with_narration:      + narrate × 1
  + summary × 1
  model: 每项带 Agent 的有效模型（AgentHost.effective(...).model_for(is_key_act)）；actor_turn 按席位分行（各席可能用不同模型）
  parallel_factor = 活动分支数（1 或 2；仅用于展示"每往前一幕 ×2"）
→ llm.QuoteEstimator.estimate(planned_calls) → Quote（basis=history 当同 purpose 历史 ≥ 5 条）
```

### 2.8 AdvanceTask（自动推进）

`{ id: TaskId, branch_id, channel_id, acts_requested, acts_done, done_act_ids[], run_ids[], budget_usd_micros?, spent_usd_micros, auto_commit, status: queued|running|succeeded|failed|cancelled, current_act_id?, error? }`。它是 `POST /branches/{id}/advance` 返回的 `task_id` 所指资源（骨架未列此实体，属本包扩展）。`run_ids` 在执行前持久化，成功、失败与取消都保留。`RunCoordinator` 的 run 接口接收 `RunId`，自动推进使用独立 `register_advance / cancel_advance / check_advance(TaskId)`，内部合成信号键不伪装成 `RunId`。

## 3. 端口

### 3.1 需要

```python
# memory
class HydrationService(Protocol):
    def hydrate(self, seat_id, act_id, upto_seq, budget, attribution) -> HydratedContext: ...
    def estimate(self, seat_id, act_id, budget) -> HydrationEstimate: ...

# channel（application 服务 / 查询）
class ChannelPort(Protocol):
    def matrix(self, channel_id) -> PermissionMatrix: ...
    def seats(self, channel_id) -> Sequence[SeatView]: ...                 # 含驱动席
    def append_event(self, act_id, sub_channel_id, kind, author, content, run_id) -> EventView: ...   # 计算受众、分配 seq
    def ensure_sub_channel(self, act_id, kind, member_seat_ids, opened_by, run_id) -> SubChannelView: ...   # 幂等（同 act+kind+成员集）
    def request_sub_channel(self, act_id, requester_seat_id, kind, with_seat_ids, run_id) -> EventView: ...  # kind=request，受众 {驱动席}
    def close_all_open_sub_channels(self, act_id) -> Sequence[EventView]: ...    # 仅 private 投递降级摘要（03 §4.6）
    def delete_run_events(self, act_id, run_id) -> int: ...                       # 草稿幕；按 run_id 删
    def delete_run_sub_channels(self, act_id, run_id) -> int: ...                 # 本 run 开且已无事件的子 channel
    def delete_all_draft_events(self, act_id) -> int: ...                         # Redo / Discard
    def author_view_events(self, act_ids) -> Sequence[EventView]: ...

class ActCastProvider(Protocol):        # channel 声明、本包实现（依赖倒置）
    def present_seat_ids(self, act_id) -> Sequence[SeatId]: ...

# timeline
class TimelinePort(Protocol):
    def open_draft(self, branch_id) -> ActView: ...            # E_DRAFT_EXISTS
    def redraft(self, act_id, name) -> tuple[BranchView, ActView]: ...
    def commit(self, act_id) -> ActView: ...                   # 结构：E_TIP_MOVED / E_ACT_NOT_DRAFT
    def discard(self, act_id) -> None: ...
    def lineage(self, act_id) -> Sequence[ActId]: ...
    def branch(self, branch_id) -> BranchView: ...
    def active_branch_count(self, channel_id) -> int: ...

# world
class EffectiveFactsQuery(Protocol):
    def effective_facts(self, world_id, channel_id, lineage) -> Sequence[FactView]: ...

# curation
def default_layer(author_role) -> Literal['world','channel']: ...          # 纯函数
def default_known_by(evidence: Sequence[EventView], seats) -> Sequence[EntityId]: ...
class CurationPort(Protocol):
    def detect_conflicts(self, candidates, effective_facts, act_id) -> Sequence[ConflictView]: ...
    def materialize_adopted(self, act_id) -> MaterializeReport: ...        # adopted → Fact(born=act)；take_new → 终止

# insight
class InsightPort(Protocol):
    def pre_act_reminders(self, act_id) -> Sequence[ReminderView]: ...
    def post_act_reminders(self, act_id) -> Sequence[ReminderView]: ...

# adjudication
class AdjudicationPort(Protocol):
    def adjudicate(self, act_id, actor_seat_id, check: CheckRequest, run_id) -> tuple[EventView, EventView]: ...  # (过程事件, 结果事件)

# llm
class Gateway(Protocol):
    def complete_structured(self, purpose, messages, schema, hints, attribution) -> dict: ...
    def complete_text(self, purpose, messages, hints, attribution) -> str: ...
class QuoteEstimator(Protocol):
    def estimate(self, planned_calls) -> Quote: ...
class Ledger(Protocol):
    def sum_by_run(self, run_id) -> Usage: ...

# kernel / store
class RehearsalRepos(Repositories, Protocol): ...   # 仓储容器（D-056，取代旧 UnitOfWork）：用例 async def f(repos, ...)
TransactionScope = Callable[[], AbstractAsyncContextManager[None]]   # 执行器（RunExecutor / AdvanceExecutor）开短写事务用
class EventBus(Protocol): publish(event)
class Clock(Protocol): now()
class ActRecordRepo / RunRepo / CandidateRepo / AdvanceTaskRepo(Protocol): ...   # store 实现
class TaskRunner(Protocol):              # server 实现：asyncio 后台任务、取消令牌
    def submit(self, coro, key) -> None; def cancel(self, key) -> bool
```

### 3.2 Agent 端口（本包声明；`rehearsal/agents/` 用 `llm.Gateway` 实现；测试替身脚本化）

```python
class ActorAgent(Protocol):
    def take_turn(self, ctx: HydratedContext, scope: Scope, hints: TurnHints) -> TurnOutput: ...
    # Scope = 'main' | SubChannelId（告知"你正在和谁私下说话"）；TurnHints{ is_key_act, persona_kind, player_persona?, after_check_result? }
class DirectorAgent(Protocol):
    def instruct(self, direction: Direction, digest: StateDigest, seat: SeatView, profile: ProfileView) -> str: ...
    # 输出"梗概而非台词"（PRD §8.2 规则一）；不得泄露其他席位的指令；占位符缺省不指派（options 可改）
    def pick_next(self, digest: StateDigest, candidates: Sequence[SeatId]) -> SeatId: ...   # director_picks 策略用
class NarratorAgent(Protocol):
    def narrate(self, brief: NarrationBrief, digest: StateDigest) -> str: ...
    # NarrationBrief { kind: 'scene_opening' | 'obstacle' | 'interlude', source_text }
    # 编剧写法（destination）下 source_text = scene 头 + 驱动席手写提示，**绝不含方向原文**（D-010）
    # 跑团写法（obstacle）下 source_text = 方向原文（障碍本就该公开）
class SummaryAgent(Protocol):
    def summarize(self, direction: Direction, events: Sequence[EventView], effective_facts: Sequence[FactView]) -> RawSummary: ...
class DirectionAssistant(Protocol):
    def suggest(self, axis: Axis, digest: StateDigest) -> Sequence[Suggestion]: ...   # Suggestion{ axis_value, text }
class DriverAgent(Protocol):
    def propose_direction(self, kind: Literal['destination','obstacle'], digest: StateDigest) -> Direction: ...
class TurnPolicy(Protocol):
    def next_seat(self, phase: Phase, cursor: Cursor, digest_or_none) -> SeatId | None: ...
class BlockDraftSink(Protocol):                    # D-070：模型正在写的稿纸块，组合根绑到实时推送
    def update(self, block: LiveBlock, text: str) -> None: ...        # 这一块的累计全文；在事件循环线程上同步调用
    def end(self, unit_id: str) -> None: ...                           # 这次模型调用返回后（成败都调）、写事务之前
    # LiveBlock{unit_id, block_id, kind, channel_id, act_id, run_id, author_seat_id?, recipient_seat_id?,
    #           sub_channel_id?, sub_kind?, audience_seat_ids}
# DirectorAgent.instruct / NarratorAgent.narrate 另收 on_draft: (已经写出的文字) -> None；ActorAgent 经 TurnHints.on_draft
```

### 3.3 提供（application 用例）

| 用例 | 对应端点 | 事务 |
|---|---|---|
| `OpenAct(branch_id, direction, present_seat_ids, title?, scene?, is_key_act?) → ActDetail` | `POST /branches/{id}/acts` | 一事务 + 事后 `insight.pre_act_reminders` |
| `UpdateDraft(act_id, patch)` | `PATCH /acts/{id}` | 一事务；`E_ACT_NOT_DRAFT` |
| `GetActDetail(act_id) → ActDetail` | `GET /acts/{id}` | 只读；计算 `capabilities` |
| `QuoteAct(act_id, plan?) → Quote` | `POST /acts/{id}/quote` | 只读；零模型调用 |
| `StartRun(act_id, plan?) → Run` | `POST /acts/{id}/runs`、`POST /sub-channels/{id}/run`、`POST /acts/{id}/summary` | 一事务 + 提交后台 |
| `CancelRun(run_id)` | `POST /runs/{id}/cancel` | |
| `HumanTurn(run_id, seat_id, speech?, action?)` / `SkipTurn(run_id, seat_id, mode)` | `POST /runs/{id}/human-turn` / `skip-turn` | 一事务；`E_RUN_NOT_AWAITING` |
| `Narrate(act_id, text) → Event` | `POST /acts/{id}/narration` | 一事务；有活动 run 时事件带其 `run_id`（回滚一致） |
| `Redo(act_id) → ActDetail` | `POST /acts/{id}/redo` | 一事务；`E_RUN_ACTIVE` |
| `DiscardDraft(act_id)` | `DELETE /acts/{id}` | 一事务；`E_RUN_ACTIVE` |
| `CommitAct(act_id) → ActDetail` | `POST /acts/{id}/commit` | **一事务**（§4.7） |
| `SuggestDirections(act_id, axis)` | `POST /acts/{id}/directions/suggest` | 只读 + 模型 |
| `AdvanceBranch(branch_id, acts, budget?, auto_commit) → AdvanceTask` | `POST /branches/{id}/advance` | 后台 |
| `ActRecordCastProvider`（`ActCastProvider` 的实现） | — | — |

## 4. 内部结构与算法

```
fireside_rehearsal/
├── domain/
│   ├── act_record.py     ActRecord、Direction（looks_like_dialogue、axis 表）、Usage
│   ├── plan.py           ActPlan、Phase、PlanOptions、缺省推导
│   ├── run.py            Run、Cursor、状态机转移函数（纯函数：transition(run, event) → run）
│   ├── turn.py           TurnOutput schema、Scope、TurnHints
│   ├── summary.py        RawSummary → Summary 的校验与补全（越界 id 剔除）
│   ├── digest.py         StateDigest、StateDigestBuilder（纯拼装）
│   ├── quote.py          planned_calls()
│   └── ports.py          §3.1 / §3.2 全部 Protocol
├── agents/               LlmActorAgent、LlmDirectorAgent、LlmNarratorAgent、LlmSummaryAgent、LlmDirectionAssistant、LlmDriverAgent
│                         （提示词模板 + schema；只 import fireside_llm.Gateway）
├── policies/             RoundRobinPolicy、DirectorPicksPolicy
└── application/
    ├── open_act.py  update_draft.py  detail.py  quote.py
    ├── start_run.py  run_executor.py  human_turn.py  cancel.py  narrate.py
    ├── summary_stage.py  redo.py  discard.py  commit.py
    ├── suggest.py  advance.py
    └── cast_provider.py
```

### 4.1 OpenAct

```
OpenAct(branch, direction, present, …):
  act    = timeline.open_draft(branch)                                  # E_DRAFT_EXISTS
  matrix = channel.matrix(act.channel_id)
  direction.kind = matrix.direction_kind ; direction.looks_like_dialogue = rule(direction.text)
  校验 present ⊆ channel.seats（非驱动席）且非空
  record = ActRecord(act_id, direction, present, plan=缺省, usage=0, is_key_act)
  repo.save(record); publish ActOpened
  reminders = insight.pre_act_reminders(act.id)                         # 事务外；失败只记日志
  return ActDetail(act, record, runs=[], candidates=[], conflicts=[], reminders, quote=None, capabilities)
```

`capabilities`：`can_run = 无活动 run ∧ kind == rehearsal`；`can_commit = (kind == tidy ∨ summary≠null) ∧ 无活动 run ∧ tip==parent`；`can_redo = 无活动 run ∧ 有事件`；`blockers` 列出对应错误码（AC-SRV-02）。

### 4.2 StartRun 校验

```
StartRun(act, plan):
  act.status == draft                       否则 E_ACT_NOT_DRAFT
  RunRepo.active_for_branch(act.branch_id) 为空   否则 E_RUN_ACTIVE          # D-009：每分支一个活动 run；同 channel 其他分支可并发
  plan 的 phase.scope 若为子 channel：它属于本幕且 open                 否则 E_VALIDATION
  plan 涉及的子 channel 种类被矩阵允许                                    否则 E_PERMISSION_MATRIX
  run = Run(queued, plan, first_seq=None)；save；TaskRunner.submit(execute(run), key=run.id)
  return run (202)
```

### 4.3 RunExecutor.execute（后台）

```
execute(run):
  ctx0 = load(act, record, matrix, seats, lineage)
  attribution = {channel, branch, act, run_id, purpose=…}
  tx: run.status=running; run.first_seq = channel.next_seq(act)-1 + 1; publish RunStarted

  ── 阶段 0：幕前（仅 perform run，即 phases 非空） ──
  if matrix.director_channel:                                       # 编剧写法（D-010）
      for seat in agent_seats(present) ∪ (options.direct_human_seats ? human_seats : ∅):
          tx: sub = channel.ensure_sub_channel(act, 'director', {driver_seat, seat}, opened_by='driver', run_id)
              note = DirectorAgent.instruct(direction, digest(), seat, profile)          # purpose=director_instruct
              channel.append_event(act, sub.id, 'direction_note', author={role:driver}, {text: note}, run_id)
  else if matrix.direction_kind == 'obstacle' and matrix.narrator:   # 跑团写法：方向 = 障碍，公开
      tx: text = NarratorAgent.narrate(NarrationBrief('obstacle', direction.text), digest())
          channel.append_event(act, None, 'narration', {role:driver}, {text}, run_id)
  if open_with_narration and matrix.direction_kind == 'destination' and matrix.narrator:
      tx: text = NarratorAgent.narrate(NarrationBrief('scene_opening', scene_header + driver_hint), digest())    # 不含方向原文
          channel.append_event(act, None, 'narration', {role:driver}, {text}, run_id)

  ── 阶段 1…n：演出 ──
  for (pi, phase) in enumerate(plan.phases):
    for round in 1..phase.rounds:
      if options.director_every_round and round > 1 and matrix.director_channel: 重发指令（同阶段 0）
      cursor.seat = None
      while (seat := TurnPolicy.next_seat(phase, cursor, digest_if_director_picks)) is not None:
        tx: run.cursor = {pi, round, seat}; publish RunProgressed
        check_cancel()
        if occupant(seat).kind == 'human':
            tx: run.status=awaiting_human; run.awaiting={seat, since, options:[skip, let_agent]}; publish RunAwaitingHuman
            wait_for_human(run)                                        # asyncio.Event；被 HumanTurn/SkipTurn/Cancel 唤醒
            continue                                                   # HumanTurn 已在其自己的事务里写事件
        effective = AgentHost.effective(channel, 'actor', seat)
        model = AgentHost.context_model(effective, 'actor_turn', ctx, key_act=record.is_key_act)   # §4.5
        hctx = memory.hydrate(seat, act, upto_seq=channel.max_seq(act), budget(model), attribution+{seat})
        heard, alone = channel.audience_of('speech' | 'inner_monologue', scope, seat)        # 与落库后的事件同一受众
        out = ActorAgent.take_turn(hctx, scope=phase.scope, hints{on_draft: 念头→inner:i(alone)，台词/动作→speech/action(heard)})
        finally: BlockDraftSink.end(unit)                              # 模型调用在写事务外；写事务之前收尾
        tx (本回合短写事务):
            for (kind, text) in [('speech', out.speech), ('action', out.action)] if text:
                channel.append_event(act, scope_sub_id(phase), kind, {seat_id: seat}, {text, structured: out.structured}, run_id)
            if out.request_sub_channel:
                channel.request_sub_channel(act, seat, kind, with_seat_ids, run_id)     # 受众 {驱动席}；Agent 不能自己开（PRD §6.4）
            if out.check_request:
                if matrix.adjudication: adjudication.adjudicate(act, seat, check, run_id)   # 过程 → 裁定子 channel；结果 → 主公屏
                     and options.resolve_after_check: 追加一个同席位承接回合（hints.after_check_result=True）
                else: trace(E_PERMISSION_MATRIX, seat, check)          # 写结构化日志，不产生事件，回合继续（AC-ADJ-03）
            run.usage += ledger_delta
      if plan.pause_each_round and 还有下一轮: tx: run.status=awaiting_human? —— 否：保持 running 但发布 RunProgressed(round_boundary=True)，
            等待 Narrate 或 `POST /runs/{id}/skip-turn {mode: skip}` 作为"继续"信号（设计：轮间暂停复用 awaiting 机制，awaiting.seat_id = driver_seat）

  ── 阶段 S：总结（perform run 与 summary-only run 都执行） ──
  try:
      summary_stage(run)                                                # §4.6
  except ProviderError | OutputInvalid as e:
      tx: run.status=failed; run.error={code(e), msg, stage:'summary'}; publish RunFailed；return     # 不回滚演出事件
  tx: run.last_seq = channel.max_seq(act); run.status=succeeded; record.usage += run.usage; publish RunSucceeded
  insight.post_act_reminders(act)（事务外；ReminderRaised）

on ProviderError | OutputInvalid | ValidationError during 阶段 0/1（重试由 llm 网关做完）:
  rollback(run, code); publish RunFailed
on CancelledError:
  rollback(run, 'E_CANCELLED'); run.status=cancelled; publish RunCancelled

rollback(run, code):
  tx: channel.delete_run_events(act, run.id)        # 只删 run_id == 本 run 的事件（含本 run 期间驱动席注入的旁白与幕前指令）
      channel.delete_run_sub_channels(act, run.id)  # 本 run 开且已空的子 channel
      run.status=failed; run.error={code, stage:'perform'}; record.usage += run.usage（账本保留，AC-REH-04）
```

要点：
- **每回合一事务**：崩溃最多丢一回合，且恢复时按 `run_id` 整体回滚（`store`）。
- **每回合重新 hydrate**（INV-2）；`upto_seq` 取当前幕最大 seq，保证角色看见本幕此前所有可见事件。
- **块草稿（D-070）**：模型写、落库后成为事件的每一块——演员的念头、台词、动作，旁白，幕前指令——写的过程中把累计全文交给 `BlockDraftSink`。演员回合经 `TurnHints.on_draft`（`TurnDraft{inner, speech, action}`：每回合先想的一次与回合中经工具想的念头都走网关的流式输出）；旁白与幕前指令经 `NarratorAgent.narrate` / `DirectorAgent.instruct` 的 `on_draft`。受众在调模型之前按这一块将要落下的事件计算（`ChannelEventService.audience_of`，与 `append_event` 同一条规则，INV-1；幕前指令的导演子场次可能还没开出来，受众直接取 {驱动席, 收令者}——正是该子场次的成员）。草稿只供显示：不落库、不进续传缓冲、不进任何角色的上下文，结果仍以完整验证后的输出为准；失败或 run 回滚时随之作废。`end` 在模型返回后、写事务之前调用，所以同一组的草稿总排在它落库的事件之前。服务端实现见 [15](15-server.md) §4.7 与 [02-realtime](../30-contracts/02-realtime.md) §块草稿。
- 驱动席在 run 期间 `Narrate` 写入的事件带该 `run_id`，因此回滚语义是"回到开跑前"（AC-FE-STAGE-08 的文案依据）。
- `TurnPolicy.round_robin`：按 `phase.seat_order` 顺序，一轮每席位一次。`director_picks`：每次由 `DirectorAgent.pick_next` 在未发言者中挑，一轮内每席位至多一次；总回合数 ≤ rounds × |seats|。

### 4.4 人类回合

```
HumanTurn(run, seat, speech?, action?):
  run.status == awaiting_human ∧ run.awaiting.seat_id == seat      否则 E_RUN_NOT_AWAITING
  tx: for each 非空: channel.append_event(act, scope_of(cursor), kind, {seat_id}, {text}, run.id)
      run.status=running; run.awaiting=None
  wake(run)
SkipTurn(run, seat, mode):
  同前置
  mode=skip:      tx: run.status=running; wake                        # 该席位本轮沉默
  mode=let_agent: tx: 执行一次 §4.3 的 Agent 回合（作者仍是该席位；占据者不变）; run.status=running; wake
```

`RunAwaitingHuman` 只推给该席位的订阅者（`as_seat == seat`）与作者视图订阅者（`02-realtime.md`）。

### 4.5 用哪个模型（D-057）

模型由 Agent 决定：角色模板选模型（可另选命门幕模型，`record.is_key_act` 时用它），剧本里的 Agent 档案可覆盖；
都没选 → llm 的缺省槽位（02-llm.md §4.3）。rehearsal 不再读档位表、剧本 `tier_overrides` 或席位 `model_tier_override`（均已取消）。

每回合在 hydrate 前按这套有效配置解析模型窗口，bench 记录同一装填模型；不能用缺省槽位窗口描述实际指定模型。窗口经 `AgentHost.context_model` 解析：经网关的 harness 与实际调用同一解析；Codex / Claude SDK / Kimi Code / OpenCode 这类不经网关的 harness 只查目录取窗口（不要求网关有可用模型），目录里没有或没配模型时用 loop 注册表登记的窗口（20-agents.md §3.2）。导演指令窗口、报价估算与试演预览走同一入口。派生记忆仍按自己的用途选择模型，只继承业务归因。`test_actor_model_budget.py` 用真实离线 run 核对模板、席位覆盖和命门幕三种路径的预算、观测及 actor 账本一致。

（旧表，已被取代：）

| purpose | 缺省 tier | 覆盖 |
|---|---|---|
| `actor_turn` | `standard`；`record.is_key_act` → `strong` | ~~`seat.occupant.model_tier_override`~~ |
| `director_instruct` / `narrate` / `driver_propose` / `direction_suggest` | `standard` | ~~channel settings~~ |
| `summary` | `strong` | ~~channel settings~~ |
| `distill` / `monologue` / `compact`（memory 发起，attribution 带本 run） | `cheap` | channel settings（Q-008） |
| `ooc`（桌外席位回合，scope 为 ooc 子 channel） | `cheap` | — |

`TurnHints.persona_kind` 取 `matrix.agent_persona_kind`；`player` 时附 `seat.occupant.player_persona`——这就是 TRPG"玩家人格"的全部注入点，没有 `if trpg`（INV-3）。

### 4.6 总结阶段与候选补全

```
summary_stage(run):
  events = channel.author_view_events([act])                        # 作者视图：含全部子 channel（PRD §6.5 私聊照常进抽取）
  facts  = world.effective_facts(world, channel, timeline.lineage(act))
  raw    = SummaryAgent.summarize(direction, events, facts)         # purpose=summary（strong）
  summary = validate(raw, events, facts)                            # 越界 id 剔除；无证据候选剔除
  for c in summary.candidates:
      evidence = events[c.source_event_ids]
      c.author_role     = 'driver' if all(e.author.role in {driver, system} for e in evidence) else 'seat'    # 混合出处取保守方向 seat
      c.default_layer   = curation.default_layer(c.author_role)
      c.default_known_by= curation.default_known_by(evidence, seats)
      c.status = pending
  conflicts = curation.detect_conflicts(summary.candidates, facts, act)     # 结构冲突零 LLM；语义冲突按设置（Q-007）
  标记 conflicted 候选并写 conflict_ids
  tx: record.summary = summary; CandidateRepo.save_all; publish SummaryReady, ReminderRaised(事后)
```

Summary-only run（`phases=[]`）只执行本阶段；重生成会**替换**旧总结，并把旧的 `pending` 候选标记为 `discarded`（已 `adopted` / 已裁决的保留）。

### 4.7 CommitAct（一个写事务）

```
CommitAct(act):
  前置（读）：act.status == draft                         否则 E_ACT_NOT_DRAFT
             无活动 run（running | awaiting_human）        否则 E_RUN_ACTIVE
             record.kind == rehearsal ⇒ record.summary ≠ null 否则 E_SUMMARY_REQUIRED（tidy 草稿免此项）
  tx:
    channel.close_all_open_sub_channels(act)               # 仅 private 投递降级摘要（受众 = 在场 + 驱动席）
    curation.materialize_adopted(act)                      # adopted 候选 → Fact(born_act_id = act, provenance adopted|driver)；take_new → FactTermination(existing, act, resolution)
    timeline.commit(act)                                   # 结构前置：tip == parent（E_TIP_MOVED）→ status committed，tip 前移，draft 清空
    publish ActCommitted（提交后派发）
  return GetActDetail(act)
```

任一步失败整事务回滚，不会出现"设定已物化但幕未定稿"。`pending` 候选保留可日后采纳（出生于目标分支草稿，AC-CUR-02）。

### 4.8 Redo / Discard

```
Redo(act):    无活动 run 否则 E_RUN_ACTIVE；tx: channel.delete_all_draft_events(act)；删除本幕全部子 channel、候选、冲突、事后提醒；record.summary=None；runs 记录保留（用量与账本不动）
Discard(act): 无活动 run；tx: 同 Redo 的清理 + timeline.discard(act)（status=discarded）；ActRecord 保留（账本引用 act_id）
```

### 4.9 SuggestDirections（D-026）

```
axis 缺失或 'none'                         → E_VALIDATION
values = AXIS_TABLE[axis]（cost 轴：在场实体 ≥ 2）
sugg = DirectionAssistant.suggest(axis, digest)          # 提示词：为每个允许取值各写一条方向；给意图不给台词
校验：每条 sugg.axis_value ∈ values；取值两两不同；条数 ∈ [2, 3]；否则一次修复重试再 E_MODEL_OUTPUT_INVALID
```

### 4.10 AdvanceBranch

**当前实现**：方向生成前，按驱动席有效模型与 `driver_autopilot` 用途进行零调用报价；随后检查演出报价。任务费用使用 `job_id=task.id` 与持久化 `run_ids` 对应的完整账本并集，含方向、记忆、语义判定以及成功、失败、取消的调用；同一记录同时带 task / run 归因时仅计一次。失败保存不会覆盖已落库的 run 关联，启动恢复同样重算费用。模型调用仍在写事务外。报价是调用前估算，实际用量可能超过估算；此机制阻止后续调用，不宣称提供方单次实际费用的硬截断。

```
前置：驱动席 occupant.kind == 'agent'（E_VALIDATION，blocker 'driver_seat_not_agent'）；分支无草稿且无活动 run
task = AdvanceTask(running)；TaskRunner.submit
loop i in 1..acts:
  check_cancel(); if budget and task.spent >= budget: fail(E_BUDGET_EXCEEDED)
  driver_quote = Gateway.quote(driver_autopilot, 驱动席有效模型)
  if budget and task.spent + driver_quote.total > budget: fail(E_BUDGET_EXCEEDED)
  direction = DriverAgent.propose_direction(matrix.direction_kind, digest(branch.tip))
  task.spent = 任务关联的完整账本合计（含 driver / 已完成与失败 run）
  present   = 上一幕在场席位（首幕：全部非驱动席）
  detail    = OpenAct(branch, direction, present)                    # act.opened
  quote     = QuoteAct(act)；随 `act.opened` 的 payload.quote 推送（`02-realtime.md`）
  if budget and task.spent + quote.total > budget: fail(E_BUDGET_EXCEEDED)（草稿保留，供人接手）
  run = StartRun(act)；同一短事务保存 task.run_ids += run.id；await 终态
  task.spent = 任务关联的完整账本合计（成功、失败、取消都计入）
  若 failed/cancelled → task.fail(run.error.code)
  if auto_commit: CommitAct(act)  else: break（留草稿给人定稿）
  task.done_act_ids.append(act)
task.status = succeeded
```

回归：`test_advance_spent_includes_direction_and_failed_runs` 从未按 run 预筛的账本核对方向、成功 / 失败费用，覆盖 job / run 重叠与重复 run ID；预算小于方向报价时零方向调用。`test_semantic_model_calls_are_in_full_run_ledger` 与 `backend/tests/test_model_attribution.py` 验证语义辅助调用的完整业务归因。`test_run_and_advance_cancellation_have_separate_typed_entries` 验证两类信号独立取消。

## 5. 关键流程

### 5.1 开幕 → 推演 → 总结 → 定稿（编剧写法）

```mermaid
sequenceDiagram
  autonumber
  participant UI as 舞台
  participant RH as rehearsal
  participant TL as timeline
  participant IN as insight
  participant CH as channel
  participant ME as memory
  participant AG as agents(llm)
  participant CU as curation
  UI->>RH: OpenAct(branch, direction, present)
  RH->>TL: open_draft(branch)
  RH->>IN: pre_act_reminders(act)
  RH-->>UI: ActDetail + reminders（act.opened, reminder.raised）
  UI->>RH: QuoteAct(act) → Quote
  UI->>RH: StartRun(act, plan) → 202 Run(queued)
  RH->>CH: ensure_sub_channel(director, {driver, seat}) × 每个 Agent 席位
  RH->>AG: DirectorAgent.instruct(direction, digest, seat)
  RH->>CH: append_event(direction_note, run_id)（受众 {driver, seat}）
  loop 每阶段 · 每轮 · 每席位
    RH->>ME: hydrate(seat, act, max_seq, budget, attribution)
    ME->>CH: visible_events(seat, lineage)（含该席位自己的 direction_note）
    RH->>AG: ActorAgent.take_turn(ctx, scope, hints) → TurnOutput
    RH->>CH: append_event(speech/action, run_id) → seq、受众快照
    CH-->>UI: 推送 event.appended（按 as_seat 过滤）
    RH-->>UI: 推送 run.progress
  end
  RH->>CH: author_view_events(act)
  RH->>AG: SummaryAgent.summarize(direction, events, effective_facts)
  RH->>RH: 校验 + curation.default_layer / default_known_by
  RH->>CU: detect_conflicts(candidates, facts, act)
  RH-->>UI: 推送 summary.ready, run.succeeded
  UI->>CU: adopt / discard / resolve（见 08-curation）
  UI->>RH: CommitAct(act)
  RH->>CH: close_all_open_sub_channels(act)（降级摘要）
  RH->>CU: materialize_adopted(act)
  RH->>TL: commit(act)
  RH-->>UI: ActDetail(committed) · 推送 act.committed
```

### 5.2 演出阶段失败与回滚

```mermaid
sequenceDiagram
  autonumber
  participant RH as RunExecutor
  participant ME as memory
  participant AG as ActorAgent(llm)
  participant CH as channel
  participant LG as llm.Ledger
  Note over RH: 第 4 回合
  RH->>ME: hydrate(...)
  RH->>AG: take_turn(...)
  AG-->>RH: ProviderError（网关已重试 3 次）
  RH->>CH: delete_run_events(act, run_id)（前 3 回合事件 + 幕前指令）
  RH->>CH: delete_run_sub_channels(act, run_id)
  RH->>LG: （不删）账本保留 3 回合的用量
  RH->>RH: run.failed{code, stage: perform}; record.usage += run.usage
  RH-->>UI: 推送 run.failed
  Note over RH: 方向、在场、草稿幕保留；用户可重新开跑
```

### 5.3 人类席位回合

```mermaid
sequenceDiagram
  autonumber
  participant RH as RunExecutor
  participant RT as server 实时推送
  participant U as 席位 B 的用户（as_seat=B）
  participant CH as channel
  RH->>RH: TurnPolicy → seat B（human）
  RH->>RH: run.status = awaiting_human{seat: B}
  RH->>RT: RunAwaitingHuman → 只推 as_seat=B 与作者视图订阅者
  RT-->>U: run.awaiting_human {seat_id: B, options: [skip, let_agent]}
  U->>RH: POST /runs/{id}/human-turn {seat_id: B, speech}
  RH->>CH: append_event(speech, author={seat: B}, run_id)
  RH->>RH: run.status = running；唤醒执行器
  Note over RH: 或 skip-turn{skip}：沉默继续；{let_agent}：Agent 代演一回合，作者仍为 B
```

### 5.4 Run 状态机

见 `03-domain-model.md §12` 与本文 §2.3 转移表。

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 演出阶段模型失败 / 输出非法（重试后） | 回滚本 run 全部事件与空子 channel；`failed(stage=perform)`；方向保留；账本保留（AC-REH-04） |
| 总结阶段失败 | `failed(stage=summary)`，**演出事件保留**；用户用 `POST /acts/{id}/summary`（summary-only run）重生成。理由：演出已完整，重跑要再付一遍；Q-015 只规定"总结未就绪则不 succeeded"，未规定回滚——本文取此细化 |
| 取消 | 任何阶段都回滚本 run 事件（用户明确放弃这次尝试）；`cancelled` |
| 进程重启 | `store` 启动恢复：`running/awaiting_human` → 回滚 + `failed(E_INTERRUPTED)`；`AdvanceTask running` → `failed(E_INTERRUPTED)` |
| 同分支重复开跑 | `E_RUN_ACTIVE`；不同分支并发允许（D-009） |
| 人类席位无人响应 | 无超时（D-030）；驱动席 `skip` / `let_agent` / `cancel` |
| Agent 申请开私聊 | 只产生 `request` 事件（受众驱动席）；驱动席决定是否 `POST /acts/{id}/sub-channels`；本 run 不自动进入该子 channel（幕内串行由驱动席另起子 channel run） |
| TRPG 关掉 `narrator`（矩阵禁止） | `channel` 的矩阵校验拒绝；本包不再判断 |
| 编剧写法下 Agent 发 `check_request` | 记日志 `E_PERMISSION_MATRIX`，丢弃请求，回合继续（AC-ADJ-03） |
| 方向被 PATCH 而已有 run 事件 | 允许（下一次 run 的幕前指令按新方向下发）；已产事件不动 |
| 在场席位被改为不含已有事件作者 | 允许保存，但 `capabilities.blockers` 提示；受众快照不追溯修改（D-006） |
| `is_key_act` 中途切换 | 只影响后续回合的 tier 选择 |
| 报价与实际偏差大 | `Quote.basis` 标注；账本按 purpose 滑动平均校准（`llm`）|
| `AdvanceBranch` 的 auto_commit 遇冲突候选 | 冲突候选保持 `conflicted`、不物化；定稿照常（人日后裁决）；`pending` 候选亦保留 |
| 子 channel run 时成员含人类 | 同主公屏：`awaiting_human`，scope 为该子 channel |
| 同一幕多次 perform run（"继续推演这一幕"） | 允许；每次 run 重发幕前指令（导演看见进展）；事件累加；总结替换 |

## 7. 验收与测试

守护：**INV-1（D-010）、INV-2、INV-3、INV-5、INV-6、INV-9**（验证 V-2c、V-3a、V-3b、V-5a、V-5b、V-6b、V-9b）。

| 验收 | 测试用例 | 类型 |
|---|---|---|
| AC-REH-01 | T-REH-01 `OpenAct` 返回含 `reminders` 的 `ActDetail`；`insight` 替身被调用一次 | I |
| AC-REH-02 | T-REH-02 3 Agent × 2 轮 ⇒ 6 次 hydrate、6 次 take_turn、事件 `run_id` 一致、6 次 `RunProgressed` | I |
| AC-REH-03 | T-REH-03a 编剧矩阵：每个 Agent 席位一个 director 子 channel + 一条 `direction_note`；断言各席位 `HydratedContext.as_text()` 不含方向原文哨兵、含自己的指令哨兵、不含他人指令哨兵。T-REH-03b TRPG 矩阵：无 director 子 channel；存在受众为在场 + 驱动席的 `narration` 且含方向原文 | I |
| AC-REH-04 | T-REH-04 第 4 回合注入 `ProviderError` ⇒ 事件数回到开跑前、`failed(stage=perform)`、`record.direction` 不变、账本条数 = 3 回合的调用数 | I |
| AC-REH-05 | T-REH-05 席位 B 为人：状态进入 `awaiting_human`；推送替身只收到 as_seat=B 与作者两路；`human-turn` 后事件作者为 B 且 run 继续；`skip` 无事件；`let_agent` 产生作者为 B 的事件 | I |
| AC-REH-06 | T-REH-06 总结三项非空；候选含 `gate1_reason` / `author_role` / `default_layer` / `default_known_by` / `source_event_ids`；`facts_invoked ⊆` 传入设定；越界 id 被剔除 | I |
| AC-REH-07 | T-REH-07 `CommitAct` 成功后 `UpdateDraft` → `E_ACT_NOT_DRAFT`；缺总结 → `E_SUMMARY_REQUIRED`；活动 run → `E_RUN_ACTIVE`；tip 被他人前移 → `E_TIP_MOVED` 且无 fact 被物化（事务回滚） | I |
| AC-REH-08 | T-REH-08 `QuoteAct` 零模型调用；run 后 `run.usage == Ledger.sum_by_run(run_id)`（含 memory 发起的 distill / monologue） | I |
| AC-REH-09 | T-REH-09 `looks_like_dialogue` 规则表驱动用例（成对引号 + 说 / 道；人名冒号行；反例：只有引号无言说动词） | U |
| AC-REH-10 | T-REH-10 `axis=life` ⇒ 2–3 条、`axis_value ∈ {杀, 不杀}` 且互异；无 axis ⇒ `E_VALIDATION`；替身返回同轴值重复 ⇒ 修复重试后 `E_MODEL_OUTPUT_INVALID` | I |
| AC-REH-11 | T-REH-11 Agent 驱动席推进 3 幕：每幕 act.opened → run → summary.ready → act.committed；预算 X 设为 2 幕成本 ⇒ 第 3 幕前 `E_BUDGET_EXCEEDED`；驱动席为人 ⇒ `E_VALIDATION` | I |
| AC-REH-12 | T-REH-12 同分支第二个 `StartRun` ⇒ `E_RUN_ACTIVE`；另一分支并发 run 成功且两幕 seq 各自独立 | I |
| AC-REH-13 | T-REH-13 `Redo` 后事件 / 总结 / 候选 / 子 channel 为空，方向与在场不变，runs 记录与账本不变 | I |
| AC-REH-14 | T-REH-14 TRPG 矩阵下 `check_request` ⇒ `adjudicate` 被调用；过程事件受众 = {驱动席}，结果事件受众 = 在场 + 驱动席；`resolve_after_check` 触发同席位承接回合 | I |
| INV-3 | T-REH-15 架构：`fireside_rehearsal` 中不出现 `preset` / `Mode` 枚举引用（白名单外）；T-REH-16 `custom` 矩阵（编剧但 `adjudication=on`）下 `check_request` 走裁定 | A / I |
| INV-2 | T-REH-17 架构：`agents/` 与 `application/` 无模块级可变对象、Agent 类无跨调用字段 | A |
| INV-5 | T-REH-18 总结阶段用"调用即失败"替身替换 `curation` 以外的一切模型端口后，候选 `default_layer` 仍能计算（证明归属判定不经模型） | U |
| — | T-REH-19 总结阶段失败：演出事件保留、`failed(stage=summary)`；随后 summary-only run 成功并替换总结 | I |
| — | T-REH-20 取消：`awaiting_human` 中取消 ⇒ 事件回滚、`cancelled`；对终态 run 重复取消幂等 | I |
| — | T-REH-21 驱动席在 run 暂停时 `Narrate` 的事件带 `run_id`；run 失败后该旁白一并回滚 | I |
| — | T-REH-22 `director_picks` 策略：一轮内每席位至多一次，总回合数 ≤ rounds × |seats| | U |
