# 06 · memory —— hydration、分段蒸馏与独白

| | |
|---|---|
| **包名** | `fireside-memory` / `fireside_memory` |
| **一句话** | 把"这个角色此刻知道什么"算出来：`实例 context = f(分支历史 × channel 成员资格 × 角色档案)`（PRD §7.3、§6.2） |
| **允许依赖** | `kernel`、`world`（档案 / 已知设定查询）、`channel`（可见事件 / 席位查询）、`timeline`（血统）、`llm`（蒸馏 / 独白 / 嵌入 / 计数的实现方） |
| **守护的不变式** | INV-1（只通过 `visible_events()` 取事件）、INV-2（无状态纯函数）、INV-7（缓存以幕为键、可重算）、INV-10（隔离在写入分流，蒸馏只吃单段） |
| **验收** | AC-MEM-01 ～ AC-MEM-07 |

## 1. 职责与边界

**做什么**

- 提供唯一入口 `HydrationService.hydrate(seat_id, act_id, upto_seq, budget, attribution) → HydratedContext`，供 `rehearsal` 在**每一回合**调用（INV-2 要求每回合重算，不复用上回合对象）。
- 把该席位可见的历史事件按 `(act_id, sub_channel_id)` **分段**，每段蒸馏一次并跨成员共享（D-017），再按角色做第一人称独白（IBSEN Monologue），远段做层级压缩。
- 检索该角色**已知**的设定（`knowledge` 过滤后）并按相关度排序；收集信念（档案 `initial_beliefs` + 事件中的 `believes` 三元组）。
- 在模型 `context_window` 预算内按固定顺序装填与降级（AC-MEM-05）。
- 提供零模型调用的 `estimate(seat_id, act_id) → HydrationEstimate`，供 `rehearsal` 报价（哪些段尚未蒸馏、预计 token）。
- 提供 `prewarm(act_id)`：幕定稿后预蒸馏该幕各段（订阅 `ActCommitted`，可选）。

**不做什么**

- 不决定"谁能看见什么"——那是 `channel.visible_events()`（受众快照）；memory 只是它的消费者。
- 不持有任何 Agent 实例、会话或跨调用状态；不持久化"记忆"。角色记忆是**派生物**，唯一真相是 events / facts（INV-4）。
- 不读方向（`Direction`）：角色看不见方向（D-010）；检索查询只能用角色自己可见的东西构造。
- 不组装提示词。它返回结构化的 `HydratedContext`，措辞由 `rehearsal/agents` 决定；但任何提示词只能使用这些块里的内容。
- 不服务驱动席的"全知摘要"（`StateDigest`），那属于 `rehearsal`（作者视图，不受 INV-1 约束）。

## 2. 领域模型（本模块特有部分）

实体与字段以 `00-foundation/03-domain-model.md` 为准；本节只定义 memory 内部的值对象。全部为 `dataclass(frozen=True)`。

### 2.1 Segment（段）

```
Segment {
  act_id: ActId
  sub_channel_id: SubChannelId | None        # None = 主公屏
  events: tuple[EventView, ...]              # 按 seq 升序；全部满足 e.act_id == act_id ∧ e.sub_channel_id == sub_channel_id
  kind: 'main' | 'private' | 'director' | 'adjudication' | 'ooc'
  place_hint: str | None
}
```

构造函数**断言**所有事件的 `(act_id, sub_channel_id)` 相同，否则抛 `MixedSegmentError`（INV-10，AC-MEM-04）。这是类型级保证：`Distiller.distill()` 的参数类型就是 `Segment`，没有接收跨 channel 事件列表的重载。

同一段对所有成员内容完全相同（受众快照在段内一致），因此蒸馏结果可共享；差别只在"某席位有没有这一段"。

### 2.2 缓存键

