# 09 · insight（提醒、对照与诊断）

> 包名 `fireside-insight`，模块 `fireside_insight`。依赖：`kernel` `world` `channel` `timeline`（见 `00-foundation/04-architecture.md §3`；**不依赖 `rehearsal`、`curation`、`llm`**）。守护：**INV-8**（观测不评判）、**INV-7**（派生可重算、缓存以幕为键）；间接依赖 INV-6（定稿幕不可变使观测可缓存）。

## 1. 职责与边界

**一句话**：对 facts / events / acts 这三类不可变记录做**只读查询与计数**，产出提醒（事前 / 事后）、对照（语义 diff）、五项诊断与折叠；每个输出都是幕号、条数、引用与模板化事实句——**没有任何一个字段是分数或判断**（PRD P1、§9、§17.1-7）。

| 它做 | 它不做（归谁）|
|---|---|
| 事前提醒：同场关系、悬置物件、未收线头（PRD §9.3 事前时机）| 把提醒文本附到方向上（`rehearsal.AppendDirectionHint`，由 `server` 编排）|
| 事后提醒：本幕提及的实体与久未提起的旧设定的关联 | 产生候选、判定冲突（`rehearsal` / `curation`）|
| 对照 `Compare(a, b)`：分岔点、逐幕差异条数、终态差异、独占事件、命运分岔（PRD §8.5）| cherry-pick 本身（`curation.Pick`，对照页只给线索）|
| 诊断聚合：分歧衰减、伏笔悬置、死设定、开放冲突计数、桌外信号（PRD §9.1–9.5）| 折叠以外的任何模型生成 |
| 折叠 `Fold`（P2，PRD §10.3）| 导出折叠附录（`export` 读 `FoldResult`）|
| 观测缓存（按分支 tip + 世界修订号）| 蒸馏 / 独白缓存（`memory`）|

**与 rehearsal 的关系**：`insight` 需要"本幕在场是谁、方向文本是什么、总结用到了哪些设定"，这些数据由 `rehearsal` 写入 `store`（`act_records`、`fact_references` 表）；`insight` 通过自己声明的只读端口读它们，端口由 `store` 实现——跨上下文用 id 与表，不 import 对方（04-architecture §3 注）。

**编排位置**：`server` 在 `POST /branches/{id}/acts` 之后调用 `PreActReminders`；订阅领域事件 `SummaryReady` 后调用 `PostActReminders`；`POST /reminders/{id}/use` 先调 `insight.UseReminder` 再调 `rehearsal.AppendDirectionHint`。

## 2. 领域模型

以 `00-foundation/03-domain-model.md` 为准：§8.1 Reminder（持久化）、§8.2 观测值对象（不持久化）、§11.11 对照与衰减、§11.12 悬置与死设定。本节展开实现所需的补充。

### 2.1 Reminder 的去重键

`dedup_key = (act_id, kind, sorted(fact_ids) + sorted(entity_ids) + [annotation_id])`。同幕同键只生成一次；状态 `shown → dismissed | used` 单向。

### 2.2 观测值对象（对骨架的可选补充字段）

| 值对象 | 骨架字段 | 本模块补充 | 用途 |
|---|---|---|---|
| `Comparison.exclusive_events[]` | `{branch, act_depth, event_id}` | `fact_ids[]`：出生于该幕、`provenance.source_event_ids` 含此事件的 fact | 对照页"捡回正传"需要 fact id 调用 `POST /facts/{id}/pick`（AC-FE-COMPARE-03）|
| `Comparison` | — | `note?`：如"两条线尚未各推一幕，暂无逐幕清点" | 空结果的说明句 |
| `Diagnostics.decay[]` | `per_depth_diff` | `DecayEntry{fork_act_id, fork_depth, other_branch_id, per_depth_diff}` | 每个分岔点一条 |
| `Suspension` | `{subject, introduced_depth, last_referenced_depth, suspended_for}` | `subject_kind: entity \| fact`、`label`（实体名 / 设定语句）、`introduced_act_id`、`last_referenced_act_id` | 前端定位到来源幕（AC-FE-INSIGHT-02）|
| `Diagnostics` | `decay[] suspensions[] dead_facts[] open_conflicts ooc_signals[]` | `open_conflicts: {count, conflict_ids[]}`、`ooc_unclassified: int`、`thresholds: {suspension, dead_fact}`、`tip_act_id`、`computed_at` | 未配置分类模型时桌外发言的计数；阈值回显 |

所有补充字段仍是 id、计数、幕号或引文；`INV-8` 的 schema 扫描（V-8b）对本包全部响应生效。

### 2.3 谓词分组（读 §10 受控词表）

