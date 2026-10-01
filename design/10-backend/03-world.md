# 03 · world（世界 · 实体 · 设定）

| | |
|---|---|
| **包名** | `fireside-world` / `fireside_world` |
| **允许依赖** | `fireside_kernel` |
| **守护的不变式** | INV-4（只有 fact 与 event）、INV-6（出生记录不可变）、INV-7（图是派生）、INV-8（无评分字段） |
| **相关决策** | D-004 D-005 D-011 D-027 D-028 |
| **相关待决** | Q-010 Q-019 |

## 1. 职责与边界

world 是**长期资产**的宿主：一个世界里有哪些实体（人物 / 地点 / 物件 / 势力 / 概念）、角色怎么演（档案）、什么为真（fact）、什么从哪一幕起不再作数（终止记录）。它同时是所有交付物的原始数据源——模组是它的世界层切片，剧本是它加上事件的投影。

| 做 | 不做 |
|---|---|
| World / Entity / CharacterProfile / Fact / FactTermination 的生命周期与领域规则 | 不产生 fact：抽取、采纳、冲突裁决、cherry-pick、上提都在 `curation`；world 只提供被这些用例调用的写入原语 |
| 三个规范性查询：`effective_facts`（§11.2）、`facts_known`（§11.10）、`module_facts`（§11.3） | 不知道血统：通过 `LineageProvider` 端口向 timeline 要 `lineage(act_id)`（只传 id） |
| 图的派生查询（节点 / 状态边 / 事件边 / 区间重叠冲突） | 不存图：图每次从 fact 与 event 现算，可缓存可重建（INV-7） |
| 谓词受控词表注册表 | 不做语义判断：单值谓词重叠检查是纯集合运算，零 LLM |
| 文本提及匹配的名字表（`name + aliases`） | 不读事件正文做统计：悬置 / 死设定在 `insight` |

**与相邻上下文的接缝**：`channel` 通过 `EntityProbe`（channel 侧定义的端口）确认席位指向的是本世界一个活跃的 character；`memory` 调 `facts_known`；`export` 调 `module_facts` 与 `effective_facts`；`insight` 调 `effective_facts` 与实体名字表；`import` 调实体 / fact 的写入原语。全部跨上下文引用只用 id（原则 A5）。

## 2. 领域模型

实体与字段以 `00-foundation/03-domain-model.md §3` 为唯一定义，这里只展开本模块特有的规则。

### 2.1 Fact 的可变性边界

| 字段组 | 可变？ | 理由 |
|---|---|---|
| `statement` `structured` `layer` `channel_id` `born_act_id` `provenance` `revision_of` | **不可变** | 出生记录（ADR-0001）。改语句 = 修订，产生新 fact + `revision` 终止 |
| `knowledge` `presentation` `tags` | 可变（`PatchKnowledge`） | 作者元数据，不改变"什么为真"，不进模组内容，只影响谁能 hydrate 到它与渲染到哪一层 |

`knowledge` 的修改**立即生效、不做版本**：它改变的是"谁知道"这个作者侧判断，而不是世界的历史。这意味着 `facts_known` 不能按 `act_id` 缓存（memory 侧注意；它本来也是每次现算的集合过滤）。

### 2.2 构造约束（`Fact.__post_init__` 级别）

| 约束 | 违反 |
|---|---|
| `layer = channel ⇒ channel_id ≠ null ∧ born_act_id ≠ null` | `E_VALIDATION` |
| `layer = world ⇒ channel_id = null`；`born_act_id` 可有可无，**只是出处**（D-027） | `E_VALIDATION` |
| `structured ≠ null ⇒ predicate ∈ 词表`，`subject` 与 `object`（若为实体）属于同一 world | `E_VALIDATION` |
| `knowledge.scope = common ⇒ known_by = []`；`secret ⇒ known_by` 中 id 皆为本世界 character | `E_VALIDATION` |
| `presentation` 缺省推导：`common → boxed`，`secret → gm_notes`；显式给出则以给出为准 | — |
| `provenance.kind = revision ⇒ revision_of ≠ null`；`picked / promoted ⇒ source_fact_id ≠ null`；`adopted ⇒ source_candidate_id ≠ null` | `E_VALIDATION` |

### 2.3 FactTermination 的语义表

