# 05 · channel（剧本 / 牌局 · 权限矩阵 · 席位 · 子 channel · 事件）

| | |
|---|---|
| **包名** | `fireside-channel` / `fireside_channel` |
| **允许依赖** | `fireside_kernel` |
| **守护的不变式** | INV-1（受众写入时快照）、INV-3（模式只在预设表）、INV-6（定稿后事件不可变，store 触发器兜底）、INV-10（事件永远带着自己的 sub_channel_id） |
| **相关决策** | D-006 D-007 D-010（矩阵字段是导演 / 旁白职能的开关）D-013 D-019 |
| **相关待决** | Q-002 Q-003 Q-018 |

## 1. 职责与边界

channel 是 PRD §6.1 里"一个 channel 实例承载三样东西"的实现：**公屏（append-only 事件流）、席位集、编排策略 + 权限矩阵**。它决定"谁在场、谁能写到哪、谁能看到什么"，并在**写入那一刻**把答案固化到每条事件上。

| 做 | 不做 |
|---|---|
| Channel / PermissionMatrix / ChannelSettings / Seat / SubChannel / Event 的生命周期与规则 | 不推演：回合调度、Agent 调用在 `rehearsal`；channel 只提供 `AppendEvent` 等原语 |
| 事件写入：幕内全序 `seq`、受众快照、kind × scope × author × 矩阵四重校验 | 不知道幕的结构与血统：`act_id` 是不透明 id，血统由调用方（server / memory）先向 timeline 取好再传进来 |
| 子 channel 的开辟 / 申请 / 关闭 / 降级摘要 | 不存在场名单：`present_seat_ids` 属于 `rehearsal.ActRecord`，通过 `ActCastProvider` 端口读取 |
| 可见事件查询（`visible_events` / 作者视图 / 按幕分组的稿纸） | 不做蒸馏 / 独白：那是 `memory`；channel 保证交给它的事件流已经按成员资格过滤且每条带 `sub_channel_id` |
| 席位的占据者切换（人 ↔ Agent ↔ 空席） | 不做鉴权：谁能以哪个席位读是 `access` 的事；channel 只回答"这个席位看得见什么" |

## 2. 领域模型

实体以 `00-foundation/03-domain-model.md §4` 为准。以下是本模块的展开与补充。

### 2.1 PermissionMatrix：预设表、派生 preset、蕴含约束

```python
# fireside_channel/domain/permissions/presets.py —— INV-3：Preset 字面量只允许出现在此文件与 server DTO
Preset = Literal["screenwriter", "trpg", "custom"]

PRESETS: dict[str, PermissionMatrix] = {
  "screenwriter": PermissionMatrix(preset="screenwriter", director_channel=True,  narrator=True, adjudication=False,
                                   ooc_channel=False, private_channel=True, direction_kind="destination",
                                   agent_persona_kind="character", driver_label="导演"),
  "trpg":         PermissionMatrix(preset="trpg",         director_channel=False, narrator=True, adjudication=True,
                                   ooc_channel=True,  private_channel=True, direction_kind="obstacle",
                                   agent_persona_kind="player",    driver_label="GM"),
}
BEHAVIOUR_FIELDS = ("director_channel", "narrator", "adjudication", "ooc_channel", "private_channel",
                    "direction_kind", "agent_persona_kind")           # driver_label 不参与比对

def derive_preset(m) -> Preset:  # 字段完全等于某预设 → 该预设，否则 custom
def validate(m) -> None:
    if m.preset != "custom" and any(getattr(m, f) != getattr(PRESETS[m.preset], f) for f in BEHAVIOUR_FIELDS):
        raise E_PERMISSION_MATRIX("字段与预设不一致；改动机关请以 custom 保存")
    if m.direction_kind == "obstacle" and m.director_channel:
        raise E_PERMISSION_MATRIX("给障碍的写法不能开幕前指令")          # 架构层禁 railroad（PRD §8.2 规则二）
```

其余所有包**只读字段**（`if matrix.director_channel:`），从不读 `preset`。TRPG 的"幕前指令关死、旁白必开、裁定必开"由 `PRESETS["trpg"]` 与 `validate` 的相等性检查共同保证；一个"编剧但开裁定"的矩阵合法且 `preset = custom`（V-3b 用它证明系统不依赖枚举）。

### 2.2 ChannelSettings

