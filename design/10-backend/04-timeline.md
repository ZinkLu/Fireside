# 04 · timeline（幕树 · 平行线 · 正传）

| | |
|---|---|
| **包名** | `fireside-timeline` / `fireside_timeline` |
| **允许依赖** | `fireside_kernel` |
| **守护的不变式** | INV-6（定稿即不可变 / tip 只前移）、INV-7（血统是缓存键的基础） |
| **相关决策** | ADR-0001、D-003、D-009（分支级并发的前提）、D-014（整理草稿也是草稿） |
| **相关待决** | Q-001（第三条线的确认 UX） |

## 1. 职责与边界

timeline 是 ADR-0001 "git 对象模型、不是 git 文件存储"的落地：**幕 = commit，平行线 = ref，正传 = 指针**。它只管三样东西——幕树的形状、每条分支指向哪个 tip、哪条分支是正传——以及在这三样东西上的查询（血统、分岔点、子树、按深度取幕）。

| 做 | 不做 |
|---|---|
| Act 的结构字段（父指针、深度、所属分支、状态、场次页头）与状态机 `draft → committed \| discarded` | 不存幕的内容：方向、在场、总结、用量在 `rehearsal.ActRecord`（D-003） |
| Branch 的创建、tip 前移、草稿占位、正传指针 | 不存事件：事件在 `channel`，以 `act_id` 归属 |
| `commit` 的**结构部分**：前置校验、条件更新、状态翻转、发布 `ActCommitted` | 不编排定稿的副作用（关子 channel、物化候选）——那是 `rehearsal.CommitAct` 在同一写事务内先做的事（§4.3 分工） |
| 并行上限检查（通过策略端口取上限） | 不知道并行推进的成本；报价在 `rehearsal` / `llm` |
| `lineage` / `fork_point` / `subtree` / `act_at_depth` 查询，并以 `LineageProvider` 的形状被 `world` `channel` `memory` `insight` `export` 消费 | 不 import 任何其他领域包 |

**ADR-0001 推论在本包的落点**

| ADR 推论 | 落点 |
|---|---|
| 幕定稿后不可变；`parent_act_id` 连成树，无 merge ⇒ 树非 DAG | `Act.parent_act_id` 单值；没有任何用例接受两个父；store 触发器禁止改 committed 幕 |
| 分支 = 可移动指针，开分支 O(1) 零拷贝 | `BranchFrom` 只写一行 `branches` |
| 正传 = channel 上的一个指针；番外 = 未被正传指向的分支 | `Timeline.canon_branch_id`；"番外"是派生的展示状态 |
| 幕号退化为树深度，仅展示用 | `Act.depth`；两条线可各有"第九幕" |
| 剧本导出以 branch 为单位 | `export` 用 `Lineage(branch.tip)` |
| 缓存按 `act_id` 做键、跨分支共享分岔点之前的部分 | 本包保证 committed 幕的 `lineage` 结果永不改变 |

## 2. 领域模型

实体以 `00-foundation/03-domain-model.md §5` 为准。本模块特有的规则：

### 2.1 结构不变量（每次写操作后必须成立，属性测试 T-TLN-06 直接断言）

1. `∀ act: status = committed ⇒ parent 为 null 或 parent.status = committed`（草稿只能挂在 committed 幕之后）。
2. `∀ branch: draft_act_id ≠ null ⇒ draft.parent_act_id = branch.tip_act_id ∧ draft.status = draft ∧ draft.branch_id = branch.id`。
3. `∀ branch: tip_act_id ≠ null ⇒ tip.status = committed`。
4. `∀ act: depth = (parent 为 null ? 1 : parent.depth + 1)`。
5. 每条 branch 至多一个草稿；每个草稿恰属于一条 branch。
6. `canon_branch_id` 指向本 channel 的一条 branch。
7. `status = discarded` 的幕不是任何幕的父、不是任何 tip / draft。

### 2.2 "森林"而非"树"的一个角落

`redraft(X)` 在 `X.depth = 1`（首幕）时，`X.parent_act_id = null`，于是新分支 `tip = null`、新草稿是**第二个根**。这是合法的用户意图（"第一幕换个开场"），因此 timeline 在数据上是**森林**：