| 派生物 | 键 | 说明 |
|---|---|---|
| `DistillKey` | `("distill", act_id, sub_channel_id or "main", model_id, prompt_version, content_hash?)` | `content_hash` 仅当该幕为 `draft`（事件可变）时追加，为段内事件 `(id, seq, text)` 的 sha256；定稿幕不带哈希，永不失效 |
| `MonologueKey` | `("monologue", DistillKey, entity_id)` | 按角色 |
| `CompactKey` | `("compact", entity_id, first_act_id, last_act_id, model_id, prompt_version)` | 远段压缩；键是**幕区间**而非分支，两条分支若共享同一连续幕区间即共享缓存 |
| `EmbedKey` | `("embed", sha256(text), embed_model_id)` | |

所有键都含 `act_id`（或幕区间），满足 INV-7；缓存通过 `CacheStore` 端口读写，包内没有字典缓存。

### 2.3 HydratedContext（输出）

```
HydratedContext {
  seat_id, entity_id, act_id, upto_seq
  profile_block: ProfileBlock          # name, aliases, persona, voice, motivation（play_notes 不含！那是驱动席专用）
  known_facts: tuple[FactView, ...]    # 已按相关度降序；每条含 statement, structured, born_depth
  beliefs: tuple[str, ...]             # initial_beliefs + believes 三元组（主语 = 自己）的语句
  memory_segments: tuple[MemoryBlock, ...]   # 时间序；每块 {act_depth, scope_label, text, form: 'monologue'|'distilled'|'compacted'}
  recent_raw_events: tuple[EventView, ...]   # 当前幕（act_id）中该席位可见的原文，按 seq；含自己收到的 direction_note
  meta: HydrationMeta { tokens_total, tokens_by_block, cache_hits, cache_misses, llm_calls, truncated: tuple[str,...], model_id }
}
```

`as_text()`：确定性拼接（块间以固定分隔符），仅供测试与 bench 做字面比对；生产提示词由 `rehearsal` 组装。

### 2.3b 内心独白（`20-agents.md §5`）

`inner_monologue` 事件（受众只有作者席位）**不进段**：段是按 `(act, sub_channel)` 共享蒸馏的（D-017），混进只属于某一席位的念头会让每个角色的主段签名都不同、共享失效。`_load` 把它们分出来，`HydratedContext.inner_thoughts` 带上本角色在血统上最近 `memory.inner_thoughts_limit` 条（原文，旧 → 新），`as_text()` 渲染为"【我心里想过】"块；它们也不进"本幕"块（否则会像说出口的话）。

### 2.4 HydrationEstimate

`{ est_tokens: int, pending_distills: int, pending_monologues: int, pending_compacts: int }`——由段的缓存状态与 `TokenCounter` 估算，不调用模型。

## 3. 端口

### 3.1 需要（由其他包 / 适配器提供）

```python
class SeatQuery(Protocol):                       # channel
    def seat(self, seat_id: SeatId) -> SeatView: ...
    # SeatView { seat_id, channel_id, world_id, entity_id: EntityId | None, role: 'character'|'driver', occupant_kind }

class VisibleEventsQuery(Protocol):              # channel —— INV-1 的唯一事件入口
    def visible_events(self, seat_id: SeatId, act_ids: Sequence[ActId],
                       upto: tuple[ActId, int] | None) -> Sequence[EventView]: ...
    # 实现即 03-domain-model.md §11.4；返回按 (lineage 位置, seq) 排序

class LineageProvider(Protocol):                 # timeline
    def lineage(self, act_id: ActId) -> Sequence[ActId]: ...      # [root … act]
    def act_status(self, act_id: ActId) -> Literal['draft', 'committed']: ...
    def depth(self, act_id: ActId) -> int: ...

class ProfileQuery(Protocol):                    # world
    def profile(self, entity_id: EntityId) -> ProfileView: ...    # 不含 play_notes 与 sheet 的角色视图

class FactsKnownQuery(Protocol):                 # world —— 03-domain-model.md §11.10 的 facts_known
    def facts_known(self, world_id: WorldId, channel_id: ChannelId,
                    lineage: Sequence[ActId], entity_id: EntityId) -> Sequence[FactView]: ...

class Distiller(Protocol):                       # llm 实现；测试替身 = 原文拼接
    model_id: str
    prompt_version: str
    def distill(self, segment: Segment, attribution: LedgerAttribution) -> str: ...

class Monologuer(Protocol):                      # llm 实现；测试替身 = "【我·{name}】" + 原文
    model_id: str
    prompt_version: str
    def rewrite(self, distilled: str, profile: ProfileView, attribution: LedgerAttribution) -> str: ...

class Compactor(Protocol):                       # llm 实现；测试替身 = 逐块首句拼接
    model_id: str
    prompt_version: str
    def compact(self, blocks: Sequence[str], profile: ProfileView, attribution: LedgerAttribution) -> str: ...

class Embedder(Protocol):                        # llm 实现；可为 None → 走 FTS 回退
    model_id: str
    def embed(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...

class LexicalSearch(Protocol):                   # store（FTS5）回退
    def rank(self, query: str, candidate_ids: Sequence[FactId]) -> Sequence[tuple[FactId, float]]: ...

class CacheStore(Protocol):                      # store
    def get(self, key: tuple) -> str | None: ...
    def put(self, key: tuple, value: str) -> None: ...

class TokenCounter(Protocol):                    # llm
    def count(self, text: str, model_id: str) -> int: ...
```