| 字段 | 缺省 | 说明 |
|---|---|---|
| `tier_overrides` | `{}` | purpose → tier，覆盖全局路由（`llm` 读） |
| `parallel_limit` | null（用 `policy.parallel_limit`） | timeline 的 `ParallelLimitPolicy` 读 |
| `rounds_default` | 2 | rehearsal 的 ActPlan 缺省轮数 |
| `quote_before_run` | null（用 policy） | |
| `cue_level_default` | `none` | 新开私聊的 `cue_level` 缺省（Q-002） |

### 2.3 Seat：`role` 字段与占据者

```
Seat { id, channel_id, role: character | driver, entity_id: EntityId | None, occupant, order, created_at }
```

| 规则 | 说明 |
|---|---|
| 每个 channel **恰有一个** `role = driver` 的席位，`entity_id = null`，`order = 0`，建 channel 时自动创建，不可删除（D-019） |
| `role = character ⇒ entity_id ≠ null`，且 `EntityProbe.is_active_character(world, entity)`；同一 channel 内一个角色至多一个席位 |
| 占据者三态：`AgentOccupant` / `HumanOccupant(principal_id)` / `Vacant`；驱动席不能为 `Vacant` |
| `AgentOccupant.persona_kind` 缺省继承 `matrix.agent_persona_kind`；`player_persona` 只在 `persona_kind = player` 时有意义 |
| 换占据者不改任何历史事件——事件的 `author` 是 `seat_id`，不是占据者（P3：席位等价） |

### 2.4 SubChannel：四种 kind 的规则表

| kind | 需矩阵字段 | 成员 | 谁开 | 允许的事件 kind（作者） | 关闭时降级摘要 |
|---|---|---|---|---|---|
| `private` | `private_channel` | ≥ 2 个 character 席位，且 ⊆ 本幕在场；不含驱动席 | 驱动席；Agent 只能申请 | `speech` `action`（成员席位）、`narration`（驱动席）、`system` | **是** |
| `director` | `director_channel` | 恰为 `[驱动席, 目标席位]`，目标 ∈ 在场；同一幕每个目标至多一个 open | 驱动席（rehearsal 的导演职能在幕前自动开） | `direction_note`（驱动席）、`system` | 否——不留任何痕迹 |
| `adjudication` | `adjudication` | 恰为 `[驱动席]`；同一幕至多一个 open | 驱动席 / rehearsal 裁定职能 | `adjudication_process`（system）、`narration`（驱动席，GM 说明） | 否——结果已作为 `adjudication_result` 公开 |
| `ooc` | `ooc_channel` | 本 channel 全部 `occupant ≠ Vacant` 的 character 席位（不论是否在场，Q-018）；同一幕至多一个 open | 驱动席 | `ooc`（成员席位）、`system` | 否——桌外是元层，戏内无痕 |

### 2.5 Event：kind × scope × author 合法组合

| kind | scope | author | 附加校验 |
|---|---|---|---|
| `narration` | main / private / adjudication | driver 或 system | main 上的驱动席旁白需 `matrix.narrator` |
| `speech` `action` | main | character 席位 ∈ 在场 | |
| `speech` `action` | private | character 席位 ∈ 成员 | |
| `direction_note` | director | driver | 需 `matrix.director_channel` |
| `degraded_summary` | main | system | 只由 `CloseSubChannel` 产生 |
| `adjudication_process` | adjudication | system | 需 `matrix.adjudication` |
| `adjudication_result` | main | system | 需 `matrix.adjudication` |
| `ooc` | ooc | character 席位 ∈ 成员 | 需 `matrix.ooc_channel` |
| `system` | 任意 | system | |
| `request` | main（受众覆盖） | character 席位 ∈ 在场 | 见 §2.6 |
| `inner_monologue` | main / private（受众覆盖） | character 席位（自己） | 角色的内心独白（`20-agents.md §5`）；受众只有作者席位 |

`author` 是标签联合：`SeatAuthor(seat_id)`（character 席位）/ `DriverAuthor`（内部解析为驱动席 id，对外仍序列化为 `{role: driver}`）/ `SystemAuthor`。`content.structured` 只校验形状（subject / object 为 `ent_` id 或 literal，predicate 非空）；谓词是否在词表由 `rehearsal` / `curation` 用 world 的注册表校验（channel 不依赖 world）。

### 2.6 受众快照规则（INV-1 的核心）

```
audience(act, sub_channel, kind, cast) =
    {author_seat}                              若 kind = inner_monologue  # 念头只有自己听得见（驱动席也不在内；作者视图另算）
    {driver_seat}                              若 kind = request          # 申请只有驱动席看得见
    set(sub_channel.member_seat_ids)           若 sub_channel ≠ null
    set(cast.present_seat_ids) ∪ {driver_seat} 否则（主公屏）
```