| `cause` | 谁产生 | `act_id` | 影响 `effective_facts` | 影响 `module_facts` |
|---|---|---|---|---|
| `event` | curation（演出导致：守卫被杀） | 必填（血统内生效） | 是 | **否**（出生值） |
| `resolution` | curation（冲突裁决选新值） | 必填 | 是 | **否** |
| `revision` | world.`ReviseFact` | 世界层 fact 必为 `null`；channel 层可为草稿幕 | 是 | **是** |
| `retract` | world.`RetractFact`、curation.`promote`（旧 channel 层记录） | `null` | 是 | **是** |

一条 fact 可以有多条终止记录（不同血统上各自终止一次）；`effective_facts` 只看"是否存在一条落在所查血统上的终止"。

### 2.4 Entity 的名字唯一性

同一世界内所有 `status = active` 实体的 `name ∪ aliases` 两两不相交（大小写与全半角归一后比较）。理由：文本提及匹配（§11.12）零 LLM，重名会让"钥匙在第 10 幕被提到"无法归到唯一实体。归档实体不参与唯一性检查，但其名字仍保留供历史匹配。

### 2.5 谓词注册表（`PredicateRegistry`）

```python
@dataclass(frozen=True)
class PredicateSpec:
    name: str            # located_in …
    label_zh: str        # 位于
    single_valued: bool  # 同一 (subject, predicate) 同时只应有一条生效
    object_kind: Literal["entity", "literal", "either"]

BUILTIN = (
  PredicateSpec("located_in", "位于", True, "entity"),
  PredicateSpec("status_is", "状态是", True, "literal"),
  PredicateSpec("owns", "拥有", False, "entity"),
  PredicateSpec("related_to", "关系是", False, "entity"),
  PredicateSpec("knows", "知道", False, "either"),
  PredicateSpec("believes", "以为", False, "literal"),
  PredicateSpec("wants", "想要", False, "either"),
  PredicateSpec("hostile_to", "敌对于", False, "entity"),
  PredicateSpec("allied_with", "结盟", False, "entity"),
  PredicateSpec("member_of", "属于", False, "entity"),
  PredicateSpec("has_trait", "特质", False, "literal"),
  PredicateSpec("owes", "欠", False, "entity"),
  PredicateSpec("holds", "持有", False, "either"),
)
```

- 可通过配置 `world.predicates.extra[]` 扩展，扩展项必须登记到 `06-glossary.md`（评审门禁），**不接受 `caused`**（D-028）。
- 单值集合缺省 `{located_in, status_is}`；扩展项自带 `single_valued`。
- `rehearsal` 与 `curation` 校验 Agent 输出与候选的谓词时，import 本注册表；`channel` 不依赖 world，只校验三元组的形状。

## 3. 端口

### 3.1 依赖（需注入的 Protocol）

```python
class WorldRepository(Protocol):
    def get(self, world_id: WorldId) -> World | None: ...
    def add(self, world: World) -> None: ...
    def save(self, world: World) -> None: ...
    def list(self) -> Sequence[World]: ...
    def delete(self, world_id: WorldId) -> None: ...

class EntityRepository(Protocol):
    def get(self, entity_id: EntityId) -> Entity | None: ...
    def get_profile(self, entity_id: EntityId) -> CharacterProfile | None: ...
    def add(self, entity: Entity, profile: CharacterProfile | None) -> None: ...
    def save(self, entity: Entity, profile: CharacterProfile | None) -> None: ...
    def list(self, world_id: WorldId, *, kind: EntityKind | None, include_archived: bool) -> Sequence[Entity]: ...
    def names_in_use(self, world_id: WorldId, *, exclude: EntityId | None) -> Mapping[str, EntityId]: ...  # 归一化名 → 实体

class FactRepository(Protocol):
    def get(self, fact_id: FactId) -> Fact | None: ...
    def add(self, fact: Fact) -> None: ...
    def patch_metadata(self, fact_id: FactId, *, knowledge: Knowledge | None, presentation: Presentation | None, tags: Sequence[str] | None) -> Fact: ...
    def by_world(self, world_id: WorldId, *, layer: Layer | None, channel_id: ChannelId | None) -> Sequence[Fact]: ...
    def by_ids(self, ids: Iterable[FactId]) -> Sequence[Fact]: ...
    def revision_chain(self, fact_id: FactId) -> Sequence[Fact]: ...       # 沿 revision_of 双向
    def search(self, world_id: WorldId, q: str, *, limit: int) -> Sequence[Fact]: ...  # FTS，store 实现

class TerminationRepository(Protocol):
    def add(self, t: FactTermination) -> None: ...
    def for_facts(self, fact_ids: Iterable[FactId]) -> Sequence[FactTermination]: ...

class LineageProvider(Protocol):          # 由 timeline.application.Lineage 满足，store/server 组装时注入
    def lineage(self, act_id: ActId) -> Sequence[ActId]: ...        # [root … act]，含草稿自身
    def depth_of(self, act_ids: Iterable[ActId]) -> Mapping[ActId, int]: ...

class EventsForGraphQuery(Protocol):     # 由 channel.application.AuthorViewEventsQuery 的投影满足
    def structured_events(self, act_ids: Sequence[ActId]) -> Sequence[StructuredEventRef]: ...
    # StructuredEventRef = (event_id, act_id, seq, Triple)

class WorldReferences(Protocol):         # 由 channel 仓储满足；DeleteWorld 前置
    def has_channels(self, world_id: WorldId) -> bool: ...
```