`LedgerAttribution { channel_id, branch_id, act_id, run_id, seat_id, purpose }` 由调用方（`rehearsal`）传入，随每次蒸馏 / 独白 / 嵌入调用进入账本，保证 AC-REH-08 的守恒。

### 3.2 提供（application 层）

```python
class HydrationService:
    def hydrate(self, seat_id: SeatId, act_id: ActId, upto_seq: int | None,
                budget: Budget, attribution: LedgerAttribution) -> HydratedContext: ...
    def estimate(self, seat_id: SeatId, act_id: ActId, budget: Budget) -> HydrationEstimate: ...
    def prewarm(self, act_id: ActId, attribution: LedgerAttribution) -> PrewarmReport: ...

Budget { model_id: str, context_window: int, reserve_for_output: int, facts_share: float = 0.25, near_segments: int = 3 }
```

`HydrationService` 是无字段（除注入的端口）的服务对象；构造后不可变；可安全并发调用。

## 4. 内部结构与算法

```
fireside_memory/
├── domain/
│   ├── segment.py        Segment、segmentize()、MixedSegmentError
│   ├── keys.py           DistillKey / MonologueKey / CompactKey / EmbedKey
│   ├── context.py        HydratedContext、MemoryBlock、HydrationMeta、as_text()
│   ├── budget.py         Budget、装填与降级算法（纯函数）
│   ├── retrieval.py      已知设定排序（纯函数，接收向量或词法得分）
│   └── ports.py          §3.1 全部 Protocol
└── application/
    ├── hydration.py      HydrationService
    ├── estimate.py       估算
    └── prewarm.py        订阅 ActCommitted 的预热
```

### 4.1 hydrate 主算法

```
hydrate(S, X, upto_seq, budget, attr):
  seat   = SeatQuery.seat(S)                       # 驱动席（entity_id = None）不可 hydrate → ValueError（驱动席走 rehearsal.StateDigest）
  L      = LineageProvider.lineage(X)              # 含 X
  prof   = ProfileQuery.profile(seat.entity_id)
  facts  = FactsKnownQuery.facts_known(seat.world_id, seat.channel_id, L, seat.entity_id)   # 已按 knowledge 过滤（AC-MEM-07）
  events = VisibleEventsQuery.visible_events(S, L, (X, upto_seq))                            # INV-1 唯一入口

  cur, past = split(events, by act_id == X)
  segments  = segmentize(past)                     # 按 (act_id, sub_channel_id) 分组 → Segment；按 (lineage 位置, 段内首 seq) 排序
  beliefs   = prof.initial_beliefs
            + [e.content.structured 语句 for e in events if e.structured.predicate == 'believes' and e.structured.subject == entity]
            + [f.statement for f in facts if f.structured.predicate == 'believes' and subject == entity]
  facts_wo_beliefs = facts − 上述 believes 类

  blocks = []
  for seg in segments:                             # 时间序
      d = cached_or(DistillKey(seg), lambda: Distiller.distill(seg, attr))
      m = cached_or(MonologueKey(d_key, entity), lambda: Monologuer.rewrite(d, prof, attr))
      blocks.append(MemoryBlock(depth(seg.act_id), label(seg), m, form='monologue'))

  ranked = rank_known_facts(facts_wo_beliefs, query_text(prof, cur))     # §4.3
  ctx    = fill_budget(prof, ranked, beliefs, cur, blocks, budget, ...)   # §4.4；可能触发 Compactor
  return ctx
```

