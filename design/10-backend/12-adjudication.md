# 12 · adjudication（裁定）

> 包：`fireside-adjudication` · 层：与 `memory` `curation` `insight` `access` 同层 · 守护：INV-1、INV-3、INV-8 · 里程碑：端口与 stub **M1 起存在**；完整实装 M7

## 1. 职责与边界

**一句话**：把"这个行动成不成"这件事交给一个可插拔的规则引擎，过程写进只有驱动席看得见的裁定子 channel，结果写到公屏上所有人看得见（PRD §8.1 "结果公开、过程不公开"）。

**负责**

- `RulesEngine` / `Rng` 端口与缺省的系统中立 `GenericD20Engine`
- 用例 `Adjudicate`：校验矩阵 → 取 / 开裁定子 channel → 引擎解析 → 写两条事件
- 结果句的模板化措辞（不含骰值细节，可配）
- 驱动席手动裁定路径

**不负责**

- 决定 TRPG 模式下"障碍怎么给"（`rehearsal` 的方向 → 旁白）
- 角色卡的编辑（`world.CharacterProfile.sheet`）
- 任何形式的**平衡性、难度合理性、公平性评价**——PRD §14 明确不做且预告"裁定层上线后此边界会被持续挤压"。本包的响应 schema 里没有一个字段能承载这类结论（INV-8）

**为什么 M1 就要有这个包**：INV-3 要求两种写法是同一套代码的不同配置。若裁定作为 M7 的"新分叉"补进来，`rehearsal` 就会长出 `if trpg`。因此 `TurnOutput.check_request`、`SubChannel.kind = adjudication`、`Event.kind ∈ {adjudication_process, adjudication_result}`、`PermissionMatrix.adjudication` 与本包的端口在 M1 全部存在；编剧矩阵下端口永远收到 `adjudication = off`，行为由字段而非模式枚举决定。

**依赖**（`04-architecture.md §3`）：`world`（读 `sheet`）、`channel`（矩阵、子 channel、事件）。被 `rehearsal` 依赖。

## 2. 领域模型

复用 `03-domain-model.md` 的 `CheckRequest` `CheckResult`（§9）、`SubChannel(kind = adjudication, member_seat_ids = [驱动席])`（§4.4）、`Event(kind = adjudication_process | adjudication_result, author = {role: system})`（§4.5）、`CharacterProfile.sheet`（§3.2）。

### 2.1 CheckRequest（展开 §9）

| 字段 | 类型 | 说明 |
|---|---|---|
| `actor_seat_id` | `seat_…` | 谁在检定 |
| `skill` | str | 技能 / 属性键，对应 `sheet.skills[skill]` |
| `difficulty` | `int \| easy \| medium \| hard`? | 缺省 `medium`（缺省难度表，不是"评估"）|
| `modifiers[]` | `[{label, value: int}]` | 情境修正（驱动席或 Agent 给出，如"守卫已醉 +2"）|
| `intent` | str | 行动的一句话（"说服守卫放行"），结果句的素材。**§9 未列，本文补充** |
| `target_entity_id` | `ent_…`? | 行动对象（可选）|

### 2.2 CheckResult（展开 §9）

| 字段 | 说明 |
|---|---|
| `roll` | 原始骰值 |
| `total` | 骰值 + 技能修正 + Σ modifiers |
| `success` | `total ≥ difficulty` |
| `margin` | `total − difficulty` |
| `breakdown` | `{engine, dice: "1d20", skill_modifier, modifiers[], difficulty, difficulty_label?, critical: none \| success \| failure}` |

`breakdown` 只描述算法输入输出，**没有**任何"这个难度合理吗"之类的字段。

### 2.3 ResultPhrasing（结果句配置，`ChannelSettings` 扩展项 `adjudication.reveal`）

| `reveal` | 公屏结果句 | 缺省 |
|---|---|---|
| `outcome_only` | 「张三成功说服了守卫。」 | |
| `margin_band` | 「张三成功说服了守卫（险胜）。」 | **是** |
| `numbers` | 「张三说服守卫：17 对难度 15，成功。」 | |

margin 档：`|margin| ≤ 2` → 险胜 / 惜败；`3–9` → 成功 / 失败；`≥ 10` → 大获成功 / 一败涂地；`critical` 覆盖为"奇迹般地" / "彻底地"。

## 3. 端口

### 3.1 依赖端口