另需 `fireside_kernel.clock.Clock`、`fireside_kernel.events.EventBus`、`fireside_kernel.text.find_mentions`。

### 3.2 提供（application 用例）

| 用例 | 签名（简） | 发布事件 | 对应端点 |
|---|---|---|---|
| `CreateWorld` | `(name, description?, origin=blank) → World` | — | `POST /worlds` |
| `UpdateWorld` | `(world_id, name?, description?, license_note?)` | — | `PATCH /worlds/{id}` |
| `DeleteWorld` | `(world_id)`；前置 `¬has_channels` 否则 `E_WORLD_IN_USE` | — | `DELETE /worlds/{id}` |
| `ForkWorld`（P2） | `(world_id, name) → World(origin=forked)` | `FactCreated`×n | `POST /worlds/{id}/fork` |
| `CreateEntity` / `UpdateEntity` / `ArchiveEntity` | 见 §4.5 | — | `/worlds/{id}/entities`、`/entities/{id}` |
| `CreateHandwrittenFact` | `(world_id, statement, structured?, knowledge?, presentation?, tags?) → Fact`（layer=world，provenance handwritten/author_role driver） | `FactCreated` | `POST /worlds/{id}/facts` |
| `CreateFact`（写入原语，供 curation / import） | `(FactDraft) → Fact`；执行 §2.2 全部约束 | `FactCreated` | — |
| `TerminateFact`（写入原语，供 curation） | `(fact_id, act_id?, cause, cause_ref?, note?) → FactTermination` | `FactTerminated` | — |
| `ReviseFact` | `(fact_id, statement, structured?, at_draft_act?) → Fact` | `FactCreated` `FactTerminated` | `POST /facts/{id}/revise` |
| `RetractFact` | `(fact_id, note?) → FactTermination` | `FactTerminated` | `POST /facts/{id}/retract` |
| `PatchKnowledge` | `(fact_id, knowledge?, presentation?, tags?) → Fact` | — | `PATCH /facts/{id}/knowledge` |
| `EffectiveFactsQuery` | `(world_id, channel_id, act_id) → Sequence[EffectiveFact]` | — | `GET /worlds/{id}/facts?effective=true&branch=`（server 先把 branch 解析为草稿 ?? tip） |
| `FactsKnownQuery` | `(world_id, channel_id, act_id, entity_id) → Sequence[Fact]` | — | 供 memory；`as_seat` 版 facts 接口 |
| `ModuleFactsQuery` | `(world_id) → Sequence[Fact]` | — | 供 export |
| `FactDetailQuery` | `(fact_id) → Fact + terminations + revision_chain` | — | `GET /facts/{id}`（`references` 由 server 从 insight 合并） |
| `GraphQuery` | `(world_id, channel_id?, act_id?, as_entity?: EntityId) → GraphView` | — | `GET /worlds/{id}/graph?branch=&as_of_act=&as_seat=`（server 把 `as_seat` 解析为 `as_entity`）|
| `MentionIndex` | `(world_id) → NameTable`；`find(text) → set[EntityId]` | — | 供 insight / curation |

