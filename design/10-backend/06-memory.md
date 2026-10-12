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
| `DistillKey` | `("distill", act_id, sub_channel_id or "main", model_id, prompt_version, content_hash)` | 草稿和定稿均带内容签名，分别以 `d:` / `c:` 区分；签名包含段类型、地点、事件id与实际渲染行（序号、类型、场合、说话人、原文）。类型或可见子集改变不能复用旧摘要 |
| `MonologueKey` | `("monologue", DistillKey, entity_id, model_id, prompt_version)` | 按角色及改写模型/版本 |
| `CompactKey` | `("compact", entity_id, first_act_id, last_act_id, model_id, prompt_version, content_hash)` | 远段压缩；键是**幕区间**而非分支，同区间同输入文本才共享缓存 |
| `EmbedKey` | `("embed", sha256(text), embed_model_id)` | |

所有键都含 `act_id`（或幕区间），满足 INV-7；缓存通过 `CacheStore` 端口读写，包内没有字典缓存。

生产蒸馏、独白改写和压缩端口将配置的 `memory.prompt_version` 与实现版本 `event-semantics-v2` 组合。升级后旧语义提示词的缓存不会命中，首次装填可能增加派生模型调用；新结果仍按上述规则共享。旧缓存不修改原事件，可按现有清理流程回收。

### 2.3 HydratedContext（输出）

```
HydratedContext {
  seat_id, entity_id, act_id, upto_seq
  profile_block: ProfileBlock          # name, aliases, persona, voice, motivation（play_notes 不含！那是驱动席专用）
  known_facts: tuple[FactView, ...]    # 已按相关度降序；每条含 statement, structured, born_depth
  beliefs: tuple[str, ...]             # initial_beliefs + believes 三元组（主语 = 自己）的语句
  memory_segments: tuple[MemoryBlock, ...]   # 时间序；每块 {act_depth, scope_label, text, form: 'monologue'|'distilled'|'compacted'}
  recent_raw_events: tuple[EventView, ...]   # 当前幕（act_id）中该席位可见的原文，按 seq；含自己收到的 direction_note
  inner_thoughts: tuple[str, ...]            # 本角色最近的内心独白，旧 → 新；与其他块共用预算
  history_recall: HistoryRecall | None      # 可见历史原文补充，保留typed EventView和幕深度
  meta: HydrationMeta { tokens_total, tokens_by_block, cache_hits, cache_misses, llm_calls, truncated: tuple[str,...], model_id }
}
```

`as_text()`：确定性拼接（块间以固定分隔符），由 `HostedActorAgent` 交给演员实例作为上下文，测试与 bench 也用它做字面比对。原始事件渲染为 `#序号 [类型·场合] 姓名：原文`，例如 `[台词·公开]`、`[动作·公开]`、`[导演指令·导演沟通]`、`[台词·私下]`。相同正文不能抹平“说过、建议做、已经做”的区别；标签不改变原文、顺序或可见范围。蒸馏/压缩共用这一渲染，新增文本也计入预算与估算。语义提示要求保留来源和是否已发生，不能将承诺、指令自动改为事实；这不等于真实模型质量已验收。

`HistoryRecall` 包含 `excerpts: tuple[HistoryExcerpt, ...]`、`candidate_count` 和 `matched_count`；每个片段携带完整 `EventView` 与 `act_depth`。它渲染在记忆之后、内心和当前幕之前，保留事件/幕ID、作者身份、序号、类型、场合和原文，并说明检索覆盖不全、台词是说法、旧动作不证明状态一直延续。`meta.history_recall_candidates/matches/selected/omitted` 记录本次合格候选、词法命中、实际展示及未展示数量，不包含不可见事件。若连覆盖说明都放不下，整个块省略，数量仍可观测。

### 2.3b 内心独白（`20-agents.md §5`）