结果写入 `event.audience_seat_ids`，**永不更新**（D-006）。推论：驱动席作为席位的 `visible_events` = 主公屏 + 幕前指令 + 裁定 + 申请，**不含**私聊与桌外；驱动席的"全知"来自作者视图（PRD §6.3），不是来自受众。由 Agent 占据的驱动席在 rehearsal 里以作者视图 hydrate——这是它与角色席位唯一的非对称。

### 2.7 降级摘要（D-013）

```
TEMPLATE       = "〔{names}在{place}{phrase}{cue}〕"        # names 以"与"连接；cue 为空或"，{cue_word}"
ACTION_PHRASES = ("低声交谈了片刻", "短暂交谈了几句", "交换了什么东西", "起了一阵争执",
                  "一同离开了片刻", "默默对视", "递了张纸条", "低声笑了几声")        # 可配置，Q-002
CUE_WORDS      = ("神色紧张", "面带笑意", "面色凝重", "若无其事")
```

生成算法见 §4.6。要点：文本的每个槽位都来自**封闭集合**——名字来自实体、地点来自 `place_hint` / 场次页头、短语与神态词来自枚举；分类器只返回**枚举下标**。私聊内容没有任何路径流进这句话。

## 3. 端口

### 3.1 依赖

```python
class ChannelRepository(Protocol):
    def get(self, channel_id: ChannelId) -> Channel | None: ...
    def add(self, c: Channel) -> None: ...
    def save(self, c: Channel) -> None: ...
    def list(self, *, world_id: WorldId | None) -> Sequence[Channel]: ...
    def has_channels(self, world_id: WorldId) -> bool: ...                 # 兼作 world.WorldReferences

class SeatRepository(Protocol):
    def get(self, seat_id: SeatId) -> Seat | None: ...
    def add(self, s: Seat) -> None: ...
    def save(self, s: Seat) -> None: ...
    def delete(self, seat_id: SeatId) -> None: ...
    def by_channel(self, channel_id: ChannelId) -> Sequence[Seat]: ...
    def driver_seat(self, channel_id: ChannelId) -> Seat: ...
    def usage_count(self, seat_id: SeatId) -> int: ...                     # 作者事件数 + 出现在受众快照的次数

class SubChannelRepository(Protocol):
    def get(self, sub_id: SubChannelId) -> SubChannel | None: ...
    def add(self, s: SubChannel) -> None: ...
    def save(self, s: SubChannel) -> None: ...
    def by_act(self, act_id: ActId, *, status: Literal["open", "closed"] | None) -> Sequence[SubChannel]: ...
    def delete_by_act(self, act_id: ActId) -> None: ...

class EventRepository(Protocol):
    def next_seq(self, act_id: ActId) -> int: ...                          # 事务内 MAX(seq)+1（§4.3）
    def add(self, e: Event) -> None: ...                                   # 同时写 event_audience
    def by_acts(self, act_ids: Sequence[ActId]) -> Sequence[Event]: ...   # 作者视图，按 (位置, seq)
    def visible(self, seat_id: SeatId, act_ids: Sequence[ActId], upto_seq: int | None) -> Sequence[Event]: ...
    def by_sub_channel(self, sub_id: SubChannelId) -> Sequence[Event]: ...
    def delete_from_seq(self, act_id: ActId, from_seq: int) -> Sequence[EventId]: ...   # 返回被删 id
    def delete_by_act(self, act_id: ActId) -> None: ...

class ActionClassifier(Protocol):          # llm 实现（cheap tier，受限输出 = 下标枚举）
    def classify(self, transcript: Sequence[str], choices: Sequence[str]) -> int | None: ...

class ActCastProvider(Protocol):           # rehearsal.ActRecord + timeline.Act 满足；组装时注入
    def cast(self, act_id: ActId) -> ActCast: ...   # ActCast{present_seat_ids: frozenset[SeatId], is_draft: bool, scene_place: str | None}

class EntityProbe(Protocol):               # world 满足
    def is_active_character(self, world_id: WorldId, entity_id: EntityId) -> bool: ...
    def display_name(self, entity_id: EntityId) -> str: ...
```

另需 `Clock`、`EventBus`、`fireside_kernel.ids`。

### 3.2 提供