- `Timeline.root_act_id` 记录**第一个**根（书房 / 平行线页的默认锚点）；`TimelineQuery` 额外返回 `roots[]`（所有 `parent = null ∧ status = committed` 的幕）。
- 不同根下的两幕 `fork_point = null`；`insight.compare` 对此返回 `E_VALIDATION`（"这两条线没有共同的起点"）。
- 除此之外所有算法不受影响（`lineage` 就是到各自根为止）。

### 2.3 Branch 的"活动"含义

`status = active` 是用户可改的标记（`abandoned` = 明确放下）。并行上限只数 `active` 分支（含正传）——这是 PRD §8.3 "显示代价、默认引导收敛"的最简实现。在 `abandoned` 分支上再开草稿视为重新激活，同样受上限约束（§4.5）。

## 3. 端口

### 3.1 依赖

```python
class TimelineRepository(Protocol):
    def get(self, channel_id: ChannelId) -> Timeline | None: ...
    def add(self, t: Timeline) -> None: ...
    def save(self, t: Timeline) -> None: ...

class ActRepository(Protocol):
    def get(self, act_id: ActId) -> Act | None: ...
    def add(self, act: Act) -> None: ...
    def update_draft_meta(self, act_id: ActId, *, title: str | None, scene: Scene | None) -> Act: ...
    def mark_committed(self, act_id: ActId, at: datetime) -> bool: ...        # UPDATE … WHERE status='draft'，返回是否命中
    def mark_discarded(self, act_id: ActId) -> bool: ...
    def lineage(self, act_id: ActId) -> Sequence[Act]: ...                     # 递归 CTE，[root … act]
    def subtree(self, act_id: ActId) -> Sequence[Act]: ...                     # 后代（不含自身），排除 discarded
    def by_channel(self, channel_id: ChannelId, *, include_discarded: bool) -> Sequence[Act]: ...
    def roots(self, channel_id: ChannelId) -> Sequence[Act]: ...

class BranchRepository(Protocol):
    def get(self, branch_id: BranchId) -> Branch | None: ...
    def add(self, b: Branch) -> None: ...
    def save(self, b: Branch) -> None: ...                                       # name / status
    def by_channel(self, channel_id: ChannelId) -> Sequence[Branch]: ...
    def count_active(self, channel_id: ChannelId) -> int: ...
    def set_draft(self, branch_id: BranchId, act_id: ActId | None, *, expected: ActId | None) -> bool: ...
    def advance_tip(self, branch_id: BranchId, *, expected_tip: ActId | None,
                    new_tip: ActId, expected_draft: ActId) -> bool: ...        # 条件更新，见 §4.3

class ParallelLimitPolicy(Protocol):    # server 组装：channel.settings.parallel_limit ?? policy.parallel_limit
    def limit_for(self, channel_id: ChannelId) -> int: ...
```

另需 `Clock`、`EventBus`。

### 3.2 提供