## 4. 内部结构与算法

```
fireside_world/
├── domain/
│   ├── world.py            World, Origin
│   ├── entity.py           Entity, CharacterProfile, EntityKind, 名字归一化
│   ├── fact.py             Fact, Knowledge, Provenance, Presentation, FactDraft(构造校验)
│   ├── termination.py      FactTermination, Cause
│   ├── triple.py           Triple, PredicateRegistry, PredicateSpec
│   ├── effective.py        effective_facts / module_facts / facts_known 的纯函数（输入为已加载的集合）
│   ├── graph.py            GraphView, build_graph, find_interval_conflicts
│   ├── mentions.py         NameTable（包装 kernel.find_mentions）
│   ├── events.py           FactCreated, FactTerminated
│   └── ports.py            §3.1 的 Protocol
└── application/
    ├── worlds.py           CreateWorld / UpdateWorld / DeleteWorld / ForkWorld
    ├── entities.py         CreateEntity / UpdateEntity / ArchiveEntity
    ├── facts.py            CreateHandwrittenFact / CreateFact / TerminateFact / ReviseFact / RetractFact / PatchKnowledge
    └── queries.py          EffectiveFactsQuery / FactsKnownQuery / ModuleFactsQuery / FactDetailQuery / GraphQuery / MentionIndex
```

`domain/effective.py` 里的函数只接收集合，不碰仓储；application 层负责取数再调用。这让 §11.2–11.3、§11.10 的规范能被直接单元测试。

### 4.1 `effective_facts`（§11.2 的实现）

```python
def effective_facts(facts: Iterable[Fact], terminations: Iterable[FactTermination],
                    channel_id: ChannelId, lineage: Sequence[ActId]) -> list[Fact]:
    L = set(lineage)                                   # 含草稿自身（LineageProvider 保证）
    F = {f.id: f for f in facts
         if f.layer == "world"
         or (f.layer == "channel" and f.channel_id == channel_id and f.born_act_id in L)}
    killed = {t.fact_id for t in terminations
              if t.fact_id in F and (t.act_id is None or t.act_id in L)}
    return [F[i] for i in F if i not in killed]
```

application 取数策略：`FactRepository.by_world(world_id)`（世界层全量 + 该 channel 的 channel 层）→ `TerminationRepository.for_facts(ids)` → 调纯函数。返回 `EffectiveFact = Fact + {effective: True}`；`effective=false` 的列表接口另附 `terminated_at_act`（落在血统上的那条终止的 `act_id`）。

**AC-WLD-02 的四例逐步演算**。设分支 A 的血统 `a1→a2→a3→a4→a5→a6`，分支 B 从 `a2` 分岔：`a1→a2→b3→b4→b5→b6`。查 `effective_facts(W, C, b6)`，`L = {a1,a2,b3,b4,b5,b6}`：

| fact | 出生 / 终止 | 步骤 | 结果 |
|---|---|---|---|
| f1 | `layer=world`，`born_act_id=a4`（驱动席在 A 线第 4 幕写下） | 世界层 ⇒ 进 F，不看 `born_act_id`（D-004 / D-027）；无终止 | **在 B 上生效**。界面按 Q-010 标注"自第 4 幕（对质线）收进世界" |
| f2 | `layer=channel`，`channel_id=C`，`born_act_id=a3` | `a3 ∉ L` ⇒ 不进 F | 不生效 |
| f3 | `layer=world`；终止 t3 `{act_id=a5, cause=event}` | 进 F；`t3.act_id=a5 ∉ L` ⇒ 不杀 | **在 B 上生效**（在 A 的 a6 上则被杀） |
| f4 | `layer=world`；终止 t4 `{act_id=null, cause=retract}` | 进 F；`t4.act_id=null` ⇒ 全局杀 | 不生效 |

结果集 `{f1, f3}`。

### 4.2 `module_facts`（§11.3）

```python
def module_facts(facts, terminations) -> list[Fact]:
    F = {f.id: f for f in facts if f.layer == "world"}
    killed = {t.fact_id for t in terminations
              if t.fact_id in F and t.cause in ("revision", "retract")}
    return [F[i] for i in F if i not in killed]
```