| 用例 | 签名（简） | 发布 | 端点 |
|---|---|---|---|
| `CreateChannel` | `(world_id, title, matrix \| preset, seats: [(entity_id, occupant)], settings?, owner_principal) → Channel`；建驱动席（`Human(owner)`）与角色席位 | — | `POST /channels`（组合层随后调 `timeline.EnsureTimeline`） |
| `UpdateChannel` / `ArchiveChannel` | 标题、状态 | — | `PATCH` / `DELETE /channels/{id}` |
| `UpdatePermissions` | `(channel_id, matrix)`；`validate`；草稿幕有 open 的、新矩阵不允许的子 channel ⇒ `E_PERMISSION_MATRIX` | — | `PUT /channels/{id}/permissions`（server 先查 `rehearsal` 无活动 run，否则 `E_RUN_ACTIVE`） |
| `UpdateSettings` | | — | `PUT /channels/{id}/settings` |
| `AddSeat` / `DeleteSeat` | `DeleteSeat`：`usage_count > 0 ⇒ E_SEAT_IN_USE`；驱动席不可删 | — | `POST /channels/{id}/seats`、`DELETE /seats/{id}` |
| `ChangeOccupant` | `(seat_id, occupant)` | `SeatChanged` | `PATCH /seats/{id}` |
| `AppendEvent` | `(act_id, sub_channel_id?, kind, author, content, run_id?) → Event` | `EventAppended` | `POST /acts/{id}/narration`、`POST /sub-channels/{id}/messages`、rehearsal 内部 |
| `OpenSubChannel` | `(act_id, kind, member_seat_ids, cue_level?, place_hint?, opened_by=driver) → SubChannel` | `SubChannelOpened` | `POST /acts/{id}/sub-channels`、rehearsal 内部 |
| `RequestSubChannel` | `(act_id, requester_seat, kind, with_seat_ids) → Event(kind=request)` | `EventAppended` | rehearsal 内部（Agent `TurnOutput.request_sub_channel`）；`POST /acts/{id}/requests`（人类席位 / 客人在角色视图下申请） |
| `CloseSubChannel` | `(sub_id, action_phrase?, cue?) → (SubChannel, Event \| None)` | `SubChannelClosed` (+`EventAppended`) | `POST /sub-channels/{id}/close` |
| `CloseAllOpenSubChannels` | `(act_id)`；供 `rehearsal.CommitAct` | 同上 ×n | — |
| `TruncateDraftEvents` | `(act_id, from_seq) → deleted ids`；供 run 回滚 | — | — |
| `PurgeDraft` | `(act_id)`：删全部事件与子 channel；供 redo / discard | — | — |
| `VisibleEventsQuery` | `(seat_id, act_ids, upto_seq?) → Sequence[Event]` | — | 供 memory；`as_seat` 读接口 |
| `AuthorViewEventsQuery` | `(act_ids) → Sequence[Event]` | — | 供 export / insight / world.EventsForGraphQuery |
| `ScreenQuery` | `(act_ids, as_seat?) → [(act_id, events)]` | — | `GET /channels/{id}/screen`（server 先由 branch 取血统区间） |
| `SubChannelQuery` | `(sub_id, as_seat?) → SubChannel + events`；`as_seat ∉ 成员 ⇒ E_VISIBILITY_DENIED` | — | `GET /sub-channels/{id}` |
| `RequestsQuery` | `(act_id) → Event(kind=request)[]` | — | `GET /acts/{id}/requests` |
| `SeatsQuery` / `ChannelSummaryQuery` | | — | `GET /channels/{id}/seats`、`GET /channels` |

## 4. 内部结构与算法

```
fireside_channel/
├── domain/
│   ├── channel.py            Channel, ChannelSettings, ChannelStatus
│   ├── permissions/
│   │   ├── matrix.py         PermissionMatrix（frozen dataclass）
│   │   └── presets.py        PRESETS, derive_preset, validate      ← Preset 字面量唯一出处
│   ├── seat.py               Seat, SeatRole, AgentOccupant, HumanOccupant, Vacant, PlayerPersona
│   ├── sub_channel.py        SubChannel, SubChannelKind, 成员规则 rules_for(kind)
│   ├── event.py              Event, EventKind, Author 联合, Content, 合法组合表 ALLOWED
│   ├── audience.py           audience(...)（§2.6 纯函数）
│   ├── degraded_summary.py   ACTION_PHRASES, CUE_WORDS, render(names, place, phrase_idx, cue_idx)
│   ├── events.py             EventAppended, SubChannelOpened, SubChannelClosed, SeatChanged
│   └── ports.py
└── application/
    ├── channels.py           CreateChannel / UpdateChannel / UpdatePermissions / UpdateSettings / ArchiveChannel
    ├── seats.py              AddSeat / DeleteSeat / ChangeOccupant / SeatsQuery
    ├── events.py             AppendEvent / TruncateDraftEvents / PurgeDraft
    ├── sub_channels.py       OpenSubChannel / RequestSubChannel / CloseSubChannel / CloseAllOpenSubChannels
    └── queries.py            VisibleEventsQuery / AuthorViewEventsQuery / ScreenQuery / SubChannelQuery / RequestsQuery
```