| 组 | 谓词 | 用途 |
|---|---|---|
| `RELATION` | `hostile_to` `allied_with` `related_to` `owes` `knows` `wants` `holds` | 事前"同场关系"提醒 |
| `POSSESSION` | `owns` `holds` | 事前"悬置物件"提醒（宾语为 item 实体）|
| `SINGLE_VALUED` | `located_in` `status_is` | 命运分岔、事件边推导实体状态 |

## 3. 端口

### 3.1 依赖的端口

```python
# fireside_insight/domain/ports.py
# world
class EffectiveFactsQuery(Protocol):
    def effective(self, world_id: WorldId, channel_id: ChannelId, act_id: ActId) -> Sequence[FactView]: ...  # §11.2；FactView 含 born_act_id/provenance/structured/statement
class EntityQuery(Protocol):
    def list_for_world(self, world_id: WorldId) -> Sequence[EntityRef]: ...     # EntityRef{id, kind, name, aliases}
class WorldRevisionQuery(Protocol):
    def current(self, world_id: WorldId) -> str: ...                             # 该世界最大 fct_/trm_ id（ULID 单调）→ 缓存键成分

# timeline
class LineageProvider(Protocol):
    def lineage(self, act_id: ActId) -> Sequence[ActRef]: ...                   # ActRef{id, depth, branch_id, channel_id, status, title}
    def fork_point(self, a: ActId, b: ActId) -> ActRef | None: ...
class BranchQuery(Protocol):
    def get(self, branch_id: BranchId) -> BranchRef: ...                        # BranchRef{id, name, tip_act_id, draft_act_id, channel_id}
    def list_for_channel(self, channel_id: ChannelId) -> Sequence[BranchRef]: ...
    def canon(self, channel_id: ChannelId) -> BranchId: ...

# channel（作者视图 = 全部事件；insight 永不以某席位视角读取）
class AuthorViewEventsQuery(Protocol):
    def for_acts(self, act_ids: Sequence[ActId]) -> Sequence[EventView]: ...     # EventView{id, act_id, seq, kind, sub_channel_kind, author, text, structured}
class PermissionQuery(Protocol):
    def matrix(self, channel_id: ChannelId) -> PermissionMatrixView: ...        # 读 ooc_channel 是否开启

# 由 store 实现、数据由其他上下文写入的只读端口
class ActCastProvider(Protocol):
    def present(self, act_id: ActId) -> Sequence[SeatRef]: ...                  # SeatRef{seat_id, entity_id}；来自 rehearsal.ActRecord.present_seat_ids
class ActDirectionQuery(Protocol):
    def text(self, act_id: ActId) -> str | None: ...                            # ActRecord.direction.text（+ placeholders 目标）
class FactReferencesQuery(Protocol):
    def invoked_in(self, act_ids: Sequence[ActId]) -> Mapping[ActId, frozenset[FactId]]: ...  # rehearsal 总结的 facts_invoked 落表 fact_references
class AnnotationQuery(Protocol):
    def open_threads(self, channel_id: ChannelId) -> Sequence[AnnotationView]: ...  # curation 的 annotation_ 表
class OpenConflictsQuery(Protocol):
    def open_for_lineage(self, channel_id: ChannelId, act_ids: Sequence[ActId]) -> Sequence[ConflictId]: ...

# kernel
class MentionMatcher(Protocol):
    def find(self, text: str, lexicon: Sequence[tuple[EntityId, Sequence[str]]]) -> frozenset[EntityId]: ...  # 名与别名精确匹配（CJK 无需分词）

# 缓存与嵌入（只读）
class DerivedCache(Protocol):
    def get(self, key: str) -> bytes | None: ...
    def put(self, key: str, value: bytes) -> None: ...
class EmbeddingCacheReader(Protocol):
    def get_many(self, text_hashes: Sequence[str], model: str) -> Mapping[str, Sequence[float]]: ...  # 缺失即缺失，绝不触发新计算

# 模型相关（组装层实现；缺省 Null）
class OocClassifier(Protocol):
    def classify(self, events: Sequence[EventView]) -> Sequence[tuple[EventId, OocTag]]: ...  # OocTag ∈ {stuck, bored, confused, meta}
class ModalRewriter(Protocol):                                                                   # 仅 Fold 第三步
    def to_conditionals(self, assertions: Sequence[str], condition: str) -> Sequence[str]: ...

# 自有仓储
class ReminderRepository(Protocol):
    def list_for_act(self, act_id: ActId, timing: str | None) -> Sequence[Reminder]: ...
    def upsert_by_key(self, items: Sequence[Reminder]) -> Sequence[Reminder]: ...   # 同 dedup_key 保留已有状态
    def get(self, reminder_id: ReminderId) -> Reminder: ...
    def save(self, item: Reminder) -> None: ...
    def delete_unshown_not_in(self, act_id: ActId, timing: str, keys: Sequence[str]) -> None: ...
```