| 用例 | 签名（简） | 发布 | 端点 |
|---|---|---|---|
| `EnsureTimeline` | `(channel_id) → Timeline`：建 `Branch(name="正传", tip=null, forked_from=null)` 并设为 canon；幂等 | — | 由 `POST /channels` 的组合层在同一写事务内调用 |
| `OpenDraft` | `(branch_id, title?, scene?, force=False, reason: rehearsal \| tidy = rehearsal) → Act(draft)`；`reason` 原样带入 `ActOpened`，供 rehearsal 为整理草稿建 `ActRecord(kind=tidy)`（D-014） | `ActOpened(reason)` | `POST /branches/{id}/acts`（rehearsal 用例内部调用）；`curation` 的 Pick / 迟采纳以 `reason=tidy` 调用 |
| `UpdateDraftMeta` | `(act_id, title?, scene?)`；非草稿 `E_ACT_NOT_DRAFT` | — | `PATCH /acts/{id}` 的 title / scene 部分 |
| `Commit.check` / `Commit.apply` | 见 §4.3 | `ActCommitted` | `POST /acts/{id}/commit`（rehearsal.CommitAct 编排） |
| `Discard` | `(act_id)`：`status = discarded`，清 `branch.draft_act_id` | `ActDiscarded` | `DELETE /acts/{id}`（rehearsal.DiscardAct 先清事件） |
| `BranchFrom` | `(act_id, name?, force=False) → Branch` | `BranchCreated` | `POST /channels/{id}/branches` |
| `Redraft` | `(act_id, name?, force=False) → (Branch, Act)` | `BranchCreated` `ActOpened` | `POST /acts/{id}/redraft`（rehearsal 再预填方向） |
| `SetCanon` | `(channel_id, branch_id)` | `CanonChanged` | `PUT /channels/{id}/canon` |
| `RenameBranch` / `MarkAbandoned` / `Reactivate` | `(branch_id, …)` | — | `PATCH /branches/{id}` |
| `Lineage` | `(act_id) → Sequence[Act]`；同时以 `LineageProvider` 形状暴露 `lineage_ids` / `depth_of` | — | `GET /branches/{id}/lineage`（server 先取 draft ?? tip） |
| `ForkPoint` | `(a, b) → Act \| None` | — | 供 insight |
| `Subtree` | `(act_id) → Sequence[Act]` | — | 供平行线页"之后的幕原样留作番外"提示 |
| `ActAtDepth` | `(branch_id, depth) → Act \| None`（沿 `draft ?? tip` 的血统） | — | 供 insight |
| `TimelineQuery` | `(channel_id) → TimelineStructure{ canon_branch_id, roots[], branches[], acts[] }`（不含 discarded） | — | `GET /channels/{id}/timeline`（server 合并 `rehearsal` 的 `is_key_act` / `usage` / `has_draft` 成 `TimelineView`） |

## 4. 内部结构与算法

```
fireside_timeline/
├── domain/
│   ├── act.py         Act, Scene, ActStatus
│   ├── branch.py      Branch, BranchStatus
│   ├── timeline.py    Timeline
│   ├── tree.py        纯函数：lineage / fork_point / depth / subtree（输入为内存中的 act 映射，供属性测试）
│   ├── invariants.py  §2.1 七条不变量的检查器（测试与 debug 断言用）
│   ├── events.py      ActOpened, ActCommitted, ActDiscarded, BranchCreated, CanonChanged
│   └── ports.py
└── application/
    ├── setup.py       EnsureTimeline
    ├── drafts.py      OpenDraft, UpdateDraftMeta, Discard
    ├── commit.py      Commit(check, apply)
    ├── branches.py    BranchFrom, Redraft, SetCanon, RenameBranch, MarkAbandoned, Reactivate
    └── queries.py     Lineage(+LineageProvider 适配), ForkPoint, Subtree, ActAtDepth, TimelineQuery
```

### 4.1 血统与分岔点（`domain/tree.py`）

```python
def lineage(acts: Mapping[ActId, Act], act_id: ActId) -> list[Act]:
    out = []
    cur = acts[act_id]
    while cur is not None:
        out.append(cur)
        cur = acts[cur.parent_act_id] if cur.parent_act_id else None
    return out[::-1]                                  # [root … act]

def fork_point(acts, a: ActId, b: ActId) -> Act | None:   # 用深度做 LCA，O(depth)
    x, y = acts[a], acts[b]
    while x.depth > y.depth: x = acts[x.parent_act_id]
    while y.depth > x.depth: y = acts[y.parent_act_id]
    while x.id != y.id:
        if x.parent_act_id is None: return None       # 不同根（§2.2）
        x, y = acts[x.parent_act_id], acts[y.parent_act_id]
    return x
```

store 侧 `ActRepository.lineage` 用 `WITH RECURSIVE` 一次取回；application 的 `Lineage` 直接用仓储结果，`tree.py` 的纯函数用于测试与 `TimelineQuery` 已加载全树时的内存计算。`depth(act) = len(lineage(act))`（首幕 = 1）。

### 4.2 开草稿

```
OpenDraft(branch_id, title?, scene?, force, reason="rehearsal"):
  b = get(branch_id) or E_NOT_FOUND
  if b.draft_act_id: E_DRAFT_EXISTS {draft_act_id}
  if b.status == abandoned:                       # 重新激活视同新增一条活动线
      if count_active(channel) >= limit_for(channel) and not force: E_PARALLEL_LIMIT {active, limit}
      b.status = active
  tip = get(b.tip_act_id) if b.tip_act_id else None
  act = Act(id=new_id("act"), channel_id=b.channel_id, parent_act_id=tip.id if tip else None,
            depth=(tip.depth + 1) if tip else 1, branch_id=b.id, status=draft, title=title, scene=scene)
  add(act); set_draft(b.id, act.id, expected=None) or E_DRAFT_EXISTS   # 条件更新防双开
  publish ActOpened(act, reason)
```