### 4.1 建 channel

```
CreateChannel(world_id, title, matrix_or_preset, seats, settings, owner):
  matrix = PRESETS[preset] 若给的是预设名，否则 validate(matrix) 后按 derive_preset 归一
  c = Channel(id=new_id("chn"), world_id, title, permissions=matrix, status=active, settings=settings or 缺省)
  add(c)
  add(Seat(role=driver, entity_id=None, occupant=Human(owner), order=0))
  for i, (entity_id, occupant) in enumerate(seats, start=1):
      is_active_character(world_id, entity_id) else E_VALIDATION({entity_id})
      去重：同一 entity 出现两次 ⇒ E_VALIDATION
      add(Seat(role=character, entity_id, occupant or Agent(persona_kind=matrix.agent_persona_kind), order=i))
```

`EnsureTimeline` 不在这里调用——组合层（server 的 `CreateChannelFlow`）在同一写事务（`transaction_scope()`）内接着调它，保持 channel 对 timeline 零依赖。

### 4.2 改矩阵

```
UpdatePermissions(channel_id, matrix):
  validate(matrix); matrix = replace(matrix, preset=derive_preset(matrix))
  offending = [s for act in 草稿幕 for s in by_act(act, open) if not allows(matrix, s.kind)]
      # 草稿幕清单由 server 传入（channel 不知道哪些幕是草稿）；无草稿则跳过
  if offending: E_PERMISSION_MATRIX {open_sub_channels: ids}
  c.permissions = matrix; save(c)
```

`allows(matrix, kind)`：`private → private_channel`，`director → director_channel`，`adjudication → adjudication`，`ooc → ooc_channel`。

### 4.3 写事件（`AppendEvent`）

```
AppendEvent(act_id, sub_channel_id, kind, author, content, run_id):
  cast = ActCastProvider.cast(act_id); if not cast.is_draft: E_ACT_NOT_DRAFT
  c = channel of act (via sub or 调用方传入 channel_id)；matrix = c.permissions
  sub = get(sub_channel_id) if sub_channel_id else None
  if sub and sub.status != open: E_VALIDATION("子 channel 已关闭")
  scope = sub.kind if sub else "main"
  (kind, scope, author.kind) ∈ ALLOWED else E_VALIDATION            # §2.5 表
  矩阵门：narration@main by driver 需 narrator；direction_note 需 director_channel；
          adjudication_* 需 adjudication；ooc 需 ooc_channel   → 否则 E_PERMISSION_MATRIX
  作者归属：SeatAuthor 在 main 必须 ∈ cast.present_seat_ids；在 sub 必须 ∈ sub.member_seat_ids → 否则 E_VALIDATION
  seq = next_seq(act_id)                                            # 事务内，D-007
  aud = audience(act, sub, kind, cast)                              # §2.6，含 request 例外
  e = Event(id=new_id("evt"), channel_id, sub_channel_id, act_id, seq, kind, author, content,
            audience_seat_ids=sorted(aud), run_id, created_at=now)
  add(e); publish EventAppended(e)
```

`next_seq` 是 `SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE act_id = ?`，运行在 `BEGIN IMMEDIATE` 事务内；`(act_id, seq)` 唯一索引兜底。子 channel 幕内串行（PRD §6.4）意味着不存在两个 run 同时向同一幕写；D-009 的分支级并发写的是不同草稿幕，互不相干。

### 4.4 开辟与申请