> **依赖图约束**：`insight` 不 import `fireside_llm`。`OocClassifier`（purpose `classify_ooc`，cheap 档，受限输出为枚举）与 `ModalRewriter`（purpose `fold_rewrite`）的 LLM 实现放在组装层（`fireside_server` 容器 / adapters），`insight` 自带 `NullOocClassifier`（返回空）与 `NullModalRewriter`（原样返回并标注未改写）。**`Compare` / `DecaySeries` / `Suspensions` / `DeadFacts` 的代码路径不持有任何模型相关端口**，这是 `X-LLM-Calls: 0` 的结构性保证。

### 3.2 提供的用例（`fireside_insight/application/`）

| 用例 | 签名 | 调用方 | 模型调用 |
|---|---|---|---|
| `PreActReminders` | `(act_id) -> Sequence[Reminder]` | `server`（开草稿后；`PATCH /acts/{id}` 改在场 / 方向后重算）| 0 |
| `PostActReminders` | `(act_id) -> Sequence[Reminder]` | `server`（订阅 `SummaryReady`）| 0 |
| `DismissReminder` / `UseReminder` | `(reminder_id) -> Reminder` | `POST /reminders/{id}/dismiss` · `/use` | 0 |
| `Compare` | `(channel_id, a: BranchId, b: BranchId) -> Comparison` | `GET /channels/{id}/compare` | **0（结构性保证）** |
| `Diagnostics` | `(channel_id, branch_id) -> Diagnostics` | `GET /channels/{id}/diagnostics` | 0，TRPG 且 ooc 开启时 ≤ 1 次分类调用（结果缓存）|
| `DeadFacts` | `(world_id, branch_id) -> Sequence[Suspension]` | `GET /worlds/{id}/diagnostics/dead-facts` | 0 |
| `Fold` | `(channel_id, branch_ids) -> FoldResult`（长任务）| `POST /channels/{id}/fold` | 第三步 1 批 |

领域事件：`ReminderRaised`（Pre / Post 产生新提醒时，每条一次）。

## 4. 内部结构与算法

```
fireside_insight/
├── domain/
│   ├── reminder.py        Reminder、dedup_key、templates 键
│   ├── state.py           StateKey、state_of()、object_key()、normalize_statement()
│   ├── compare.py         compare()、decay_series()（纯函数，输入为已取好的 fact/event 集合）
│   ├── references.py      references()、last_reference_depth()、dead()（纯函数）
│   ├── fold.py            align()、split_conditions()（纯函数；rewrite 经端口）
│   ├── predicates.py      RELATION / POSSESSION / SINGLE_VALUED
│   └── ports.py
├── application/
│   ├── reminders.py  compare.py  diagnostics.py  dead_facts.py  fold.py
│   ├── cache_keys.py      观测缓存键
│   └── null_adapters.py   NullOocClassifier、NullModalRewriter
└── resources/
    └── templates.zh-CN.toml   模板句（与前端术语表一致，禁用词受 V-8a 同一词表约束）
```

### 4.1 状态键（对照与衰减的比较单位，§11.11）

```python
def object_key(o) -> str:            return o.entity_id if isinstance(o, EntityRef) else "lit:" + normalize(o.literal)
def fact_key(f: FactView) -> StateKey:
    if f.structured: return ("fact", f.structured.subject, f.structured.predicate, object_key(f.structured.object), f.structured.qualifier or "")
    return ("stmt", equivalence_class(f))                       # 无结构化 → 语句等价类

def state_of(effective: Sequence[FactView], events_upto: Sequence[EventView]) -> frozenset[StateKey]:
    keys = {fact_key(f) for f in effective}
    covered = {(k[1], k[2]) for k in keys if k[0] == "fact" and k[2] in SINGLE_VALUED}
    last: dict[tuple[EntityId, str], str] = {}
    for e in events_upto:                                       # 已按 (lineage 位置, seq) 排序
        t = e.structured
        if t and t.predicate in SINGLE_VALUED and (t.subject, t.predicate) not in covered:
            last[(t.subject, t.predicate)] = object_key(t.object)
    keys |= {("evt_state", s, p, o, "") for (s, p), o in last.items()}    # fact 优先，事件边补位
    return frozenset(keys)
```

`equivalence_class(f)`：缺省 `sha1(normalize_statement(f.statement))`；若 `settings.compare.embedding_merge` 开启，则从 `EmbeddingCacheReader.get_many` 取**已缓存**的嵌入，把余弦相似度 ≥ 阈值（Q-009，缺省 0.9）的语句并入同一等价类（并查集，代表元取最小哈希）。**缓存缺失即回退到哈希，绝不发起嵌入计算**——因此 `Compare` 恒为 0 次模型调用。

### 4.2 Compare（§11.11）