`cause ∈ {event, resolution}` 被无视 ⇒ "守卫被杀"的守卫在模组里站回门口（D-005）；`revision` 被尊重 ⇒ 取驱动席最新版本（PRD 待决 #12）。排序：按 `presentation`（boxed 先）→ `structured.subject` → `created_at`，让导出稳定可 golden。

### 4.3 `facts_known`（§11.10）

```python
def facts_known(effective: Iterable[Fact], entity_id: EntityId) -> list[Fact]:
    return [f for f in effective
            if f.knowledge.scope == "common" or entity_id in f.knowledge.known_by]
```

驱动席不经此函数（它用作者视图）。`believes` 谓词的 fact 与角色档案 `initial_beliefs` 都可能为假，这是刻意的（D-011、PRD §7.3）。

### 4.4 图派生（`GraphQuery`）

输入：`world_id`，可选 `(channel_id, act_id)`，可选 `as_entity`；无 act 时只画世界层、无区间（"世界原貌"）。

**两种图**：`as_entity` 为空 → **全知图**（作者视图，输入 = 该血统上生效过的全部 fact）；`as_entity` 给定 → **个人图**（角色视图，输入 = `facts_known(effective_or_ever_on_lineage, entity)`，即 common ∪ known_by 含他），画出来的是"这个人以为的世界"。个人图不是全知图的展示层过滤，而是换了输入集合再构图（A9、INV-1）。

```
lineage = LineageProvider.lineage(act_id); depth = LineageProvider.depth_of(lineage)
facts   = effective_or_ever_on_lineage(world, channel, lineage)
若 as_entity: facts = facts_known(facts, as_entity)                         # §4.3；秘密边不进入个人图
nodes  = 活跃实体（+ 被任何边引用的归档实体，标 archived）
state_edges:
  for f in facts if f.structured:
     start = depth[f.born_act_id] if f.born_act_id in lineage else 0     # 0 = "故事开始前已成立"
     t = 落在血统上的终止（act_id ∈ lineage）；end = depth[t.act_id] if t else None
     全局终止（act_id=null）的 fact 不画
     edge = {fact_id, subject, predicate, object, start, end, layer, knowledge.scope,
             modality: "asserted" | "believed"}                                  # predicate == believes ⇒ believed
event_edges:
  for (event_id, act_id, seq, triple) in EventsForGraphQuery.structured_events(lineage, as_seat?):
     edge = {event_id, subject, predicate, object, at: depth[act_id], seq}      # as_seat 时只取受众含该席位的事件（VisibleEventsQuery）
conflicts = find_interval_conflicts([e for e in state_edges if e.modality == "asserted"])
```

- `believes` 边（`modality = believed`）在**两种图里都画**：全知图里它与真值并列，作者一眼看出谁在误解；个人图里它就是这个人的"事实"。个人图里把 `subject == as_entity` 的 believed 边标 `own: true`，前端用实线画，别人的信念用虚线（他知道别人怎么想，但那不是他的信念）。
- `conflicts` 只在 asserted 边上算：信念与真值相抵不是冲突，是戏（PRD §7.3）。
- 个人图 `as_entity` 必须是本世界活跃 character；`channel_id` 缺省时个人图只含世界层 common ∪ known_by（"这个人对世界的认识"）。

`find_interval_conflicts`：按 `(subject, predicate)` 分组，只取 `single_valued` 谓词；组内两条边 `object` 不同且区间 `[start, end)` 相交（`end=None` 视为 +∞）⇒ 一条 `{fact_a, fact_b, subject, predicate, overlap: [max(start), min(end)]}`。纯集合运算，零 LLM（PRD §7.2 "免费的一致性检查"）。`curation` 复用同一函数做候选的结构冲突检测（把候选三元组当作一条 `start = 当前深度, end = None` 的临时边）。

GraphView 结果按 `(branch tip act_id, channel_id, as_entity)` 可缓存；tip 前移即换键（`05-cross-cutting.md §7`）。`knowledge` 改动立即生效且不版本化（§2.1），因此 **个人图不缓存**（与 `facts_known` 同理，现算；单世界数千条 fact 毫秒级）。

### 4.5 实体规则