```
OpenSubChannel(act_id, kind, members, cue_level, place_hint, opened_by):
  cast = cast(act_id); is_draft else E_ACT_NOT_DRAFT
  allows(matrix, kind) else E_PERMISSION_MATRIX
  driver = driver_seat(channel)
  match kind:
    private:      members = 去重(members)；len ≥ 2；全部 role=character；⊆ cast.present_seat_ids；driver ∉ members
    director:     members == {driver, target}；target role=character ∈ present；本幕无 open 的同 target director
    adjudication: members == {driver}；本幕无 open 的 adjudication
    ooc:          members := 全部 occupant ≠ Vacant 的 character 席位（忽略入参或要求相等）；本幕无 open 的 ooc
  s = SubChannel(id=new_id("sub"), channel_id, act_id, kind, member_seat_ids=members, status=open,
                 opened_by, cue_level=cue_level or settings.cue_level_default, place_hint)
  add(s); publish SubChannelOpened(s)

RequestSubChannel(act_id, requester, kind, with_seat_ids):
  allows(matrix, kind) else E_PERMISSION_MATRIX（rehearsal 捕获后忽略该申请）
  text = f"{name(requester)}想与{'、'.join(name(s) for s in with_seat_ids)}私下说几句"
  return AppendEvent(act_id, None, kind="request", author=SeatAuthor(requester),
                     content={text, structured=None}, run_id)      # audience 自动 = {driver}
```

驱动席在界面"同意"= 调 `OpenSubChannel(..., opened_by=agent_request)`；申请事件本身留在幕内（作者视图可见、导出忽略 `request` kind）。

### 4.5 关闭与降级摘要

```
CloseSubChannel(sub_id, action_phrase?, cue?):
  s = get(sub_id); s.status == open else E_VALIDATION
  cast = cast(s.act_id); is_draft else E_ACT_NOT_DRAFT
  events = by_sub_channel(s.id)
  summary = None
  if s.kind == "private" and events:                                  # 只有私聊、且真的说了话才留痕
      names  = [display_name(seat.entity_id) for seat in members if seat.role == character]
      place  = s.place_hint or cast.scene_place or "一旁"
      p_idx  = index_of(action_phrase) if action_phrase in ACTION_PHRASES
               else safe(classifier.classify([e.content.text for e in events], ACTION_PHRASES))
      c_idx  = None
      if s.cue_level == "observable_cue":
          c_idx = index_of(cue) if cue in CUE_WORDS else safe(classifier.classify(transcript, CUE_WORDS))
      text   = render(names, place, p_idx, c_idx)                     # "〔王五与周衡在柜台后低声交谈了片刻〕"
      summary = AppendEvent(s.act_id, None, kind="degraded_summary", author=SystemAuthor, content={text})
  s.status = closed; s.summary_event_id = summary.id if summary else None; save(s)
  publish SubChannelClosed(s, summary)

safe(idx): idx if idx is int and 0 ≤ idx < len(choices) else 0      # 分类失败 / 越界 / 提供方不可用 → 缺省短语，绝不阻塞
```

**结构性保证（AC-CHN-06）**：`render` 的四个槽位分别来自实体名、`place_hint` / 场次页头、`ACTION_PHRASES[p_idx]`、`CUE_WORDS[c_idx]`；`classify` 的返回值经 `safe` 只能是下标。因此私聊事件的任何字符串都**没有类型路径**进入摘要——不需要事后过滤。驱动席手选短语时零模型调用；自动分类只泄漏 ≤ log2(8×4) = 5 bit 的"动作类别"信息，这是 PRD §6.4 明示接受的"事件外泄"。`CloseAllOpenSubChannels(act)` 对每个 open 子 channel 调用本流程，`safe` 保证提供方离线时定稿仍可完成。

### 4.6 回滚与清空

```
TruncateDraftEvents(act_id, from_seq):
  is_draft else E_ACT_NOT_DRAFT
  deleted = delete_from_seq(act_id, from_seq)
  for s in by_act(act_id, closed) if s.summary_event_id in deleted:    # 摘要被回滚 → 子 channel 回到 open
      s.status = open; s.summary_event_id = None; save(s)
  return deleted

PurgeDraft(act_id):  is_draft else E_ACT_NOT_DRAFT; delete_by_act(events); delete_by_act(sub_channels)
```

回滚后 `seq` 会被复用（新事件 id 不同）。SSE 消费者在 `run.failed` / `run.cancelled` / `act.discarded` 后必须重拉稿纸而不是增量补丁（`02-sse-events.md` 的幂等规则以 id 去重，seq 复用不会造成重复但会造成错序）。

### 4.7 可见性查询（§11.4）

```
VisibleEventsQuery(seat_id, act_ids, upto_seq):
  events = repo.visible(seat_id, act_ids, upto_seq)
     # WHERE e.act_id IN act_ids AND EXISTS(event_audience ea WHERE ea.event_id=e.id AND ea.seat_id=:seat)
     #   AND (e.act_id <> :last_act OR :upto IS NULL OR e.seq <= :upto)
     # ORDER BY position(e.act_id in act_ids), e.seq
AuthorViewEventsQuery(act_ids):  repo.by_acts(act_ids)                 # 全部，含 request
ScreenQuery(act_ids, as_seat):   源 = visible(...) if as_seat else by_acts(...)；按 act_id 分组保持顺序
SubChannelQuery(sub_id, as_seat): s = get(sub_id); if as_seat and as_seat ∉ s.member_seat_ids: E_VISIBILITY_DENIED
```