```
Compare(channel, a, b):
  A, B = BranchQuery.get(a), BranchQuery.get(b);  a == b → E_VALIDATION
  tipA, tipB = A.tip_act_id, B.tip_act_id（分支无 tip → E_VALIDATION("这条线还没有定稿的幕")）
  fork = LineageProvider.fork_point(tipA, tipB)     # 同 channel 必有根 → 非 None
  LA, LB = lineage(tipA), lineage(tipB)
  events = AuthorViewEventsQuery.for_acts(LA ∪ LB)  # 一次取全，按 act 分桶
  depth range D = (depth(fork), min(depth(tipA), depth(tipB))]
  for d in D:
      xa, xb = LA[d], LB[d]                          # lineage 下标即深度（根 depth = 1）
      SA = state_of(effective(W, C, xa), events_upto(LA, xa)); SB 同理
      per_depth_diff.append({depth: d, count: |SA Δ SB|})
  # 终态差异：两 tip 的生效 fact，按 fact_key 相减，再按实体分组
  FA, FB = effective(W, C, tipA), effective(W, C, tipB)
  onlyA = {f : fact_key(f) ∉ keys(FB)}, onlyB 同理
  terminal_diffs = group_by(subject_or_mentioned_entity, onlyA, onlyB) → [{entity_id, a_facts[], b_facts[]}]
  # 独占事件：分岔后仅一侧出现的带结构化三元组的事件
  EA = {e ∈ events(LA after fork) : e.structured}, EB 同理
  exclusive = [ {branch: a, act_depth, event_id, fact_ids: facts_born_from(e)} for e ∈ EA if key(e) ∉ keys(EB) ] ∪ 对称
  # 命运分岔：status_is 在两 tip 的取值（只列不同者）
  fates = [ {entity_id, a_status, b_status} for entity ∈ characters(cast(LA) ∪ cast(LB)) if status(SA_tip) ≠ status(SB_tip) ]
  return Comparison(fork_act_id, a: BranchHead{branch_id, name, tip_act_id, depth}, b: …, per_depth_diff, terminal_diffs, exclusive_events, fates, note)
```

- `facts_born_from(e)`：在 `effective(tip)` 中查 `provenance.source_event_ids ∋ e.id` 且 `born_act_id = e.act_id` 的 fact → `fact_ids[]`（对照页"捡回正传"直接可用）。
- `key(e)` 对事件用 `(subject, predicate, object_key)`；同一件事两条线都发生（各自独立生成、措辞不同）只要三元组相同就不算独占——这正是"语义 diff 而非 text diff"的实现点。
- D 为空（一侧 tip 就是分岔点）→ `per_depth_diff = []`，`note` 说明；终态、独占、命运仍计算。
- 一次 `Compare` 的数据库读取：lineage ×2、effective ×(|D|×2 + 2)、events ×1；`effective` 结果按 act 在请求内 memo。
- 服务端为该端点设置响应头 `X-LLM-Calls`，值来自网关的请求级计数器；本用例不持有任何模型端口，因此恒为 0（AC-INS-03）。

### 4.3 DecaySeries 与 Diagnostics 聚合（§9.1）

```
Diagnostics(channel, branch B):
  tip = B.tip_act_id（无 tip → 空诊断 + note）
  L = lineage(tip)
  decay = [ DecayEntry(fork, other, compare(B, other).per_depth_diff)
            for other in BranchQuery.list_for_channel(channel) if other.id ≠ B.id and other.tip
            and fork_point(tip, other.tip) ∉ {tip, other.tip} ]            # 真分岔才算；祖先关系不算
  suspensions = Suspensions(L, threshold=settings.suspension_threshold)     # §4.4
  dead_facts  = DeadFacts(world, B, threshold=settings.dead_fact_threshold)  # §4.5
  open_conflicts = OpenConflictsQuery.open_for_lineage(channel, L) → {count, conflict_ids}
  ooc_signals, ooc_unclassified = OocSignals(channel, L)                     # §4.6
  return Diagnostics(branch_id, tip_act_id, computed_at, decay, suspensions, dead_facts, open_conflicts, ooc_signals, ooc_unclassified, thresholds)
```

`decay[i].per_depth_diff` 与 `Compare(B, other).per_depth_diff` 逐项相等（AC-INS-04）：二者共用 `compare()` 纯函数与同一缓存键。

### 4.4 悬置（§9.2 / §11.12）