```python
class Rng(Protocol):
    def roll(self, sides: int) -> int: ...            # 1..sides
    # 实现：SeededRng(seed) 用 random.Random；生产环境种子来自 OS 熵，除非 debug.deterministic_dice

class RulesEngine(Protocol):                         # 扩展点 entry point "fireside.rules_engines"
    name: ClassVar[str]                              # "generic-d20"
    def resolve(self, request: CheckRequest, sheet: Mapping[str, Any], rng: Rng) -> CheckResult: ...
    def skills(self, sheet: Mapping[str, Any]) -> Sequence[str]: ...   # 供 UI / Agent 提示可用技能键；可返回空

class PermissionQuery(Protocol):                     # channel
    def matrix(self, channel_id: ChannelId) -> PermissionMatrix: ...

class SubChannelServices(Protocol):                  # channel.application
    def find_open(self, act_id: ActId, kind: Literal["adjudication"]) -> SubChannel | None: ...
    def open(self, act_id: ActId, kind: Literal["adjudication"], member_seat_ids: Sequence[SeatId],
             opened_by: Literal["driver"]) -> SubChannel: ...
    def append_event(self, spec: EventSpec) -> Event: ...       # 受众由 channel 按 03 §11.4 快照

class SeatQuery(Protocol):                           # channel
    def seat(self, seat_id: SeatId) -> Seat: ...
    def driver_seat(self, channel_id: ChannelId) -> Seat: ...

class ProfileQuery(Protocol):                        # world
    def sheet(self, entity_id: EntityId) -> Mapping[str, Any]: ...   # 无角色卡 → {}
    def display_name(self, entity_id: EntityId) -> str: ...

class EngineRegistry(Protocol):
    def get(self, name: str) -> RulesEngine: ...     # 内建 + entry points；未知名 → E_VALIDATION
```

另需 `kernel.Clock`（事件时间）。本包不需要仓储——它不拥有持久状态；一切结果都是 `channel` 的事件。

### 3.2 提供（application）

| 用例 | 签名 | 说明 |
|---|---|---|
| `Adjudicate` | `(act_id, request: CheckRequest, *, rng: Rng, engine_name?: str) -> Adjudication{result, process_event_id, result_event_id}` | `rehearsal` 在回合内调用；`engine_name` 缺省取配置 `adjudication.engine`（可被 `ChannelSettings` 覆盖）|
| `ManualAdjudicate` | `(act_id, actor_seat_id, intent, success: bool, note: str) -> Adjudication` | 驱动席不掷骰直接裁定；同样写两条事件，`breakdown.engine = "manual"` |
| `phrase_result` | 纯函数 `(name, intent, result, reveal) -> str` | 模板资源 `templates/zh-CN/adjudication.toml` |
| `GenericD20Engine` | `RulesEngine` 实现 | 见 §4.2 |

## 4. 内部结构与算法

### 4.1 包结构

```
fireside_adjudication/
├── domain/   request.py result.py ports.py phrasing.py errors.py
├── engines/  generic_d20.py（内建）
├── application/ adjudicate.py registry.py
└── templates/zh-CN/adjudication.toml
```

### 4.2 GenericD20Engine

```
resolve(req, sheet, rng):
  roll = rng.roll(20)
  skill_mod = int(sheet.get("skills", {}).get(req.skill, sheet.get("attributes", {}).get(req.skill, 0)))
  mods = sum(m.value for m in req.modifiers)
  difficulty, label = ({easy: 10, medium: 15, hard: 20}[req.difficulty] if 文本 else req.difficulty, 对应 label)
                      ; None → (15, "medium")
  total = roll + skill_mod + mods
  critical = success if roll == 20 else failure if roll == 1 else none
  success = (total >= difficulty) or critical == success ; critical == failure → success = False
  margin = total - difficulty
  return CheckResult(roll, total, success, margin,
                     breakdown={engine: "generic-d20", dice: "1d20", skill_modifier: skill_mod,
                                modifiers: req.modifiers, difficulty, difficulty_label: label, critical})
```

`sheet` 约定（系统中立，PRD §7.4.5）：`{system?: str, attributes: {str: int}, skills: {str: int}, …}`；引擎只读，缺键为 0。其他规则系统通过 entry point 注册，自行解释 `sheet`。

### 4.3 Adjudicate