### 4.3 定稿：`Commit.check` / `Commit.apply` 与 rehearsal 的分工

定稿是跨上下文的编排，**编排者是 `rehearsal.CommitAct`**，timeline 只提供两步原语，全部在同一写事务（`transaction_scope()`，`BEGIN IMMEDIATE`）内：

```
rehearsal.CommitAct(act_id):                      # 一个事务
  timeline.Commit.check(act_id)                   # ① 结构前置，快速失败，不留副作用
  rehearsal: 无活动 run 否则 E_RUN_ACTIVE；summary ≠ null 否则 E_SUMMARY_REQUIRED
  channel.CloseAllOpenSubChannels(act_id)         # ② 降级摘要落公屏
  curation.MaterializeDecisions(act_id)           # ③ adopted → Fact(born_act_id=act)；take_new → 终止
  timeline.Commit.apply(act_id)                   # ④ tip 前移、状态翻转、ActCommitted
```

```
Commit.check(act_id):
  act = get(act_id) or E_NOT_FOUND
  if act.status != draft: E_ACT_NOT_DRAFT
  b = get(act.branch_id)
  if b.tip_act_id != act.parent_act_id: E_TIP_MOVED
  if b.draft_act_id != act.id: E_INTERNAL("draft pointer mismatch")     # 不变量 2 被破坏

Commit.apply(act_id):
  act, b = 同上再读一次（同一事务内，仍持写锁）
  ok = advance_tip(b.id, expected_tip=act.parent_act_id, new_tip=act.id, expected_draft=act.id)
       # UPDATE branches SET tip_act_id=:new, draft_act_id=NULL
       #  WHERE id=:b AND tip_act_id IS :expected_tip AND draft_act_id = :expected_draft
  if not ok: E_TIP_MOVED
  if not mark_committed(act.id, now):  E_ACT_NOT_DRAFT               # UPDATE acts … WHERE status='draft'
  if act.parent_act_id is None and timeline.root_act_id is None: timeline.root_act_id = act.id
  publish ActCommitted(act)
```

关于并发的诚实说明：因为"每条分支至多一个草稿"（不变量 5），在正常流程里 `tip ≠ parent` **不可达**——tip 只能被本草稿自己的定稿推进。`E_TIP_MOVED` 是纵深防御：条件更新把不变量下沉到 SQL，即便未来出现多进程或多草稿也不会静默破坏树。可达的并发场景是**同一草稿被双击提交**：两个事务串行化后，后者在 `check` 处得到 `E_ACT_NOT_DRAFT`（AC-TLN-02 的"恰一成功"由此保证）。

### 4.4 弃稿

```
Discard(act_id):
  act = get(act_id); if act.status != draft: E_ACT_NOT_DRAFT
  b = get(act.branch_id)
  mark_discarded(act.id); set_draft(b.id, None, expected=act.id)
  publish ActDiscarded(act)
```

事件、子 channel、候选、批注的清理由 `rehearsal.DiscardAct` 在调用本用例之前完成（channel.`DeleteDraftEvents` + `DeleteDraftSubChannels`）。`discarded` 幕保留行（账本与日志引用它），`TimelineQuery` 不返回。

### 4.5 开平行线与"回到这里换一条路"

```
BranchFrom(act_id, name?, force):
  act = get(act_id); if act.status != committed: E_VALIDATION("只能从已定稿的幕开平行线")
  n = count_active(act.channel_id); lim = limit_for(act.channel_id)
  if n >= lim and not force: E_PARALLEL_LIMIT {active: n, limit: lim}
  b = Branch(id=new_id("brn"), channel_id=act.channel_id, name=name or 默认名, tip_act_id=act.id,
             forked_from_act_id=act.id, draft_act_id=None, status=active)
  add(b); publish BranchCreated(b)

Redraft(act_id, name?, force):
  act = get(act_id); if act.status != committed: E_VALIDATION
  parent = get(act.parent_act_id) if act.parent_act_id else None
  b = _branch_from_parent(parent, channel=act.channel_id, name or f"{act.title or f'第{act.depth}幕'} · 另一种可能", force)
      # parent 为 None 时：tip=None, forked_from=None（§2.2 第二个根）
  draft = OpenDraft(b.id)                      # 已通过上限检查，不重复计数
  return b, draft                              # rehearsal 随后把 act 的方向预填进新草稿的 ActRecord
```