```
Suspensions(L, threshold):
  lexicon = [(e.id, [e.name, *e.aliases]) for e in EntityQuery.list_for_world(W)]
  events_by_act = AuthorViewEventsQuery.for_acts(L)；facts_by_act = { f.born_act_id → f for f in effective(tip) if born ∈ L }
  for X in L (按深度):
      mentioned(X) = ∪ e.structured 的 subject/object 实体 ∪ MentionMatcher.find(e.text, lexicon) for e in events_by_act[X]
                   ∪ 同理对 facts_by_act[X] 的 statement / structured
      for E in mentioned(X): first_ref[E] = first_ref.get(E, depth(X)); last_ref[E] = depth(X)
  return [ Suspension(subject=E, subject_kind=entity, label=name, introduced_depth=first_ref[E], introduced_act_id,
                      last_referenced_depth=last_ref[E], last_referenced_act_id, suspended_for=depth(tip) - last_ref[E])
           for E in first_ref if depth(tip) - last_ref[E] ≥ threshold ]          # 按 suspended_for 降序
```

- 只扫 `text` 与 `structured`，不看 `kind`：降级摘要里出现的名字也算被提及（它确实在场景中"出现"了）。
- `MentionMatcher` 是纯字符串精确匹配（名与别名，长度 ≥ 2 的词才参与，避免单字误命中），零 LLM；缺点（同名异指）在文档中承认，由用户维护别名表缓解。
- 阈值来自 `ChannelSettings.insight.suspension_threshold`，缺省 5（Q-014）。

### 4.5 死设定（§9.5 / §11.12，D-025）

```
DeadFacts(W, B, threshold):
  L = lineage(B.tip);  F = effective(W, C, B.tip)
  candidates = { f ∈ F : f.born_act_id ∈ L }  ∪  { f ∈ F : f.born_act_id is None }     # 后者 introduced_depth = 1
  refs = FactReferencesQuery.invoked_in(L)                                             # 总结产出的 facts_invoked
  events_by_act = AuthorViewEventsQuery.for_acts(L)
  for f in candidates:
      birth = depth(f.born_act_id) if f.born_act_id else 1
      referenced_at = [ depth(X) for X in L if depth(X) > birth and
                        ( f.id ∈ refs[X] or (f.structured and cooccur(f.structured, events_by_act[X])) ) ]
      last = max(referenced_at, default=birth)
      if not referenced_at and depth(tip) - birth ≥ threshold:
          yield Suspension(subject=f.id, subject_kind=fact, label=f.statement, introduced_depth=birth, introduced_act_id=f.born_act_id,
                           last_referenced_depth=birth, last_referenced_act_id=f.born_act_id, suspended_for=depth(tip) - birth)

cooccur(t, events) = ∃ e: (t.subject ∈ mentioned(e)) ∧ (t.object 为实体 ? t.object ∈ mentioned(e) : normalize(t.object.literal) ∈ normalize(e.text))
```

- 出生于**其他分支**的 fact（如从别处 promote 而来）不在本线的死设定报告里——它在本线的"出生"时刻无法定义；`note` 中说明排除数量。
- 结果仅回答"自出生起从未在任何事件中产生后果"这一事实（PRD §9.5），`suspended_for` 是计数不是判断。

### 4.6 桌外信号（§9.4，仅 TRPG）

```
OocSignals(channel, L):
  if not PermissionQuery.matrix(channel).ooc_channel: return [], 0
  ooc = [ e for e in AuthorViewEventsQuery.for_acts(L) if e.sub_channel_kind == "ooc" and e.kind == "ooc" ]
  key(e) = f"insight:ooc:{e.id}:{classifier_version}"
  todo = [ e for e in ooc if DerivedCache.get(key(e)) is None ]
  if todo: 
     try:  for (eid, tag) in OocClassifier.classify(todo): DerivedCache.put(key, tag)     # 一批一次调用
     except ProviderUnavailable: pass                                                   # 保持 GET 可用
  signals = [ OocSignal(event_id=e.id, tag=cached_tag, quote=e.text) for e in ooc if cached ]
  return signals, len(ooc) - len(signals)
```

- 分类结果以事件 id 为键缓存（事件不可变 → 永不失效，INV-7）；因此每条桌外发言最多分类一次。
- 输出是 `tag`（枚举）+ 原文引用，不做"模组有 N 个问题"式汇总（PRD §9.4：它是"我卡住了"这个事实）。

### 4.7 事前提醒（§9.3 事前）