```
Adjudicate(act_id, req, rng, engine_name?):
  ch = 所属 channel（经 act → channel_id）
  if PermissionQuery.matrix(ch).adjudication != on: raise PermissionMatrixViolation   # → E_PERMISSION_MATRIX
      # rehearsal 捕获：写一条 kind=system、受众 [驱动席] 的事件记录"席位 X 请求裁定被矩阵拒绝"，回合继续（AC-ADJ-03）
  driver = SeatQuery.driver_seat(ch)
  sub = SubChannelServices.find_open(act_id, adjudication) or open(act_id, adjudication, [driver.id], opened_by=driver)
      # 每幕至多一个裁定子 channel；幕定稿时随其他子 channel 一起关闭（03 §11.6），关闭时不投递降级摘要（`03-domain-model.md §4.6`：仅 `private` 投递）
  actor = SeatQuery.seat(req.actor_seat_id); name = ProfileQuery.display_name(actor.entity_id)
  result = EngineRegistry.get(engine_name or 配置).resolve(req, ProfileQuery.sheet(actor.entity_id), rng)
  process_text = render("process", name=name, req=req, result=result)      # 含全部数字与修正明细
  e1 = append_event(act_id, sub_channel_id=sub.id, kind=adjudication_process, author={role: system}, text=process_text)
  e2 = append_event(act_id, sub_channel_id=None, kind=adjudication_result, author={role: system},
                    text=phrase_result(name, req.intent, result, reveal=设置), structured=None)
  return Adjudication(result, e1.id, e2.id)
```

两条事件的**受众由 `channel` 计算**（03 §11.4）：`e1` 受众 = `[驱动席]`；`e2` 受众 = 在场席位 + 驱动席。本包不自己算受众，避免出现第二套可见性逻辑（INV-1）。

`seq` 顺序：`e1` 先于 `e2`（同一事务内连续分配），因此作者视图看到"过程 → 结果"，角色视图只看到结果。

### 4.4 与 rehearsal 的接口

- `TurnOutput.check_request: CheckRequest | None`（03 §6.4）。Actor Agent 的受限输出 schema **总是**包含该可选字段；编剧矩阵下提示词不介绍检定（`rehearsal` 负责），即便模型仍填了也会被 `Adjudicate` 按矩阵拒绝。
- `rehearsal` 在同一回合内先落 Agent 的 speech / action 事件，再调用 `Adjudicate`，再把 `result_event` 作为下一个席位 hydrate 的可见事件（无需额外传参——它就在公屏上）。
- `rng`：`rehearsal` 为每个 run 构造 `SeededRng(seed = hash(run_id, seq))`，测试与 `bench` 可完整重放；`debug.deterministic_dice = false` 时种子取 OS 熵。

### 4.5 手动裁定入口

驱动席在裁定子 channel 里可以自己当规则引擎：`POST /sub-channels/{id}/messages {text, kind: adjudication_process, result?: {actor_seat_id, intent, success}}`——`text` 作为过程记录写入子 channel；若带 `result`，服务端调用 `ManualAdjudicate` 再补一条公屏结果事件。不带 `result` 则只是驱动席的备注。（`result` 字段见 `01-rest-api.md §7`。）

### 4.6 与 export 的关系

`scope = adjudication` 的事件在剧本导出中归 GM notes 层（`10-export.md §4.4`）；结果事件在正文。模组导出不含任何事件，因此裁定不影响模组（PRD §7.4.5）。

## 5. 关键流程