- `CreateEntity`：`kind = character` 时必须带 `profile`（可为空对象）；名字唯一性（§2.4）失败 `E_VALIDATION`，错误详情给出撞名的实体 id。
- `UpdateEntity`：改名 / 别名同样过唯一性检查；`attributes` 整体替换；`profile` 字段级 PATCH。
- `ArchiveEntity`：永远成功（`status = archived`），不删行；REST `DELETE /entities/{id}` 映射到它。归档实体不再可被新席位选用（channel 的 `EntityProbe.is_active_character` 返回 False），历史事件与 fact 中的引用不受影响。
- `MentionIndex`：`NameTable` = 全部实体（含归档）的 `name ∪ aliases` 归一化后 → `entity_id`；`find(text)` 调 `fireside_kernel.text.find_mentions(text, names)` 做最长匹配、去重，返回 `set[EntityId]`。

### 4.6 修订与撤回

```
ReviseFact(f, statement, structured?, at_draft_act?):
  old = get(f) or E_NOT_FOUND
  layer = old.layer
  term_act = None if layer == "world" else at_draft_act       # 世界层修订必须全局（否则其它血统上新旧并存 → 自相矛盾）
  new = CreateFact(FactDraft(
          world_id=old.world_id, layer=layer, channel_id=old.channel_id,
          born_act_id=(at_draft_act if layer == "channel" and at_draft_act else old.born_act_id),
          statement=statement, structured=structured ?? old.structured,
          knowledge=old.knowledge, presentation=old.presentation, tags=old.tags,
          provenance=Provenance(kind="revision", author_role="driver", source_fact_id=old.id),
          revision_of=old.id))
  TerminateFact(old.id, act_id=term_act, cause="revision", cause_ref=new.id)
  return new

RetractFact(f, note?):  TerminateFact(f, act_id=None, cause="retract", note=note)
```

同一 fact 只能被修订一次（已有 `revision` 终止 ⇒ `E_VALIDATION`，提示去修订最新版本）；`revision_chain` 沿 `revision_of` 双向展开供 `GET /facts/{id}`。

### 4.7 ForkWorld（P2）

复制 `entities`（含 profile）与 `module_facts(world)`，重分配 id，fact `provenance = {kind: import, author_role: importer, source_fact_id: 原 id}`，`World.origin = {forked, source_ref: 原 world id}`；不复制任何 channel、event、channel 层 fact 与终止。等价于"导出模组再装载"，M4 之后可直接以 export → import 路径实现（D-031 的精神）；上游更新不同步（Q-019）。

## 5. 关键流程

### 5.1 世界页手写一条设定

```mermaid
sequenceDiagram
  autonumber
  participant UI as 世界页
  participant API as server
  participant W as world.CreateHandwrittenFact
  participant R as FactRepository
  participant B as EventBus
  UI->>API: POST /worlds/{id}/facts {statement, structured?, knowledge?}
  API->>W: run(...)
  W->>W: FactDraft 校验（§2.2）；presentation 缺省推导
  W->>R: add(Fact layer=world, provenance=handwritten/driver)
  W->>B: FactCreated（事务提交后派发）
  API-->>UI: 201 Fact
  B-->>UI: SSE fact.created（角色视图按 knowledge 过滤）
```

### 5.2 生效设定查询（server 解析分支）

```mermaid
sequenceDiagram
  autonumber
  participant API as server
  participant T as timeline
  participant Q as world.EffectiveFactsQuery
  participant L as LineageProvider
  API->>T: branch → act = draft_act_id ?? tip_act_id
  API->>Q: run(world_id, channel_id, act)
  Q->>L: lineage(act)
  Q->>Q: by_world + for_facts → effective_facts()（§4.1）
  Q-->>API: EffectiveFact[]
```

### 5.3 修订