`inner_monologue` 事件（受众只有作者席位）**不进段**：段是按 `(act, sub_channel)` 共享蒸馏的（D-017），混进只属于某一席位的念头会让每个角色的主段签名都不同、共享失效。`_load` 把它们分出来，只取本角色在血统上最近 `memory.inner_thoughts_limit` 条，作为 `fill_budget(inner_thoughts=...)` 的输入。装填结果进入 `HydratedContext.inner_thoughts`（原文，旧 → 新），`as_text()` 渲染为"【我心里想过】"块；它们也不进"本幕"块（否则会像说出口的话）。超预算先丢最旧的念头，记录 `inner_thoughts_truncated`；块标题、条目及分隔符一起计入 `tokens_by_block['inner_thoughts']`，`estimate` 同样计入这些输入。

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

class FactRetrievalIndex(Protocol):              # store；候选已经过知晓范围与血统过滤
    async def lexical_scores(self, query: str, fact_ids: Sequence[FactId], limit: int) -> Mapping[FactId, float]: ...
    async def vector_scores(self, query: Sequence[float], vectors: Mapping[FactId, Sequence[float]],
                            limit: int) -> Mapping[FactId, float] | None: ...

class CacheStore(Protocol):                      # store；键序列化为字符串，写操作自开短事务
    async def get(self, key: str) -> str | None: ...
    async def put(self, key: str, value: str, act_id: ActId | None = None) -> None: ...
    async def get_many(self, keys: Sequence[str]) -> Mapping[str, str]: ...
    async def put_many(self, values: Mapping[str, str], act_id: ActId | None = None) -> None: ...

class TokenCounter(Protocol):                    # llm
    def count(self, text: str, model_id: str) -> int: ...