**纯函数性**：除注入端口外没有可写字段；`cached_or` 走 `CacheStore`；同输入两次调用在确定性替身下字面相同（AC-MEM-01）。

### 4.2 分段与蒸馏共享

- `segmentize()` 只按 `(act_id, sub_channel_id)` 分组；`request` 类事件只对驱动席可见，不会出现在角色的可见事件里。
- 蒸馏输入是 `Segment`，输出一段第三人称客观摘要（"发生了什么"）。**提示词约束**：只概括本段事件；不得引入段外信息；保留专名与关键物件原文（供悬置 / 死设定的提及检测继续命中）。
- 同一段无论多少成员，`DistillKey` 相同 → 一次调用（AC-MEM-06 的 O(段)）。
- 分岔前的段属于两条分支共享的幕，`DistillKey` 不含分支 → 新分支 0 次调用（AC-MEM-03、V-7b）。

### 4.3 已知设定检索与排序

角色看不到方向，查询串只能由**角色可见**的材料构造：

```
query_text = prof.motivation + "\n" + join(text of last 8 events in cur)      # cur 为空时用最近一段的独白
```

排序：
1. **自身设定优先**：`structured.subject == entity ∨ object == entity` 的设定固定排前（按 born_depth 降序）。
2. 其余按相关度：有 `Embedder` → 余弦（查询与 `statement` 的向量，`EmbedKey` 缓存）；否则 `LexicalSearch.rank()`（FTS5 BM25，查询词 = 最近事件中出现的实体名 / 别名 + 动机名词）。
3. 平局按 `fact_id` 字典序（确定性）。

**当前实现**：已知 fact 先做权限过滤；有 embedding 时对缓存候选在内存计算余弦，无 embedding 时采用词项重合的 `lexical_scores`。上述 FTS5 BM25 与 store sqlite-vec KNN 路径尚未接入，不应把当前向量缓存称为 sqlite-vec 实现。

### 4.4 预算装填与降级（AC-MEM-05）

```
avail = budget.context_window − budget.reserve_for_output − count(profile_block)      # 档案永不截断
放入顺序：
  1 profile_block
  2 known_facts     ≤ avail × facts_share，按 §4.3 顺序取前 k
  3 beliefs         全部（通常很短；超出则截尾）
  4 recent_raw_events   当前幕原文，全部；不截断
  5 near blocks     最近 budget.near_segments 段的独白（时间序）
  6 far blocks      其余段：先尝试独白原文；不够则压缩
超出处理（依次）：
  a. 丢弃 far blocks 中最旧的，直到能放下；被丢弃的连续区间用 Compactor 压成一块（CompactKey 幕区间），再尝试放入
  b. 仍超出：把 near blocks 由独白降级为蒸馏原文（distilled），再降级为一起压缩
  c. 仍超出：截 known_facts（保留自身设定）
  d. 仍超出（当前幕原文本身已超预算）：把当前幕最早的若干回合压成一块（键带 content_hash），meta.truncated += 'current_act_compacted'
```

**待修复**：当前 `hydration.py` 在 `fill_budget` 后追加本角色 `inner_thoughts`，未纳入预算降级、`tokens_by_block` 与 `estimate`。目标是将独白作为装填输入，统一统计和截断顺序；下列 AC-MEM-05 与估算要求仍有效。

`meta.truncated` 记录每一步降级；AC-MEM-05 的测试场景保证当前幕原文能放下，验证 a–c 的顺序与"当前幕不截断"。