```mermaid
flowchart LR
  A[ReviseFact] --> B{old.layer}
  B -- world --> C[term_act = null 全局]
  B -- channel --> D[term_act = at_draft_act 或 null]
  C & D --> E[CreateFact revision_of=old]
  E --> F[TerminateFact old cause=revision]
  F --> G[FactCreated + FactTerminated]
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 查询的 `act_id` 是草稿 | `LineageProvider.lineage` 含草稿自身；在草稿期采纳的候选**尚未**物化为 fact（定稿时才建），所以草稿期 `effective_facts` 不含本幕新设定——这是有意的（`03-domain-model.md §11.6`） |
| `effective=true` 但分支尚无任何幕（tip 与 draft 皆空） | 血统为空集：只返回世界层且无 `act_id=null` 终止的 fact |
| 修订一条已被修订的 fact | `E_VALIDATION`（指向链尾） |
| 撤回一条已全局失效的 fact | 幂等：不新增终止，返回既有那条 |
| `PatchKnowledge` 把 `known_by` 指向归档实体 | 允许（历史角色仍"知道"），但指向他世界实体 ⇒ `E_VALIDATION` |
| 三元组 subject 指向归档实体 | 允许创建；图中该节点标 archived |
| 名字撞车但其一已归档 | 允许（唯一性只在活跃实体间） |
| `DeleteWorld` 有剧本 | `E_WORLD_IN_USE`；界面提示先归档剧本 |
| 谓词不在注册表 | `E_VALIDATION`，详情列出合法词表 |
| 单值谓词区间重叠 | 不阻止写入（fact 不可变、且冲突需人裁决），只在 `GraphQuery.conflicts` 与 curation 的检测里暴露 |
| 世界层 fact 出生于某线后期幕，在更早的幕查看 | 生效并显示（D-004），界面标注"自第 N 幕收进世界"（Q-010） |
| 大世界（万级 fact）的 `by_world` 全量加载 | store 侧按 `(world_id, layer)` 与 `(channel_id)` 建索引；application 先取世界层再取该 channel 层，两次查询；图查询走 `(tip, channel)` 缓存 |

## 7. 验收与测试

对应验收：**AC-WLD-01 … AC-WLD-07**（`40-delivery/02-acceptance-criteria.md`）。守护不变式：INV-4（本包只有 fact / termination 两类资产表的写入原语；V-4a）、INV-6（出生字段不可变；V-6a 由 store 触发器兜底）、INV-7（图可重建；V-7a）、INV-8（`GraphView` 与 `Fact` 无评分字段；V-8b）。

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-WLD-01 | U | `effective_facts` 四例（§4.1 表）逐条断言 | AC-WLD-02 |
| T-WLD-02 | P | 随机 fact / 终止 / 血统：世界层 fact 若无落在血统上的终止则必在结果中；channel 层 fact 在结果中 ⇔ 出生幕 ∈ 血统且无血统内终止 | AC-WLD-02 |
| T-WLD-03 | U | `module_facts` 忽略 event / resolution 终止、尊重 revision / retract；排序稳定 | AC-WLD-03, EXP |
| T-WLD-04 | U | `ReviseFact` 世界层强制全局终止；channel 层可绑草稿幕；二次修订报错 | AC-WLD-03 |
| T-WLD-05 | U | `FactDraft` 六条构造约束各一反例 | AC-WLD-05 |
| T-WLD-06 | U | 尝试改 `statement` 的仓储调用不存在于公开 API（静态检查 `patch_metadata` 参数列表）；`PatchKnowledge` 改 scope 时 presentation 缺省重推导 | AC-WLD-05 |
| T-WLD-07 | U | `facts_known` 三条 fact 示例 | AC-WLD-06 |
| T-WLD-14 | P | 随机 fact 集合 × 随机 knowledge：个人图的 asserted 边集合 == 全知图边中 `facts_known(entity)` 的子集；秘密边（known_by 不含他）绝不出现；`believes` 边在两图都在，个人图 `own` 标记正确；个人图 `conflicts` 不含 believed 边 | AC-WLD-08, V-1f |
| T-WLD-08 | U | `find_interval_conflicts`：重叠 / 相接不重叠 / `end=None` / 多值谓词不报 | AC-WLD-04 |
| T-WLD-09 | I | `GraphQuery` 走真实 SQLite 与 timeline：状态边区间、事件边时刻、`conflicts[]` | AC-WLD-04 |
| T-WLD-10 | I | 实体 CRUD、归档、名字唯一性、别名匹配 | AC-WLD-01 |
| T-WLD-11 | I | `DeleteWorld` 有 / 无剧本 | AC-WLD-07 |
| T-WLD-12 | U | 注册表：13 个内建谓词、单值集合、`caused` 被拒、扩展需登记 | D-028 |
| T-WLD-13 | S | `Fact` / `GraphView` schema 字段名不匹配 `/score\|rating\|grade\|rank\|quality/i` | INV-8 |
| T-WLD-14 | I | 清空图缓存后重算与原值一致 | INV-7 |