```

归因采用 `CallContext(ModelAttribution)`：`world_id / channel_id / branch_id / act_id / run_id / seat_id / job_id / trace_id` 由调用方（`rehearsal`）传入，随每次蒸馏 / 独白 / 嵌入 / 压缩调用进入账本；`purpose` 由网关调用指定。跨包业务标识使用 `fireside_kernel.ids` 的对应 ID 类型。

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
    └── prewarm.py        预热执行，由 HTTP 手动定稿钩子调用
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

派生文本通过`Gateway.call`生成时，供应商明确报告`finish_reason=length`会触发现有一次输出修复，在同一输出上限内重新给出更短的完整结果；再次截断则失败并保留实际用量，不把失败文本写入蒸馏、独白或压缩缓存。已经成功的上游缓存保留。由于真实运行里出现过提供方未报告`length`而文本实际在句中断（残句被静默写入缓存）的样本，蒸馏、独白与压缩适配器在结束原因之外另加一层确定性的句末判定：剥掉成对的收尾引号/括号后，文本不以句读或省略号结尾即视为句中截断，在相同输出上限内做一次完整重写；重写仍不完整则以`E_MODEL_OUTPUT_INVALID`拒收，同样不写入缓存。末尾没有标点但内容合法的输出会因此多付一次重写调用，这是可接受的代价；该检查仍不保证语义无遗漏。拒收默认中止所在流程；`memory.derived_failure: fallback` 可改为降级——蒸馏回退段原文、独白回退蒸馏文本、压缩回退原文拼接（全部为逐字来源文本，保真不变、记忆质量降级），回退文本同样入缓存。网关一个可用模型都没有（例如 Agent 全走 SDK harness、没配钥匙）也按同一策略回退：缓存键的模型 id 记为 `fallback:raw`，回退原文不与正式蒸馏共用键，配好提供方后自然重算；嵌入不回退（检索自行退回词法）。生产提示/缓存版本由配置版本、`event-semantics-v2`、`complete-text-v1`与`sentence-end-v1`组合，升级后旧派生缓存（含此前静默截断的行）自然失效、首次使用重新计算，旧行和嵌入缓存不删除。

蒸馏提示先通读全段、选择新增信息和关键状态变化，保留说法归属、不确定性、承诺条件及物件/人物位置，合并重复问答与无信息增量的动作。提示包含配置的输出上限，以约一半tokens为软篇幅目标；不裁剪输入或输出，也不增加配置额度。蒸馏版本另追加`distill-budget-v1:max{distill_max_tokens}`，对应的独白缓存随蒸馏key一并失效；相同新输入第二次命中缓存。提示目标不是无损压缩或成功保证，真实语义需按原文另验。

独白和压缩分别追加`monologue-budget-v1:max{monologue_max_tokens}`、`compact-budget-v1:max{compact_max_tokens}`，使调整输出额度能重新生成对应派生物，而不是继续命中旧额度结果。压缩版本同时用于历史块和当前幕稍早事件。升级后旧key保留，上游蒸馏不因独白或压缩的额度变化而重算；相同新配置仍复用缓存。默认额度维持600/600/800，版本变化不改变请求额度、原事件或共享/权限规则。

### 4.3 已知设定检索与排序

角色看不到方向，查询串只能由**角色可见**的材料构造：

```
query_text = prof.motivation + "\n" + join(text of last 8 events in cur)      # cur 为空时用最近一段的独白
```

排序：
1. **自身设定优先**：`structured.subject == entity ∨ object == entity` 的设定固定排前（按 born_depth 降序）。
2. 其余按相关度：有 `Embedder` → 余弦（查询与 `statement` 的向量，`EmbedKey` 缓存）；否则 `LexicalSearch.rank()`（FTS5 BM25，查询词 = 最近事件中出现的实体名 / 别名 + 动机名词）。
3. 平局按 `fact_id` 字典序（确定性）。

**当前实现**：已知 fact 先经知晓范围与血统过滤，再交给 `store.SqlFactRetrievalIndex`。词法路径使用真实 `facts_fts` / FTS5 BM25，已知 ID 条件在 `LIMIT` 之前；查询词按字面量引用，不解释用户输入的 FTS 运算符。嵌入路径批量读写缓存，只计算缺失向量；安装 `vector` extra（`sqlite-vec >=0.1.6,<0.2`）后，在工作线程建立仅含本次已知候选的内存 `vec0` 表，执行 cosine KNN，连接关闭即销毁。未安装或扩展失效时，回退为已知候选上的 Python 余弦；嵌入不可用则回退 FTS，FTS 无命中或失效时使用词项重合。`retrieval_top_k` 缺省 256；自身设定始终另行保留。

FTS查询先按首次出现顺序去重，再限制为最多128个唯一词项，避免重复前缀挤掉后续有效词；中文trigram、Latin词项和字面量转义规则不变。

历史原文另走本地词法检索：从同一受众/血统/截止筛选结果中取过去幕的speech、action、narration和adjudication_result，排除当前幕、内心和导演指令。查询仍来自角色动机及当前幕最近事件；没有当前事件时沿用最近记忆块，不另调模型改写。作者姓名和原文共同匹配，按词项重合除以候选词项数量平方根排序，仅取正分；同分依原序，按事件ID去重，选中后恢复时间顺序。不同ID的同文事件保留为不同发生记录。默认 `history_recall_tokens=2048`、`history_recall_limit=12`；token额度为0时关闭。词法命中只表示文字有关，长查询可能命中全部历史，不代表片段有用、摘要遗漏被补齐或角色正确使用。

`test_retrieval_index.py` 以真实 FTS 触发器与 sqlite-vec 0.1.9 验证 5000 条公共设定及一条其他角色秘密：完整 `hydrate` 计时包含读取候选、过滤、向量缓存、候选装表、检索和预算装填。2026-10-05 本机离线观测：FTS 冷 / 热为 0.298 / 0.063 秒，128 维 native KNN 冷 / 热为 1.869 / 0.146 秒；Python 分配峰值分别 12.4 / 19.1 MB，进程 RSS 高水位增量约 24.8 / 48.9 MB。冷路径使用确定性向量替身，这些数值不包含真实嵌入服务延迟，也不证明相关度质量；热路径确认 5001 个向量缓存命中且零模型调用。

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
  7 inner_thoughts  本角色最近念头；标题、条目与分隔符一起计数
超出处理（依次）：
  0. 先丢最旧的 inner_thoughts，meta.truncated += 'inner_thoughts_truncated'
  a. 丢弃 far blocks 中最旧的，直到能放下；被丢弃的连续区间用 Compactor 压成一块（CompactKey 幕区间），再尝试放入
  b. 仍超出：把 near blocks 由独白降级为蒸馏原文（distilled），再降级为一起压缩
  c. 仍超出：截 known_facts（保留自身设定）
  d. 仍超出（当前幕原文本身已超预算）：把当前幕最早的若干回合压成一块（键带 content_hash），meta.truncated += 'current_act_compacted'
```