INV-10 的落点：每条事件都带 `sub_channel_id` 回到调用方，`VisibleEventsQuery` 不合并、不擦除；`memory` 据此切段（同一 `(act_id, sub_channel_id)` 一段）。作者视图是"UI 层的一次 join"，channel 不给任何 Agent 提供它——`rehearsal` 对 Agent 驱动席使用作者视图是显式、有记录的例外（§2.6）。

## 5. 关键流程

### 5.1 一条台词落到稿纸

```mermaid
sequenceDiagram
  autonumber
  participant RH as rehearsal
  participant AE as channel.AppendEvent
  participant CP as ActCastProvider
  participant ER as EventRepository
  participant B as EventBus
  RH->>AE: (act, sub=null, speech, SeatAuthor(张三), content, run_id)
  AE->>CP: cast(act) → present={张三,王五,周衡}, is_draft
  AE->>AE: ALLOWED 校验 · 矩阵门 · 张三 ∈ present
  AE->>ER: next_seq(act) → 7
  AE->>AE: audience = present ∪ {驱动席}
  AE->>ER: add(Event seq=7, audience=[张三,王五,周衡,驱动席])
  AE->>B: EventAppended
  B-->>RH: → SSE event.appended（订阅者 as_seat ∈ audience 才推）
```

### 5.2 私聊：开辟 → 说话 → 关闭 → 舞台提示

```mermaid
sequenceDiagram
  autonumber
  participant UI as 舞台(作者视图)
  participant SC as channel.sub_channels
  participant AE as AppendEvent
  participant CL as ActionClassifier(llm cheap)
  UI->>SC: OpenSubChannel(act, private, [王五,周衡], cue_level=none, place_hint="柜台后")
  SC-->>UI: SubChannel(open) · SSE subchannel.opened（成员/作者）
  UI->>AE: 王五 speech（scope=private）→ audience=[王五,周衡]
  UI->>AE: 周衡 speech → audience=[王五,周衡]
  UI->>SC: CloseSubChannel(sub)
  SC->>CL: classify(transcript, ACTION_PHRASES) → 0
  SC->>AE: degraded_summary "〔王五与周衡在柜台后低声交谈了片刻〕" → audience=present ∪ {驱动席}
  SC-->>UI: SSE subchannel.closed + event.appended（张三的角色视图只收到这一条）
```

### 5.3 换人