```
PreActReminders(act X):                                   # X 为草稿
  L = lineage(X)（含 X）;  W, C 由 X 推得
  cast = ActCastProvider.present(X) → present_entities P
  mentioned_in_direction M = MentionMatcher.find(ActDirectionQuery.text(X) or "", lexicon)
  F = effective(W, C, X)
  # (a) 同场关系：两端都是实体、谓词 ∈ RELATION、且 {subject, object} ⊆ P ∪ M 且至少一端 ∈ P
  for f in F if relation(f) and endpoints(f) ⊆ P ∪ M and endpoints(f) ∩ P:
      Reminder(kind=co_presence_relation, text=T["co_presence." + predicate](a, b, qualifier, born_where(f, L)), fact_ids=[f.id], entity_ids=endpoints)
  # (b) 悬置物件：P 中实体 owns/holds 的 item 实体，且 Suspensions(L) 中 suspended_for ≥ threshold
  for f in F if f.predicate ∈ POSSESSION and f.subject ∈ P and kind(f.object) == item and susp[f.object] ≥ threshold:
      Reminder(kind=suspended_item, text=T["suspended_item"](owner, item, born_where(item_intro), susp), fact_ids=[f.id], entity_ids=[owner, item])
  # (c) 未收线头：AnnotationQuery.open_threads(C) 且 annotation.act_id ∈ L
  for a in threads: Reminder(kind=open_thread, text=T["open_thread"](depth(a.act_id), a.text), annotation_id=a.id)
  ReminderRepository.upsert_by_key(...)；delete_unshown_not_in(X, "pre", keys)；对新增项 publish(ReminderRaised)
```

- `born_where(f, L)`："第七幕"（`kernel.text.act_no_zh(depth)`）；若 `f.born_act_id ∉ L`（世界层、生于别线）则"第七幕（{branch_name}）"；无出生幕（导入 / 手写）则"世界设定"。
- (a) 把**不在场但被方向提及**的实体也纳入配对（原型："周衡与不在场的李四有旧怨……若李四被提起"），避免只在同场时才提醒。
- 重算（改在场 / 方向）保留已 `dismissed` / `used` 的状态，只增删 `shown` 项。
- 事前提醒的全部数据在幕开始时已定（成员资格 + 方向），**不等生成**（PRD §9.3"事前那个更便宜"）。

### 4.8 事后提醒（§9.3 事后）

```
PostActReminders(act X):                                  # SummaryReady 之后
  L = lineage(X);  mentioned = ∪ mentioned(e) for e in events(X) ∪ mentioned(candidate statements)  # 候选来自 store 的候选表只读视图
  susp = Suspensions(lineage(parent(X)))                   # 到上一幕为止的悬置
  for E in mentioned if susp[E].suspended_for ≥ threshold:
      f = 与 E 相关且 born 最早 的生效 fact（subject 或 object = E）
      Reminder(kind=related_history, text=T["related_history"](E.name, born_where(f), short(f.statement), susp[E].suspended_for), fact_ids=[f.id], entity_ids=[E])
```

模板例：「本幕出现的钥匙——第三幕由兄长留下，此后八幕未被提及。」

### 4.9 观测缓存（INV-7）

| 观测 | 键 |
|---|---|
| Compare | `insight:compare:{channel}:{min(tipA,tipB)}:{max(tipA,tipB)}:{world_rev}:{settings_hash}:{algo_version}` |
| Diagnostics 的 suspensions / dead_facts | `insight:susp:{tip}:{world_rev}:{threshold}:{algo_version}` |
| OOC 分类 | `insight:ooc:{event_id}:{classifier_version}` |
| Fold | `insight:fold:{channel}:{sorted tips}:{world_rev}:{algo_version}` |

`world_rev = WorldRevisionQuery.current(W)`：世界层 fact 全局生效且可在幕外变化（手写、promote、retract），只用 tip 不足以定键；ULID 单调，取最大 id 即版本。任何缓存可清空重建（V-7a）。

### 4.10 Fold（P2，§10.3）

三步，只有第三步调用模型：

1. **对齐**：对每条分支 i 的每个深度 d 取 `state_of` 集合 `S_i,d`；以 Jaccard(`S_i,d`, `S_j,d'`) ≥ `fold.align_threshold`（缺省 0.8）为边做单链聚类，簇 = **共同节点**；同一分支同一簇取最早幕。节点 `frequency = 经过它的分支数`；`frequency = 1` 的节点即"死内容"。
2. **提取分歧条件**：对相邻节点对 (n → m) 由多条分支各自经过的下一幕：编剧写法读 `ActDirectionQuery.text(下一幕)`；TRPG 读该幕 `adjudication_result` 事件（成功 / 失败 + 技能）。**两边都是显式的，不猜**。条件原文作为边标签。
3. **降级模态**：把节点内"只在部分分支成立"的 fact 断言交给 `ModalRewriter.to_conditionals(assertions, condition)`（一批一次），得到"若……则……"句；`NullModalRewriter` 时原样输出并标 `rewritten=false`。

输出 `FoldResult { nodes: [{id, label, frequency, acts: [{branch_id, act_id}], conditionals[]}], edges: [{from, to, frequency, condition}], single_path_nodes[], incoming_edge_counts: {node_id: n} }`——最后一项对应 Alexandrian 三线索规则的**计数**（不判"少于三条即高风险"，只给数）。长任务：`POST /channels/{id}/fold → 202 {task_id}`，结果写入 `DerivedCache`；读取端点见 §6 末条。

## 5. 关键流程

### 5.1 开草稿 → 事前提醒 → 用它