```mermaid
sequenceDiagram
  autonumber
  participant RH as rehearsal(回合)
  participant AJ as adjudication.Adjudicate
  participant CH as channel
  participant W as world
  participant EN as RulesEngine
  RH->>RH: Actor 输出 TurnOutput{action, check_request}
  RH->>CH: append_event(action)
  RH->>AJ: Adjudicate(act, check_request, rng)
  AJ->>CH: matrix(channel).adjudication == on ?
  alt off
    AJ-->>RH: PermissionMatrixViolation
    RH->>CH: append_event(kind=system, 受众 [驱动席], "裁定请求被拒")
  else on
    AJ->>CH: find_open / open(adjudication, [驱动席])
    AJ->>W: sheet(actor.entity) / display_name
    AJ->>EN: resolve(request, sheet, rng)
    AJ->>CH: append_event(process, sub=裁定, author=system)   # 受众 [驱动席]
    AJ->>CH: append_event(result, main, author=system)        # 受众 在场+驱动席
    AJ-->>RH: Adjudication{result, e1, e2}
  end
  RH->>RH: 下一席位 hydrate（结果事件已在公屏）
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 矩阵 `adjudication = off`（编剧写法）| `E_PERMISSION_MATRIX`；由调用方记录并继续（AC-ADJ-03）|
| 角色无 `sheet` / 无该技能 | 修正 0；`breakdown.skill_modifier = 0`，过程文本注明"未设定"（观测，不评价）|
| `difficulty` 缺省 | `medium = 15`；过程文本标注"缺省难度"——这是缺省值，不是系统对难度的判断 |
| `difficulty` 为负数或 > 100 | `E_VALIDATION` |
| 未知 `engine_name` | `E_VALIDATION`；配置层在启动时校验缺省引擎存在 |
| 引擎抛异常 | 视为本回合失败：不写任何事件，向 `rehearsal` 抛 `AdjudicationFailed`，由其决定 run 是否 `failed`（缺省：写 system 事件记录后继续）|
| `actor_seat_id` 不在场 | `E_VALIDATION`（在场名单由 `rehearsal` 传入校验）|
| 裁定子 channel 关闭时 | **不投递降级摘要**：结果本就公开，过程本就不该以任何形式外泄。`channel.close` 对 `kind ≠ private` 一律跳过摘要（`03-domain-model.md §4.6` 已定）|
| 同一回合多次检定 | 允许；共用同一裁定子 channel，seq 递增 |
| 人类席位需要检定 | 人类通过 `human-turn` 只能提交 speech / action；检定由驱动席用手动入口或 Agent 代掷（`let_agent`）——P2 客人场景再加人类自掷 |
| `reveal = numbers` 与 INV-1 | 数字公开是驱动席的选择（掷骰公开在跑团里常见），不违反可见性：过程细节（修正来源）仍只在子 channel |

## 7. 验收与测试

守护的不变式：**INV-1**（过程事件受众仅驱动席，由 `channel` 快照；本包不自算受众）、**INV-3**（无模式枚举；只读 `matrix.adjudication` 字段；端口 M1 起存在）、**INV-8**（`CheckResult` / `breakdown` / 结果句无评价字段与评价词）。

对应验收：AC-ADJ-01 … AC-ADJ-03；配合 AC-REH-14、AC-CHN-01（TRPG 约束）。

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-ADJ-01 | U | `SeededRng(42)` 下两次相同 `CheckRequest` → 相同 `CheckResult`；不同种子 → 骰值分布覆盖 1..20（10k 次）| AC-ADJ-01 |
| T-ADJ-02 | U | `GenericD20Engine`：skill 3、modifiers +2、roll 12、difficulty hard → total 17、success False、margin −3、label hard；roll 20 且 total < difficulty → success True、critical success；roll 1 → success False | AC-ADJ-01 |
| T-ADJ-03 | U | 缺 `sheet` / 缺技能 → 修正 0；文本 difficulty 映射 10/15/20；None → 15 | §4.2 |
| T-ADJ-04 | I | TRPG 矩阵下 `Adjudicate`：产生一个 `adjudication` 子 channel（成员 [驱动席]）；`e1.audience == [驱动席]`；`e2.audience == 在场 + 驱动席`；`e1.seq < e2.seq` | AC-ADJ-02, INV-1 |
| T-ADJ-05 | I | 同幕第二次检定复用同一子 channel；不同幕各自新建 | §4.3 |
| T-ADJ-06 | I | 编剧矩阵下 `Adjudicate` → `PermissionMatrixViolation`；`rehearsal` 集成：run 继续、存在受众 [驱动席] 的 system 事件 | AC-ADJ-03 |
| T-ADJ-07 | I | `custom` 矩阵（编剧但 `adjudication = on`）→ 裁定成功：证明行为随字段而非 preset | INV-3, V-3b |
| T-ADJ-08 | A | 包内无 `preset` / `Mode` 枚举引用；只出现 `matrix.adjudication` | INV-3, V-3a |
| T-ADJ-09 | S | `CheckResult` / `breakdown` / `Adjudication` 的 schema 字段名不匹配 `/score\|rating\|grade\|rank\|quality\|balance\|fair/i`；结果句模板无"合理 / 太难 / 太简单"等评价词 | INV-8 |
| T-ADJ-10 | U | `phrase_result` 三种 `reveal`：`outcome_only` 无数字；`margin_band` 按 margin 档给"险胜 / 惜败 / 大获成功 / 一败涂地"；`numbers` 含 total 与 difficulty | §2.3 |
| T-ADJ-11 | I | `ManualAdjudicate`：写两条事件，`breakdown.engine = "manual"`，无 roll | §3.2 |
| T-ADJ-12 | I | 引擎抛异常 → 无事件写入（事务回滚）、`AdjudicationFailed` 抛出 | §6 |
| T-ADJ-13 | G | 含裁定的分支导出剧本：过程事件在 GM notes 层，结果事件在正文；导出模组不含任何裁定痕迹 | §4.6 |
| T-ADJ-14 | U | entry point 注册的假引擎 `"coin"` 可被 `EngineRegistry.get` 取到并参与 `Adjudicate` | 扩展点 |