### 4.5 estimate（零模型调用）

对 `hydrate` 的输入集合走同样的分段，但只查 `CacheStore` 是否命中，并用 `TokenCounter` 估算：`pending_distills` = 未命中段数；`pending_monologues` = 未命中独白数；`est_tokens` = 各块估算之和（未蒸馏的段用原文 token × 0.3 估）。供 `rehearsal.Quote` 使用。

### 4.6 prewarm

订阅 `ActCommitted(X)`：对 X 的每个段执行蒸馏（键此时不再带 `content_hash`），对每个成员做独白。这样开下一幕时首个 hydrate 命中缓存。可用 `settings.memory.prewarm = false` 关闭；失败只记日志（不影响定稿）。

### 4.7 hydration 保真度钩子（bench）

`HydrationService.hydrate` 返回的 `meta` 与 `as_text()` 足以让 `cli bench` 做对照：同一剧本下"连续会话 Agent"与"每幕重 hydrate Agent"分别产出总结，比较结构化状态集合差（`03-verification-matrix.md §6`）。memory 不额外持有任何 bench 状态。

## 5. 关键流程

### 5.1 一次 hydrate（有缓存与无缓存）

```mermaid
sequenceDiagram
  autonumber
  participant RH as rehearsal.RunExecutor
  participant HY as memory.HydrationService
  participant CH as channel.VisibleEventsQuery
  participant TL as timeline.LineageProvider
  participant WD as world.FactsKnownQuery
  participant CS as store.CacheStore
  participant LM as llm(Distiller/Monologuer/Embedder)
  RH->>HY: hydrate(seat, act, upto_seq, budget, attribution)
  HY->>TL: lineage(act)
  HY->>WD: facts_known(world, channel, lineage, entity)
  HY->>CH: visible_events(seat, lineage, (act, upto_seq))
  HY->>HY: segmentize(past) / split(cur)
  loop 每个历史段
    HY->>CS: get(DistillKey)
    alt 未命中
      HY->>LM: distill(segment, attribution)  ⇒ 账本记 run_id
      HY->>CS: put(DistillKey, text)
    end
    HY->>CS: get(MonologueKey)
    alt 未命中
      HY->>LM: rewrite(distilled, profile, attribution)
      HY->>CS: put(MonologueKey, text)
    end
  end
  HY->>LM: embed(query, statements)（EmbedKey 缓存优先；无 Embedder 走 FTS）
  HY->>HY: fill_budget(...)（可能调用 Compactor）
  HY-->>RH: HydratedContext
```

### 5.2 分岔后缓存共享