```mermaid
sequenceDiagram
  autonumber
  participant UI as 舞台
  participant API as server
  participant IN as insight
  participant ST as store(只读端口)
  participant RH as rehearsal
  UI->>API: POST /branches/{b}/acts {direction, present_seat_ids}
  API->>RH: OpenAct → ActRecord
  API->>IN: PreActReminders(act)
  IN->>ST: present(act) · text(act) · effective(W,C,act) · open_threads(C)
  IN->>IN: 配对关系 / 悬置物件 / 线头 → upsert_by_key
  IN-->>API: reminders[]（ReminderRaised → SSE reminder.raised）
  API-->>UI: 201 ActDetail{reminders}
  UI->>API: POST /reminders/{r}/use
  API->>IN: UseReminder → status=used
  API->>RH: AppendDirectionHint(act, reminder.text)
  API-->>UI: ActDetail
```

### 5.2 对照（零模型调用）

```mermaid
sequenceDiagram
  autonumber
  participant UI as 对照页
  participant API as server
  participant IN as insight.Compare
  participant TL as timeline
  participant W as world
  participant CH as channel
  UI->>API: GET /channels/{c}/compare?a=&b=
  API->>IN: Compare(c, a, b)
  IN->>IN: DerivedCache.get(key) 命中则直接返回
  IN->>TL: fork_point · lineage ×2
  IN->>CH: for_acts(LA ∪ LB)
  loop depth ∈ (fork, min tip]
    IN->>W: effective(W, C, act_at_depth)
    IN->>IN: state_of → |SA Δ SB|
  end
  IN->>IN: 终态 / 独占（附 fact_ids）/ 命运 → DerivedCache.put
  IN-->>API: Comparison
  API-->>UI: 200 + X-LLM-Calls: 0
```

### 5.3 诊断聚合