```mermaid
flowchart LR
  A[PATCH /seats/{id} occupant=Human] --> B{role=driver 且 Vacant?}
  B -- 是 --> E[E_VALIDATION]
  B -- 否 --> C[seat.occupant = 新值]
  C --> D[SeatChanged → SSE seat.changed]
  C -.历史事件 author=seat_id 不变.-> F[(events)]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 向已定稿的幕写事件 / 开子 channel / 截断 | `E_ACT_NOT_DRAFT`；store 触发器兜底（AC-CHN-08） |
| 作者席位不在场（主公屏）或非成员（子 channel） | `E_VALIDATION`，详情给出席位与在场名单 |
| 矩阵不允许的 kind / 子 channel | `E_PERMISSION_MATRIX`；Agent 的申请被 rehearsal 静默丢弃并记日志 |
| 关闭一个没有任何事件的私聊 | 关闭，不投递摘要（没发生的事不留痕） |
| 关闭时分类器不可用 / 返回越界 | `safe` 取缺省短语；不报错、不阻塞定稿 |
| `cue_level = observable_cue` 但未给 cue 且分类失败 | 取 `CUE_WORDS[0]`；或按配置 `cue_on_failure = omit` 省略神态词 |
| 私聊成员包含驱动席 | `E_VALIDATION`（驱动席用作者视图，不是戏内成员） |
| 私聊成员中有 `Vacant` 席位 | 允许开辟（角色在场但无人演，由 rehearsal 决定是否跳过其回合） |
| 删除有历史的席位 | `E_SEAT_IN_USE`；替代做法：把它从后续幕的在场名单移除或改为 `Vacant` |
| 同一角色再加席位 | `E_VALIDATION` |
| 归档实体加席位 | `E_VALIDATION`（`EntityProbe` 为 False） |
| 切矩阵到 TRPG 时草稿幕有 open 的 director 子 channel | `E_PERMISSION_MATRIX {open_sub_channels}`；界面提示先关闭 |
| `as_seat` 非成员读子 channel | `E_VISIBILITY_DENIED`；主公屏上的降级摘要照常可读 |
| 回滚删掉了摘要事件 | 对应子 channel 回到 `open`，可再次关闭 |
| 两地同时发生（真正并行子 channel） | 不支持；`seq` 在事务内分配使未来换 tick 引擎时接口不变（Q-003） |
| 主公屏事件在场名单为空（驱动席独白幕） | 受众 = `{驱动席}`，仍非空（AC-STO-03） |

## 7. 验收与测试

对应验收：**AC-CHN-01 … AC-CHN-09**。守护不变式：INV-1（V-1a/V-1b/V-1c）、INV-3（V-3a/V-3b）、INV-6（V-6a）、INV-10（V-10a 的前提）。

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-CHN-01 | U | `validate`：trpg 开 director ⇒ 错；screenwriter 关 narrator ⇒ 合法且 `derive_preset = custom`；obstacle + director ⇒ 错；custom 任意合法组合通过 | AC-CHN-01 |
| T-CHN-02 | A | AST 扫描：`"screenwriter" / "trpg"` 字面量与 `Preset` 类型只出现在 `permissions/presets.py` 与 server DTO | INV-3 / V-3a |
| T-CHN-03 | U | `audience`：主公屏 = 在场 ∪ 驱动席；私聊 = 成员；request = {驱动席}；在场为空 = {驱动席} | AC-CHN-02 |
| T-CHN-04 | I | 同幕交替写主公屏 / 私聊 / 幕前指令 20 条：`seq` 严格递增无洞无重复；`(act_id, seq)` 唯一索引存在 | AC-CHN-03 |
| T-CHN-05 | P | 随机受众快照下 `visible(seat)` ⊆ 受众含 seat 的事件；`by_acts` = 全集；`upto_seq` 只截当前幕 | AC-CHN-04 |
| T-CHN-06 | I | Agent 申请 → `request` 事件受众仅驱动席；非驱动席 `visible` 不含它；`OpenSubChannel` 不能以 `opened_by = agent_request` 被 Agent 直接调用（用例签名只暴露给驱动席路径） | AC-CHN-05 |
| T-CHN-07 | P | 随机私聊文本（含 ≥ 6 字随机片段）关闭后：摘要 ∈ 模板 × 词表 × 名字 × 地点的笛卡尔积；与任一私聊事件无共同 6-gram（名字与地点 token 除外）；受众 = 在场 ∪ 驱动席；零事件私聊不投递 | AC-CHN-06 |
| T-CHN-08 | U | 分类器返回 None / -1 / 99 / 抛异常 ⇒ 取下标 0；驱动席手选短语 ⇒ 分类器 0 次调用 | AC-CHN-06 |
| T-CHN-09 | I | 席位 Agent → Human → Vacant：历史事件 `author` 与 `audience` 不变；`SeatChanged` 发布；驱动席设 Vacant 报错 | AC-CHN-07 |
| T-CHN-10 | D | 定稿幕 UPDATE / DELETE `events` / `event_audience` 被 RAISE；草稿幕允许 | AC-CHN-08 |
| T-CHN-11 | I | `CreateChannel` 建出唯一驱动席（`entity_id = null`、`Human(owner)`）；重复实体 / 归档实体报错 | AC-CHN-09 |
| T-CHN-12 | U | `ALLOWED` 表全覆盖：每个 kind 一正一反（如 `direction_note@main` 拒绝、`ooc@main` 拒绝、`speech` 非在场拒绝） | §2.5 |
| T-CHN-13 | I | `UpdatePermissions` 切 TRPG 时有 open director ⇒ `E_PERMISSION_MATRIX` 且矩阵未变 | AC-CHN-01 |
| T-CHN-14 | I | `TruncateDraftEvents` 删掉摘要事件后子 channel 回到 open；`PurgeDraft` 清空事件与子 channel | AC-REH-04 / 13 依赖 |
| T-CHN-15 | I | `SubChannelQuery(as_seat=非成员)` ⇒ `E_VISIBILITY_DENIED`；成员与无 `as_seat` 可读 | AC-ACC-02 依赖 |
| T-CHN-16 | S | 降级摘要模板与词表不含 `06-glossary.md §7` 禁用词 | INV-8 |