```mermaid
flowchart LR
  A1[幕1] --> A2[幕2] --> A8[幕8] --> A9a[幕9·对质] --> A10a[幕10]
  A8 --> A9b[幕9·隐忍]
  subgraph 共享缓存
    K1[DistillKey 幕1..8 各段]
    K2[MonologueKey × 角色]
  end
  A9a -. hydrate 读 .-> K1
  A9b -. hydrate 读，0 次调用 .-> K1
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 席位是驱动席（`entity_id = None`） | 拒绝：驱动席用 `rehearsal.StateDigest`（作者视图），不经 hydration |
| 席位在某幕不在场 | 该幕主公屏段自然缺席（受众快照不含它）；它只看到自己在场幕的段 |
| 席位中途加入私聊 | 只看到加入后的事件（受众写入时快照，D-006）；段仍按 `(act, sub)` 一段，蒸馏对它与对老成员相同——**注意**：此时"同一段内容对所有成员相同"不成立。处理：`visible_events` 返回的就是该席位的子集，`Segment` 由该子集构造，`content_hash` 参与键（草稿幕本就带哈希；定稿幕则在键中追加 `first_visible_seq`），共享仅在子集相同的成员间发生 |
| 蒸馏模型失败（重试后） | 抛 `ProviderError`，由 `rehearsal` 视为回合失败并回滚 run；memory 不吞错 |
| 嵌入不可用 | 自动走 `LexicalSearch`；`meta` 标记 `retrieval='lexical'`；结果仍确定性 |
| 当前幕原文超预算 | §4.4 第 d 步；`meta.truncated` 记录；`rehearsal` 可据此换更大窗口的模型（路由提示）|
| 草稿幕事件被回滚后再 hydrate | 键含 `content_hash` → 自然未命中，不会读到已删除事件的蒸馏 |
| `prompt_version` 升级 | 旧缓存自然失效（键不同）；可用 `fireside db prune-cache` 清理 |
| 同一角色两个席位（同一 channel 内不允许；不同 channel 各自 hydrate） | `SeatQuery` 保证 entity 在一个 channel 至多一个席位；跨 channel 是不同实例（PRD §6.2 设计决定） |
| 角色档案在幕间被修改 | 档案不版本化（PRD 未要求）；hydrate 总取当前档案；独白缓存键不含档案哈希——若要严格可重算，`prompt_version` 中并入档案哈希（实施可选，记入 Q） |

## 7. 验收与测试

守护：**INV-1、INV-2、INV-7、INV-10**（验证 V-1a、V-2a、V-2b、V-2c、V-7a、V-7b、V-10a、V-10b）。

| 验收 | 测试用例 | 类型 |
|---|---|---|
| AC-MEM-01 | T-MEM-01 同输入两次 `hydrate` 在确定性替身下 `as_text()` 相同 | P |
| AC-MEM-02 | T-MEM-02 随机拓扑属性测试（生成器见下） | P |
| AC-MEM-03 | T-MEM-03 分支 A 已 hydrate 至幕 8；从幕 8 开分支 B 并 hydrate 草稿；断言 Distiller / Monologuer 调用计数为 0 | I |
| AC-MEM-04 | T-MEM-04 混合两个 `sub_channel_id` 的事件构造 `Segment` → `MixedSegmentError` | U |
| AC-MEM-05 | T-MEM-05 令 `context_window` 依次缩小，断言块的丢弃 / 降级顺序 a→b→c，且 `recent_raw_events` 始终完整 | U |
| AC-MEM-06 | T-MEM-06 4 角色 6 段：蒸馏调用 6 次、独白 ≤ 24 次且第二次全量 hydrate 为 0 次 | I |
| AC-MEM-07 | T-MEM-07 `initial_beliefs` 出现在 `beliefs`；`secret(known_by=[B])` 不在 A 的 `known_facts` | U |
| — | T-MEM-08 `estimate` 不触发任何模型调用（"调用即失败"替身） | U |
| — | T-MEM-09 `prewarm` 后首个 hydrate 蒸馏调用 0 次 | I |
| — | T-MEM-10 架构：`fireside_memory` 无模块级可变对象、类无缓存字段（AST 扫描，V-2c） | A |

**T-MEM-02 生成器（hypothesis）**

```
characters   = 3..6 个实体，各一席位（全部 Agent）
acts         = 5..10 幕，线性；可选在第 k 幕分一条支线（0..1 条）
每幕：
  present    = 在场席位子集，|present| ≥ 2
  main       = 2..6 条 speech/action，作者 ∈ present，文本含哨兵 "MAIN-<act>-<n>"
  privates   = 0..2 个私聊，成员 ⊂ present 且 |成员| ∈ {2,3}，各 1..4 条事件，文本含哨兵 "PRIV-<sub>-<n>"
  director   = 对每个在场席位 0..1 条 direction_note（驻 director 子 channel {驱动席, 席位}），哨兵 "DIR-<act>-<seat>"
写入走 channel.append_event（受众按 §11.4 快照）
断言（对每个席位 S、每幕 X，使用原文拼接替身）：
  ¬∃ "PRIV-<sub>-*" ∈ as_text()   当 S ∉ members(sub)
  ¬∃ "DIR-<act>-<T>" ∈ as_text()  当 T ≠ S
  ¬∃ "MAIN-<act>-*" ∈ as_text()   当 S ∉ present(act)
  正样本：S ∈ members(sub) ⇒ 该私聊哨兵出现（防止"全部过滤掉"的假阳性通过）
```