```mermaid
flowchart LR
  D["Diagnostics(branch)"] --> C1[对每条其他分支<br/>compare → DecayEntry]
  D --> C2[Suspensions<br/>提及扫描]
  D --> C3[DeadFacts<br/>fact_references ∪ 主宾同现]
  D --> C4[OpenConflictsQuery]
  D --> C5{ooc_channel 开?}
  C5 -- 是 --> C6[未分类事件 → OocClassifier 一批<br/>结果按事件 id 缓存]
  C5 -- 否 --> C7[ooc_signals = []]
  C1 & C2 & C3 & C4 & C6 & C7 --> R[Diagnostics 响应<br/>只有计数 · 幕号 · 引用 · 引文]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| `a == b`、任一分支无 tip | `E_VALIDATION`，文案"这条线还没有定稿的幕" |
| 一条线是另一条的祖先（分岔点 = 某 tip）| `per_depth_diff = []` + `note`；终态 / 独占 / 命运照常 |
| 两条线深度悬殊（12 vs 3）| 只比到 `min` 深度；`note` 提示"另一条推到第 N 幕后可继续对照" |
| fact 无 `structured` 且嵌入缓存缺失 | 哈希等价类；两线独立生成的同义语句可能被计为差异——在 `Comparison.note` 说明"N 条设定按原文比较"，不补算嵌入（保证 0 调用）|
| 世界层 fact 在幕外变化（手写 / promote）| `world_rev` 变化 → 缓存键变化 → 重算；旧键留待清理任务删除 |
| 分支有草稿 | 对照与诊断**只看定稿幕**（tip），草稿内容不进观测；事前提醒相反，以草稿为 X |
| 同名异指、单字名 | 精确匹配只用长度 ≥ 2 的名 / 别名；文档提示维护别名；不做消歧模型调用 |
| 候选 / 事件提及的实体已 `archived` | 仍算引用（历史事实），但事前提醒不为 archived 实体生成 |
| `ActRecord` 缺失（整理草稿刚开）| `present()` 返回空 → 事前提醒只产生线头项；`text()` 为 None 视为空串 |
| OOC 分类器不可用（无 key / 本地离线）| 捕获 `ProviderUnavailable`，`ooc_signals` 仅含已缓存项，`ooc_unclassified` 给计数；GET 不失败 |
| 分类器返回枚举外标签 | 该条丢弃不缓存（受限输出应已阻止；双保险）|
| 极长血统（≥ 200 幕）的对照 | `effective` 按 act memo；`for_acts` 一次取全并分桶；复杂度 O(|D| × |F|)；超过 `settings.compare.max_depth_span`（缺省 300）时只比最近 300 幕并 `note` |
| Fold 的分支数 < 2 | `E_VALIDATION` |
| Fold 结果读取 | 任务资源 `GET /tasks/{id}`（`01-rest-api.md §1`）的 `result_ref` 指向 `FoldResult`，结果缓存于 `derived_cache` |
| 诊断响应被人加了汇总字段 | V-8b 扫描 `score/rating/grade/rank/quality` 直接失败；评审清单额外禁止 `verdict/judgement/health` 等近义词 |

## 7. 验收与测试

守护：**INV-8**（V-8b：本包全部响应 schema 无评分字段；模板资源受 V-8a 禁用词约束）、**INV-7**（V-7a：清空 `derived_cache` 后重算一致）。

| AC | 覆盖用例 | 测试 |
|---|---|---|
| AC-INS-01 | `PreActReminders` (a)(b) | T-INS-01 集成：在场 {周衡, 李四}，生效 `周衡 hostile_to 李四`（第 7 幕）→ 一条 `co_presence_relation`，`text` 含"第七幕"；张三 `owns` 钥匙、钥匙自第 3 幕未提、当前第 12 幕 → 一条 `suspended_item`（阈值 5）。T-INS-02：李四不在场但方向文本含"李四" → 关系提醒仍生成；方向不含则不生成 |
| AC-INS-02 | `PostActReminders` | T-INS-03：总结候选提及"钥匙"，钥匙上次提及第 3 幕 → `related_history`，`fact_ids` 指向第 3 幕出生的 fact |
| AC-INS-03 | `Compare` | T-INS-04：分岔第 8 幕，tips 12 / 11 → `fork_act_id` 正确、`per_depth_diff` 深度 9–11 三项、三块非空、`exclusive_events[].fact_ids` 对已采纳事件非空。T-INS-05：注入"调用即失败"网关替身到组装层 → `Compare` 正常返回；HTTP 层 `X-LLM-Calls: 0` |
| AC-INS-04 | `Diagnostics.decay` | T-INS-06：`decay[0].per_depth_diff == Compare(B, other).per_depth_diff`；祖先关系的分支不产生 DecayEntry |
| AC-INS-05 | `Suspensions` | T-INS-07：别名"张师傅"在第 10 幕事件文本出现 → `last_referenced_depth = 10`；阈值 5 → 3 时结果集单调变大。T-INS-08：单字别名不参与匹配 |
| AC-INS-06 | `DeadFacts` | T-INS-09：fact 出生第 5 幕，`fact_references` 无、主宾无同现，tip 第 12 幕 → `suspended_for = 7`；加入一条第 9 幕 `facts_invoked` 引用 → 不再为 dead。T-INS-10：主宾同现（无 `facts_invoked`）也算引用 |
| AC-INS-07 | `OocSignals` | T-INS-11：TRPG、3 条桌外发言、test 模型脚本返回标签 → 3 条 `OocSignal`，`tag ∈ 枚举`、`quote` 为原文；第二次调用 0 次分类（缓存）。T-INS-12：分类器抛 `ProviderUnavailable` → `ooc_unclassified = 3`，GET 200 |
| AC-INS-08 | 全部响应 | T-INS-13 schema 扫描：`Comparison` / `Diagnostics` / `Reminder` / `Suspension` / `FoldResult` 的 OpenAPI 字段名无 `score/rating/grade/rank/quality`（含嵌套）|
| AC-INS-09 | `Fold`（P2）| T-INS-14：4 条分支的夹具 → 节点频次正确、`single_path_nodes` 即频次 1 的节点、边条件来自方向文本（编剧）/ 裁定事件（TRPG）；`ModalRewriter` 仅被调用一次（批）|
| （纯函数）| `state_of` / `compare` | T-INS-P1（hypothesis）：随机 fact / event 集，`|SA Δ SB|` 对称、`SA == SB ⇒ count == 0`、加入仅一侧的三元组使 count 恰 +1 |
| （等价类）| `equivalence_class` | T-INS-15：嵌入缓存中两条相似度 0.95 的语句并为一类；缓存缺失时回退哈希且 `EmbeddingCacheReader` 之外无任何嵌入调用 |
| （去重）| `PreActReminders` 重算 | T-INS-16：dismiss 一条后改在场再重算 → 该条保持 `dismissed`，新增项 `shown`，消失项被删除 |
| （缓存）| 观测缓存 | T-INS-17：promote 一条 fact 后 `world_rev` 变化 → 同参数 `Compare` 重算；tip 不变时第二次调用命中缓存（数据库读取计数为 0）|
| （模板）| 资源 | T-INS-18：`templates.zh-CN.toml` 全部句子通过禁用词扫描；每个 `kind` 至少一个模板键 |

架构验收目标：T-INS-A1 禁止 `fireside_insight` 依赖 `fireside_rehearsal` / `fireside_curation`；允许图中明确的 `llm` 依赖（可选模型能力经端口）。现行分层测试见 `backend/tests/test_architecture.py`；T-INS-A2 专项扫描仍需补齐： `application/compare.py`、`dead_facts.py`、`reminders.py` 不引用 `OocClassifier` / `ModalRewriter` 类型。