默认名：`BranchFrom` 取 `f"自第{act.depth}幕"`，用户随时改。上限用 `count_active`（含正传）；`force=true` 对应界面"开第三条时先问一次"（Q-001）。

### 4.6 正传与分支标记

```
SetCanon(channel_id, branch_id):  b.channel_id == channel_id else E_VALIDATION; timeline.canon = b.id; publish CanonChanged
MarkAbandoned(branch_id):         if branch 是 canon: E_VALIDATION("先定另一条为正传")；有草稿时允许（草稿保留）
Reactivate(branch_id):            走 §4.2 同样的上限检查
RenameBranch(branch_id, name):    非空、同 channel 内不重名
```

### 4.7 结构视图

`TimelineQuery(channel_id)` 一次读出 `by_channel(include_discarded=False)`、`by_channel branches`、`Timeline`，返回：

```
TimelineStructure {
  canon_branch_id, root_act_id, roots: [act_id],
  branches: [Branch],
  acts: [{ id, parent_act_id, depth, branch_id, status, title, scene, committed_at }]
}
```

平行线页的轨道图布局是前端纯函数（`@fireside/domain.layoutTrackGraph`），输入就是这个结构 + rehearsal 合并进来的 `is_key_act`。过场幕折叠（"第四至七幕"）也是前端的事：无分岔且非命门的连续幕。

## 5. 关键流程

### 5.1 定稿（四步分工）

```mermaid
sequenceDiagram
  autonumber
  participant API as server
  participant RH as rehearsal.CommitAct
  participant TL as timeline.Commit
  participant CH as channel
  participant CU as curation
  API->>RH: commit(act)  [BEGIN IMMEDIATE]
  RH->>TL: check(act)
  TL-->>RH: ok / E_ACT_NOT_DRAFT / E_TIP_MOVED
  RH->>RH: 无活动 run？有总结？
  RH->>CH: CloseAllOpenSubChannels(act)
  RH->>CU: MaterializeDecisions(act)
  RH->>TL: apply(act)
  TL->>TL: advance_tip 条件更新 → mark_committed
  TL-->>RH: ActCommitted
  API-->>API: COMMIT → EventBus 派发 → SSE act.committed
```

### 5.2 回到这里换一条路

```mermaid
flowchart LR
  X[定稿幕 X depth=d] -->|Redraft| P{X.parent?}
  P -- 有 --> B1[Branch tip=parent forked_from=parent]
  P -- 无 --> B2[Branch tip=null → 第二个根]
  B1 & B2 --> L{count_active ≥ limit?}
  L -- 是且非 force --> E[E_PARALLEL_LIMIT]
  L -- 否 --> D[OpenDraft depth=d]
  D --> R[rehearsal 预填 X 的方向]
```

### 5.3 幕树示意（对应原型平行线页）

```mermaid
flowchart TB
  a1[第1幕] --> a2[第2幕] --> a3[第3幕 钥匙] --> a7[…第7幕] --> a8[第8幕 命门]
  a8 --> a9[第9幕 对质] --> a10[第10幕 火] --> a11[第11幕 空屋] --> a12[第12幕 档案房]
  a8 --> b9[第9幕 不动声色] --> b10[第10幕 码头] --> b11[第11幕 复刻]
  classDef canon stroke:#222,stroke-width:2px
  classDef alt stroke:#334,stroke-dasharray:0
  class a1,a2,a3,a7,a8,a9,a10,a11,a12 canon
  class b9,b10,b11 alt
```