内心独白不在装填后追加；它与各块一起参与 `fits()`、降级和最终统计。`test_inner_thoughts_share_budget_estimate_and_remain_seat_scoped` 覆盖低预算截断、`estimate` 零调用、统计一致与其他席位念头隔离。

`fits()`与`HydratedContext.as_text()`共用完整块渲染，计入所有标题和分隔符。`tokens_total`是完整渲染文本的本地token估算；`tokens_by_block`保留内容分项，以`serialization_adjustment`记录序列化和分词边界差额，差额可为负，各项之和与总量一致。当前生产计数器采用字符经验值，不是供应商精确tokenizer。

基底装填结束后，历史原文补充只使用剩余额度，同时满足自身块上限与完整上下文上限；只保留完整事件，过长条目跳过后继续尝试下一条，不为补充裁掉基底内容或触发压缩。未放下的词法命中记录`history_recall_omitted`，不剪断原话。补充不改派生缓存键、不生成事实、不新增检索模型调用；演员/独白输入变长仍可能增加费用。不可缩的档案或单条当前事件仍可能使基底超限，保留`over_budget`且省略补充；完整模型请求还包括系统指令、工具、输出额度等，由Gateway既有请求预算另行检查。

`meta.truncated` 记录每一步降级；AC-MEM-05 的测试场景保证当前幕原文能放下，验证 a–c 的顺序与"当前幕不截断"。

### 4.5 estimate（零模型调用）

对 `hydrate` 的输入集合走同样的分段，但只查 `CacheStore` 是否命中，并用 `TokenCounter` 估算：`pending_distills` = 未命中段数；`pending_monologues` = 未命中独白数；`est_tokens`包含完整渲染开销，未生成独白内容用原文token × 0.3估。历史补充只使用估计剩余额度；若回退查询依赖尚未生成的独白，预留补充上界，不伪造查询或命中结果。`pending_compacts`仅由基底估计判断，不因补充额度虚增。全程零模型调用，供`rehearsal.Quote`使用，不等于实际供应商用量。

### 4.6 prewarm

HTTP 手动定稿成功后，路由调用 `Container.after_commit(X)`，后台任务对 X 的每个段执行蒸馏（使用定稿可见子集签名），对每个成员做独白。这样开下一幕时首个 hydrate 命中缓存。可用 `settings.memory.prewarm = false` 关闭；失败只记日志（不影响定稿）。当前实现没有 `ActCommitted` 到此钩子的订阅，`AdvanceExecutor` 与 CLI bench 不调用此钩子，其派生记忆由回合同步 hydrate 生成。预热账本带 world / channel / branch / act 归因，是独立任务费用，不附到已结束 run 的用量快照。

### 4.7 hydration 保真度钩子（bench）

`HydrationService.hydrate` 返回的 `meta` 与 `as_text()` 供 `cli bench` 逐回合记录。`hydration-fidelity` 安装两个隔离副本，使用相同固定方向：A 走正常 hydration；B 使用 `fireside_cli.bench_observations` 的专用 harness，传入该席位完整可见的血统原文及自身念头，跳过派生记忆模型和预算截断。B 仍使用受众与知晓范围查询，其他人的私聊、念头、秘密事实不会进入输入。逐幕比较总结候选的结构化状态集合，以实体名归一化跨副本 ID；不自动采纳候选。此对照模拟完整可见对话输入，并非 SDK 持久会话；memory 生产服务不持有 bench 状态。

B组已包含完整原文，不叠加历史检索补充；仍按自己的完整渲染独立计数。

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
| 席位中途加入私聊 | 只看到加入后的事件（受众写入时快照，D-006）；`visible_events` 返回该席位的子集，`Segment` 由该子集构造。草稿及定稿均使用完整可见子集内容签名，共享仅在实际输入相同的成员间发生 |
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
| — | `test_retrieval_index.py`：真实 BM25 与 native KNN 的候选隔离；5000 fact 冷 / 热完整 hydration 及内存上限 | I |
| — | `test_inner_thoughts_share_budget_estimate_and_remain_seat_scoped`：内心独白共用预算、估算计入且席位隔离 | I |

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