正传分支 `tip = a12`；平行线 `tip = b11, forked_from = a8`；`fork_point(a12, b11) = a8`；`act_at_depth(平行线, 10) = b10`。

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 对 committed / discarded 幕 `OpenDraft` 之外的草稿操作 | `E_ACT_NOT_DRAFT` |
| 从草稿幕开分支 / redraft | `E_VALIDATION`（提示先定稿） |
| 分支已有草稿再 `OpenDraft` | `E_DRAFT_EXISTS`，响应附现有草稿 id，前端直接跳转 |
| 同一草稿并发双提交 | 后者 `E_ACT_NOT_DRAFT`（§4.3） |
| `advance_tip` 影响行数为 0 | `E_TIP_MOVED`（不变量 2 / 3 被外部破坏的兜底） |
| 首幕 redraft | 产生第二个根（§2.2）；`TimelineQuery.roots` 多于一个 |
| 不同根的两幕求 `fork_point` | `None`；调用方（insight）转为 `E_VALIDATION` |
| 把正传标为 `abandoned` | `E_VALIDATION`；先 `SetCanon` 别的分支 |
| 在 `abandoned` 分支开草稿 | 视为重新激活，受上限约束（§4.2） |
| 并行上限被 channel 设置改小到低于当前活动数 | 不回收；只影响新开 / 重激活 |
| 空 channel（尚无任何幕）请求 lineage / timeline | 空血统；`TimelineStructure.acts = []`，`roots = []` |
| 进程重启时存在草稿 | 草稿本身无需恢复；run 恢复由 store / rehearsal 处理（AC-STO-06） |
| 深度很大（数百幕）的递归 CTE | SQLite 递归 CTE 对数百层无压力；`depth` 已物化，LCA 用深度对齐 O(depth) |
| 手工 SQL 改 committed 幕 | store 触发器 RAISE（INV-6，AC-STO-02） |

## 7. 验收与测试

对应验收：**AC-TLN-01 … AC-TLN-07**。守护不变式：INV-6（V-6a 触发器 + V-6b 并发提交）、INV-7（committed 幕的 lineage 永不变，是所有 `act_id` 键缓存的前提）。

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-TLN-01 | U | `OpenDraft`：parent = tip、depth = tip+1、首幕 depth = 1；二次开 `E_DRAFT_EXISTS` | AC-TLN-01 |
| T-TLN-02 | I | 同一草稿两个连接并发 commit：恰一成功、另一 `E_ACT_NOT_DRAFT`；`advance_tip` 在人为篡改 tip 后返回 `E_TIP_MOVED` | AC-TLN-02 |
| T-TLN-03 | I | 1000 条事件的幕 `BranchFrom`：事件表行数不变、耗时与事件数无关 | AC-TLN-03 |
| T-TLN-04 | U | `Redraft(X)`：新分支 tip = X.parent、草稿 depth = X.depth、X 及后代不变；首幕 redraft 产生第二根 | AC-TLN-04 |
| T-TLN-05 | P | 随机生成 200–1000 个幕的森林：`lineage` 首元素为根、末元素为自身、深度严格递增；`fork_point` 对称、是二者共同祖先、且最深；`depth = len(lineage)` | AC-TLN-05 |
| T-TLN-06 | P | 随机操作序列（开草稿 / 定稿 / 弃稿 / 分支 / redraft / 定正传 / 标番外）后 §2.1 七条不变量恒成立 | INV-6 |
| T-TLN-07 | U | `SetCanon` 只改指针；旧正传仍 `active`；标正传为 abandoned 报错 | AC-TLN-06 |
| T-TLN-08 | I | 上限 2：正传 + 1 条活动线时 `BranchFrom` → `E_PARALLEL_LIMIT`；`force` 成功；在 abandoned 分支 `OpenDraft` 同样受限 | AC-TLN-07 |
| T-TLN-09 | U | `ActAtDepth` 沿 `draft ?? tip`；越界返回 None | INS 依赖 |
| T-TLN-10 | I | `Commit.check` 失败不留副作用；`apply` 后 `TimelineStructure` 反映新 tip；`ActCommitted` 在事务提交后才派发 | AC-KER-02 |
| T-TLN-11 | U | `Discard` 清 `draft_act_id`，幕行保留且不出现在 `TimelineQuery` | AC-TLN-01 |
| T-TLN-12 | A | 包内无 import `fireside_channel` / `fireside_rehearsal`（import-linter 合同） | A2 / A5 |
