# 08 · curation（设定整理）

> 包名 `fireside-curation`，模块 `fireside_curation`。依赖：`kernel` `world` `channel` `timeline`（见 `00-foundation/04-architecture.md §3`）。守护：**INV-4**（只有 fact 与 event）、**INV-5**（归属看出处）、INV-6（定稿物化的不可变性，与 timeline 共同守护）。

## 1. 职责与边界

**一句话**：把"人对世界真值做决定"的全部用例集中在一个包里——采纳或丢弃设定候选、裁决冲突、把设定捡回另一条线、把只属于这次的设定收进世界、记录作者批注——并保证这些决定在幕定稿时以不可变记录物化。

| 它做 | 它不做（归谁）|
|---|---|
| 接收总结产出的候选草稿，推导 `author_role` / `default_layer` / `default_known_by`（纯函数，零 LLM）| 产生候选（`rehearsal` 的 SummaryAgent）|
| 结构冲突检测（单值谓词区间重叠）；可选的语义冲突检测（经端口）| 存 fact 本体与生效查询（`world`）|
| 记录草稿期的决策（采纳 / 丢弃 / 裁决），在定稿事务内物化为 `Fact` / `FactTermination` | 定稿本身的树操作与前置校验（`timeline` / `rehearsal.CommitAct`）|
| `pick`（捡回）/ `promote`（收进世界）；`revise` / `retract` 转交 `world` | 提醒、对照、诊断（`insight`）|
| 作者批注 `Annotation`（线头、备注）的增改查 | hydration 与导出（`memory` / `export` 只读它们各自需要的表）|

**与 world 的分工**：`world` 回答"什么是 fact、哪些 fact 在此刻生效"；`curation` 回答"人决定了什么、何时把决定写成 fact"。`world` 不知道候选、冲突、批注的存在。

**与 rehearsal 的分工**：`rehearsal` 在总结后调用 `RegisterCandidates`，在定稿事务内调用 `MaterializeAdopted`，在 redo / 弃稿时调用 `ClearActDecisions`；`curation` 不知道 run、方向、计划。

## 2. 领域模型

实体定义以 `00-foundation/03-domain-model.md` 为准（§3.3 Fact、§3.4 FactTermination、§6.6 FactCandidate、§6.7 Annotation、§7.1 Conflict）。本节只展开 curation 特有的值对象与存储细节。

### 2.1 CandidateDraft（输入值对象）

SummaryAgent 的产出，尚未落库：

| 字段 | 说明 |
|---|---|
| `statement` / `structured?` | 同 Fact |
| `gate1_reason` | 闸一理由（模型给出，人核）|
| `source_event_ids[]` | **必须非空**；空则该草稿被拒（记日志，不入库）|

`RegisterCandidates` 把它变成 `FactCandidate`：补 `author_role`、`default_layer`、`default_known_by`、`status`、`conflict_ids`。

### 2.2 决策载荷（Decision，存于候选行）

草稿期的决定**不立即产生 fact**，只记在候选上；定稿时物化。

| 字段 | 说明 |
|---|---|
| `decision.layer` | `world \| channel` |
| `decision.knowledge` | `{scope, known_by}`（缺省规则见 §4.2）|
| `decision.presentation` | `boxed \| gm_notes`（缺省由 scope 推导）|
| `decision.materialize_in_act_id` | 物化时的出生幕：草稿期 = 候选所在幕；定稿后的迟采纳 = 目标分支草稿（§4.5）|
| `decision.decided_at` | |
| `materialized_fact_id?` | 物化后回填；**幂等键** |

Conflict 同理：`resolution.{choice, resolved_at}` + `materialize_in_act_id` + `materialized_termination_id?`。

### 2.3 附加字段（本模块新增，对骨架为可选补充）

| 实体 | 字段 | 说明 |
|---|---|---|
| FactCandidate | `duplicate_of_fact_id?` | 与某条生效 fact 三元组**完全相同**：不是冲突，标为重复，界面缺省建议"只留这次 / 丢弃" |
| Conflict | `note?` | 语义冲突的模型理由（引用，非评分）|

### 2.4 何时产生 fact（时序模型）

| 操作 | fact 何时创建 | `born_act_id` | 可撤销方式 |
|---|---|---|---|
| Adopt（草稿期）| **定稿时**（MaterializeAdopted）| 候选所在幕 | 定稿前改决策 / Discard；redo 清空 |
| Adopt（幕已定稿，迟采纳）| 目标分支草稿定稿时 | 目标分支草稿（含自动整理草稿）| 弃掉该草稿 |
| Resolve(take_new) | 定稿时：新 fact + 既有 fact 的 `resolution` 终止 | 同上 | 同上 |
| Pick | **立即** | 目标分支草稿（无则自动开整理草稿，D-014）| 弃掉该草稿（删除出生于草稿的 fact）|
| Promote | **立即**，全局生效 | 原 fact 的 `born_act_id`（仅出处，D-027）| 对新 fact `retract` |
| Revise / Retract | 立即（委托 world）| — | 再次 revise |

## 3. 端口

### 3.1 依赖的端口（由 `store` / `world` / `timeline` / `channel` / 组装层实现）

```python
# fireside_curation/domain/ports.py
class CandidateRepository(Protocol):
    def add_many(self, items: Sequence[FactCandidate]) -> None: ...
    def get(self, candidate_id: CandidateId) -> FactCandidate: ...           # E_NOT_FOUND
    def list_for_act(self, act_id: ActId) -> Sequence[FactCandidate]: ...
    def list_to_materialize(self, act_id: ActId) -> Sequence[FactCandidate]: ...  # adopted ∧ materialize_in=act ∧ materialized_fact_id is None
    def save(self, item: FactCandidate) -> None: ...
    def delete_for_act(self, act_id: ActId) -> None: ...
    def reset_materialize_target(self, act_id: ActId) -> Sequence[FactCandidate]: ...  # 迟采纳指向被弃草稿 → 回到 pending

class ConflictRepository(Protocol):
    def add_many(self, items: Sequence[Conflict]) -> None: ...
    def get(self, conflict_id: ConflictId) -> Conflict: ...
    def list_open(self, channel_id: ChannelId) -> Sequence[Conflict]: ...
    def list_for_candidate(self, candidate_id: CandidateId) -> Sequence[Conflict]: ...
    def list_to_materialize(self, act_id: ActId) -> Sequence[Conflict]: ...      # take_new ∧ materialize_in=act ∧ 未物化
    def save(self, item: Conflict) -> None: ...
    def delete_for_act(self, act_id: ActId) -> None: ...

class AnnotationRepository(Protocol):
    def add(self, item: Annotation) -> None: ...
    def get(self, annotation_id: AnnotationId) -> Annotation: ...
    def list_for_channel(self, channel_id: ChannelId, status: str | None) -> Sequence[Annotation]: ...
    def save(self, item: Annotation) -> None: ...

# world 提供
class FactRepository(Protocol):
    def get(self, fact_id: FactId) -> Fact: ...
    def add(self, fact: Fact) -> None: ...
    def delete_born_in_draft(self, act_id: ActId) -> Sequence[FactId]: ...       # 仅草稿幕；定稿幕由触发器拒绝
class TerminationRepository(Protocol):
    def add(self, t: FactTermination) -> None: ...
    def delete_for_draft(self, act_id: ActId) -> None: ...
class EffectiveFactsQuery(Protocol):
    def effective(self, world_id: WorldId, channel_id: ChannelId, act_id: ActId) -> Sequence[Fact]: ...  # §11.2
class FactMutations(Protocol):                     # world 的应用服务，revise/retract 委托
    def revise(self, fact_id: FactId, statement: str, structured: Triple | None, act_id: ActId | None) -> Fact: ...
    def retract(self, fact_id: FactId, note: str | None) -> FactTermination: ...

# timeline 提供
class LineageProvider(Protocol):
    def lineage(self, act_id: ActId) -> Sequence[ActRef]: ...                  # ActRef{id, depth, status, branch_id, channel_id}
class BranchQuery(Protocol):
    def get(self, branch_id: BranchId) -> BranchRef: ...                        # BranchRef{id, channel_id, tip_act_id, draft_act_id, name}
class OpenDraft(Protocol):
    def __call__(self, branch_id: BranchId, reason: Literal["rehearsal", "tidy"]) -> ActRef: ...  # E_DRAFT_EXISTS
class ActQuery(Protocol):
    def get(self, act_id: ActId) -> ActRef: ...

# channel 提供
class EventLookup(Protocol):
    def get_many(self, event_ids: Sequence[EventId]) -> Sequence[EventView]: ...  # EventView{id, act_id, author, audience_seat_ids}
class SeatEntityResolver(Protocol):
    def entities_for_seats(self, seat_ids: Sequence[SeatId]) -> Mapping[SeatId, EntityId | None]: ...  # 驱动席 → None

# 可选语义冲突（组装层实现；缺省 Null）
class Retrieval(Protocol):
    def similar_facts(self, world_id: WorldId, text: str, k: int, candidate_fact_ids: Sequence[FactId]) -> Sequence[FactId]: ...
class SemanticConflictJudge(Protocol):
    def judge(self, candidate: FactCandidate, existing: Sequence[Fact]) -> Sequence[SemanticVerdict]: ...  # SemanticVerdict{existing_fact_id, reason}

class CurationRepos(TimelineRepos, ChannelRepos, Protocol):   # 仓储容器（D-056；取代旧 UnitOfWork）；store 的 SqlRepositories 实现
    @property
    def candidates(self) -> CandidateRepository: ...       # 另有 conflicts / annotations / entities / facts / terminations
    def collect(self, event: DomainEvent) -> None: ...      # 继承自 kernel.Repositories：当前事务内收集，提交后派发（05-cross-cutting §4）
```

> **依赖图约束**：`curation` 不 import `fireside_llm`。`SemanticConflictJudge` 的 LLM 实现（purpose `conflict_semantic`，受限输出 `{conflicts: [{existing_fact_id, reason}]}`）与 `Retrieval` 的嵌入实现放在组装层（`fireside_server` 的容器 / adapters 模块），`curation` 自带 `NullSemanticConflictJudge`（永不产生冲突）作为缺省。Q-007 缺省关闭语义检测。

### 3.2 提供的用例（`fireside_curation/application/`）

所有用例都是 `async def f(repos: CurationRepos, ...)`（下表省略首参 `repos`）；用例不开 / 不提交事务，事务边界在调用方（D-056）。"独立"= 路由在自己的 `@transaction` / `transaction_scope()` 里调用；"参与式"= 在调用方已开的事务内调用（嵌套 scope 并入外层）。

| 用例 | 签名 | 调用方 | 事务 |
|---|---|---|---|
| `RegisterCandidates` | `(act_id, drafts: Sequence[CandidateDraft]) -> Sequence[FactCandidate]` | `rehearsal.Summarize` | **参与式**：在调用方事务内（总结与候选原子落库）|
| `DetectConflicts` | `(act_id, candidates, effective) -> Sequence[Conflict]` | `RegisterCandidates` 内部；也可单独重跑 | 参与式 |
| `Adopt` | `(candidate_id, layer, knowledge=None, presentation=None) -> AdoptResult{candidate, draft_act: ActRef \| None, draft_opened: bool}` | `POST /candidates/{id}/adopt` | 独立 |
| `Discard` | `(candidate_id) -> FactCandidate` | `POST /candidates/{id}/discard` | 独立 |
| `Resolve` | `(conflict_id, choice) -> ResolveResult{conflict, candidate}` | `POST /conflicts/{id}/resolve` | 独立 |
| `MaterializeAdopted` | `(act_id) -> Materialized{facts, terminations}` | `rehearsal.CommitAct` 的定稿事务 | **参与式、幂等** |
| `ClearActDecisions` | `(act_id, *, keep_picked: bool) -> None` | `rehearsal.Redo`（`keep_picked=True`）/ 弃稿（`False`）| 参与式 |
| `Pick` | `(fact_id, target_branch_id) -> PickResult{fact, draft_act, draft_opened}` | `POST /facts/{id}/pick` | 独立 |
| `Promote` | `(fact_id, knowledge=None, presentation=None) -> Fact` | `POST /facts/{id}/promote` | 独立 |
| `Revise` / `Retract` | 薄封装，转交 `world.FactMutations` | `POST /facts/{id}/revise` · `/retract` | 独立 |
| `ListCandidates` / `ListOpenConflicts` | 查询 | `GET /acts/{id}/candidates` · `GET /channels/{id}/conflicts` | 只读 |
| `CreateAnnotation` / `UpdateAnnotation` / `ListAnnotations` | `(act_id, kind, text, refs)` / `(id, text?, status?, resolved_act_id?)` | `POST /acts/{id}/annotations` · `PATCH /annotations/{id}` · `GET /channels/{id}/annotations` | 独立 |

领域事件（提交后派发）：`CandidateDecided`（Adopt / Discard / Resolve）、`ConflictResolved`、`FactCreated`（Pick / Promote / Materialize）、`FactTerminated`（Promote / Materialize / Retract）、`ActOpened(reason="tidy")`（自动整理草稿）。

## 4. 内部结构与算法

```
fireside_curation/
├── domain/
│   ├── candidate.py        FactCandidate、CandidateDraft、Decision
│   ├── conflict.py         Conflict、ConflictKind、SINGLE_VALUED
│   ├── annotation.py       Annotation
│   ├── provenance_rules.py default_layer / default_known_by / default_knowledge（纯函数）
│   ├── structural.py       structural_conflicts()（纯函数）
│   └── ports.py
└── application/
    ├── register.py  adopt.py  resolve.py  materialize.py  clear.py  pick.py  promote.py  annotations.py  queries.py
    └── null_adapters.py    NullSemanticConflictJudge、NullRetrieval
```

### 4.1 出处 → 归属（闸二，INV-5，D-008）

```python
def author_role_of(evidence: Sequence[EventView]) -> AuthorRole:
    roles = {e.author.role_or_seat_kind for e in evidence}   # {"driver"} | {"seat"} | {"driver","seat"} | {"system"}
    if roles == {"driver"}:          return "driver"
    if "seat" in roles:              return "seat"            # 只要有席位参与，取保守方向（channel 层）
    raise CandidateRejected("system-only evidence")            # 降级摘要等系统事件不产生候选

def default_layer(author_role: AuthorRole) -> Layer:
    return "world" if author_role in ("driver", "importer") else "channel"

def default_known_by(evidence: Sequence[EventView], resolve: SeatEntityResolver) -> frozenset[EntityId]:
    seats = set().union(*(e.audience_seat_ids for e in evidence))
    return frozenset(v for v in resolve.entities_for_seats(sorted(seats)).values() if v)   # 驱动席映射为 None → 剔除
```

- 这条路径上**没有任何端口指向模型**（AC-CUR-01；测试 V-5b 用"调用即失败"的 `SemanticConflictJudge` 替身跑 `RegisterCandidates` 且语义检测关闭，证明零调用）。
- 错误方向保守：混合作者 → `seat` → channel 层 → 漏收可由 Promote 救济（PRD §7.1）。

### 4.2 采纳时的知晓者缺省（§11.9 `default_scope`）

| 决策层 | 候选 `author_role` | 缺省 `knowledge` | 缺省 `presentation` |
|---|---|---|---|
| world | driver | `{scope: common}`（驱动席可在采纳时改为 secret + known_by）| boxed |
| world | seat（采纳时上提）| `{scope: secret, known_by: default_known_by}` | gm_notes |
| channel | 任意 | `{scope: secret, known_by: default_known_by}` | gm_notes |

调用方传入的 `knowledge` / `presentation` 覆盖缺省；`presentation` 未传时由最终 `scope` 推导。

### 4.3 结构冲突检测（零 LLM，D-018）

```python
SINGLE_VALUED = {"located_in", "status_is"}       # 03-domain-model.md §10

def structural_conflicts(candidates, effective: Sequence[Fact]) -> tuple[list[Conflict], dict[CandidateId, FactId]]:
    index = {(f.structured.subject, f.structured.predicate): f for f in effective
             if f.structured and f.structured.predicate in SINGLE_VALUED}
    exact = {triple_key(f.structured): f.id for f in effective if f.structured}
    conflicts, duplicates = [], {}
    for c in candidates:
        if not c.structured: continue
        if triple_key(c.structured) in exact:                  # 完全相同 → 重复，不是冲突
            duplicates[c.id] = exact[triple_key(c.structured)]; continue
        if c.structured.predicate in SINGLE_VALUED:
            f = index.get((c.structured.subject, c.structured.predicate))
            if f and object_key(f.structured) != object_key(c.structured):
                conflicts.append(Conflict(kind="structural", candidate_id=c.id, existing_fact_id=f.id, act_id=c.act_id, ...))
    return conflicts, duplicates
```

- `effective` 取 `EffectiveFactsQuery.effective(world, channel, 草稿幕)`——草稿幕在血统集合 L 中（§11.2），因此同幕内 Pick 进来的 fact 也参与检测。
- `object_key`：实体宾语用 `ent_id`；字面量用 `normalize(literal)`（NFKC、去空白、全半角统一）。
- **候选之间**的单值矛盾不在此处产生 Conflict（Conflict 要求 `existing_fact_id`）；两条都保持 pending 让人看见，并在 §4.6 物化前置中拦截"两条都被采纳"。

### 4.4 语义冲突检测（可选，Q-007 缺省关）

```
if settings.semantic_conflicts:
  for c in candidates(未被结构冲突覆盖):
     ids = Retrieval.similar_facts(world, c.statement, k=8, candidate_fact_ids=[f.id for f in effective])
     verdicts = SemanticConflictJudge.judge(c, facts_by_id(ids))
     for v in verdicts (existing_fact_id ∈ ids):   # 引用不在检索集内 → 丢弃该 verdict（防幻觉）
        Conflict(kind="semantic", note=v.reason, ...)
```

模型只回答"哪些既有设定与之相抵、为何"，不打分；`note` 原文回显到界面"哪个作数"两侧的说明。

### 4.5 Adopt 的两条路径

```
Adopt(candidate, layer, knowledge?, presentation?):
  c = repo.get(candidate)
  if c.status == discarded or c.materialized_fact_id: raise E_CANDIDATE_DECIDED
  if c.status == conflicted and 存在 open 的 structural 冲突: raise E_VALIDATION("先裁决相抵的设定")   # 见 §6 语义误报
  act = ActQuery.get(c.act_id)
  if act.status == draft:
      target = act                                    # 草稿期：出生于本幕
  else:                                                # 迟采纳（幕已定稿）
      branch = BranchQuery.get(act.branch_id)          # 目标分支 = 候选所在幕的创建分支（其血统必含该幕）
      target, opened = ensure_draft(branch)            # 已有草稿 → 用之；否则 OpenDraft(branch, reason="tidy")
  c.decision = Decision(layer, knowledge or default_knowledge(...), presentation or derive(scope), materialize_in_act_id=target.id)
  c.status = adopted; repo.save(c); repos.collect(CandidateDecided(c))
  return AdoptResult(c, draft_act=target if 迟采纳 else None, draft_opened=opened)
```

- 允许对 **adopted 但未物化** 的候选再次 Adopt 以修改层 / 知晓者（"决策可改，物化不可改"）。
- 自动整理草稿：`OpenDraft(branch, "tidy")` 后发布 `ActOpened(reason="tidy")`，`rehearsal` 订阅并创建带**空总结**的 `ActRecord`（三项为空数组，在场沿用父幕），使其满足 §11.6 的 `E_SUMMARY_REQUIRED` 前置、可直接定稿。响应携带 `draft_act`，前端提示"已为你开了一幕整理草稿，定稿即生效"。

### 4.6 MaterializeAdopted（定稿事务内，幂等）

```
MaterializeAdopted(repos, act X):                    # 在定稿事务内
  cs = CandidateRepository.list_to_materialize(X)
  # 前置：待物化集合内部无单值谓词矛盾
  pairs = single_valued_contradictions(cs)            → 非空则 raise E_VALIDATION(details=pairs)，阻止定稿
  for c in cs:
      f = Fact(id=new_id("fct"), world_id, layer=c.decision.layer,
               channel_id = act.channel_id if layer == channel else None,
               born_act_id = X, statement=c.statement, structured=c.structured,
               knowledge=c.decision.knowledge, presentation=c.decision.presentation,
               provenance = Provenance(kind = "driver" if c.author_role == "driver" else "adopted",
                                       author_role=c.author_role, source_event_ids=c.source_event_ids,
                                       source_candidate_id=c.id))
      FactRepository.add(f); c.materialized_fact_id = f.id; save(c); repos.collect(FactCreated(f))
  for k in ConflictRepository.list_to_materialize(X):     # take_new 且未物化
      t = FactTermination(id=new_id("trm"), fact_id=k.existing_fact_id, act_id=X, cause="resolution", cause_ref=k.id)
      TerminationRepository.add(t); k.materialized_termination_id = t.id; save(k); repos.collect(FactTerminated(t))
```

- 幂等：以 `materialized_fact_id` / `materialized_termination_id` 为键，重复调用无副作用（定稿事务重试安全）。
- 物化后的 fact 出生于定稿幕，随即受 `store` 触发器保护（INV-6）。

### 4.7 Resolve

| choice | 候选 | 既有 fact | 备注 |
|---|---|---|---|
| `take_new` | `status = adopted`，`decision` 取缺省（层 = `default_layer`，可随后 Adopt 修改）| 定稿时 `resolution` 终止（`act_id = 冲突所在幕`）| 同一候选有多条冲突时，每条独立裁决；任一 `take_new` 即采纳 |
| `keep_existing` | 若无其他 open 冲突 → `discarded` | 不变 | |
| `both_as_claim` | 同上 | 不变 | 事件已是"声称"，不建第三类资产（INV-4）|
| `both_hold` | `status = adopted`（照常采纳） | 不变 | **仅 `kind = semantic`** 允许（误报救济）；结构冲突两者不可能同时成立 → `E_VALIDATION` |

已裁决再次裁决 → `E_CONFLICT_RESOLVED`。

### 4.8 Pick 与 Promote（§11.8）

```
Pick(f, B):
  branch = BranchQuery.get(B); target, opened = ensure_draft(branch)
  g = Fact(layer="channel", channel_id=branch.channel_id, born_act_id=target.id,
           statement/structured/knowledge/presentation 复制自 f,
           provenance=Provenance(kind="picked", author_role=f.provenance.author_role, source_fact_id=f.id))
  add(g); publish(FactCreated(g)); return PickResult(g, target, opened)

Promote(f, knowledge?, presentation?):
  if f.layer != "channel": raise E_FACT_NOT_CHANNEL_LAYER
  g = Fact(layer="world", channel_id=None, born_act_id=f.born_act_id,          # 仅出处（D-027）
           knowledge = knowledge or f.knowledge, presentation = presentation or f.presentation,
           provenance=Provenance(kind="promoted", author_role=f.provenance.author_role, source_fact_id=f.id))
  add(g); add(FactTermination(fact_id=f.id, act_id=None, cause="retract", note="promoted"))   # 避免双份生效
  publish(FactCreated(g)); publish(FactTerminated(...)); return g
```

- Pick 到**同一分支**（f 本就在其血统上生效）→ `E_VALIDATION`（无意义操作）。
- Pick 世界层 fact → `E_VALIDATION`（它已在所有线生效）。
- Promote 的 `retract` 终止是 `act_id = null` 的全局终止，因此原 channel 层 fact 在所有线上都让位给新的世界层 fact，`effective_facts` 不会出现双份。

### 4.9 ClearActDecisions

| 场景 | `keep_picked` | 动作 |
|---|---|---|
| redo（重推这一幕）| `True` | 删除本幕候选与冲突；把 `materialize_in_act_id = 本幕` 的**其他幕**迟采纳候选重置为 pending；保留出生于本草稿的 picked fact（它们是用户的整理，不是 run 的产物）|
| 弃稿（`DELETE /acts/{id}`）| `False` | 上述全部 + `FactRepository.delete_born_in_draft(act)` + `TerminationRepository.delete_for_draft(act)` |

## 5. 关键流程

### 5.1 总结 → 登记候选 → 冲突检测

```mermaid
sequenceDiagram
  autonumber
  participant RH as rehearsal.Summarize
  participant CU as curation.RegisterCandidates
  participant CH as channel.EventLookup
  participant W as world.EffectiveFactsQuery
  participant J as SemanticConflictJudge(可选)
  RH->>CU: RegisterCandidates(repos, act, drafts)
  CU->>CH: get_many(source_event_ids) → 作者与受众
  CU->>CU: author_role / default_layer / default_known_by（纯函数）
  CU->>W: effective(world, channel, 草稿幕)
  CU->>CU: structural_conflicts() → Conflict(structural) / duplicate_of
  opt settings.semantic_conflicts
    CU->>J: judge(candidate, top-k)
    J-->>CU: verdicts → Conflict(semantic)
  end
  CU-->>RH: candidates（status: pending | conflicted）
  Note over RH,CU: 同一写事务提交后派发 SummaryReady（rehearsal）
```

### 5.2 决策 → 定稿物化

```mermaid
sequenceDiagram
  autonumber
  participant UI as 总结浮层
  participant API as server
  participant CU as curation
  participant RH as rehearsal.CommitAct
  participant TL as timeline
  UI->>API: POST /candidates/{c}/adopt {layer: world}
  API->>CU: Adopt → decision 记录 → CandidateDecided
  UI->>API: POST /conflicts/{k}/resolve {choice: take_new}
  API->>CU: Resolve → 候选 adopted，冲突 resolved
  UI->>API: POST /acts/{a}/commit
  API->>RH: CommitAct(a)
  RH->>TL: 前置校验（tip、run、summary）
  RH->>CU: MaterializeAdopted(repos, a)
  CU-->>RH: facts[], terminations[]（或 E_VALIDATION：待物化集合内部矛盾）
  RH->>TL: status=committed, tip 前移
  Note over API: 提交后派发 ActCommitted / FactCreated / FactTerminated → SSE
```

### 5.3 无草稿时捡回设定（D-014）

```mermaid
sequenceDiagram
  autonumber
  participant UI as 对照页
  participant CU as curation.Pick
  participant TL as timeline
  participant RH as rehearsal(订阅 ActOpened)
  UI->>CU: POST /facts/{f}/pick {target_branch_id: 正传}
  CU->>TL: BranchQuery.get → draft_act_id = null
  CU->>TL: OpenDraft(正传, reason="tidy")
  CU->>CU: Fact(layer=channel, born_act_id=整理草稿) → FactCreated
  CU-->>UI: 201 {fact, draft_act, draft_opened: true}
  TL-->>RH: ActOpened(reason="tidy")（提交后）
  RH->>RH: 创建 ActRecord（空总结、在场沿用父幕）
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 候选草稿无证据事件 / 证据全为 `system` 事件 | 拒绝该条（不入库，记 warning）；不影响同批其他候选 |
| 证据事件跨幕（模型引用了上一幕的事件 id）| 只保留 `act_id = 本幕` 的证据；若因此为空 → 拒绝 |
| 候选三元组与生效 fact 完全相同 | `duplicate_of_fact_id`，status 仍 pending，界面标"已有" |
| 两条候选在单值谓词上互相矛盾 | 两条都 pending；若都被采纳，`MaterializeAdopted` 抛 `E_VALIDATION(pairs)` 阻止定稿，`capabilities.blockers` 回显 |
| 语义冲突**误报**（两条其实都成立）| `choice = both_hold`（既有保留 + 候选照常采纳，`03-domain-model.md §7.1`）；对结构冲突不可用 |
| 对 `conflicted`（含 structural）候选直接 Adopt | `E_VALIDATION`，提示先裁决 |
| 迟采纳的目标分支已被标 `abandoned` | 仍允许（番外可继续整理）；界面提示 |
| 迟采纳时目标分支已有他人（自动推进）在跑的草稿 | 决策挂到该草稿；run 不受影响；定稿时一并物化 |
| 承载迟采纳决策的整理草稿被弃 | `ClearActDecisions(keep_picked=False)` → 这些候选回到 pending，可再次 Adopt |
| Pick 的来源 fact 在目标线已生效（同线 / 世界层）| `E_VALIDATION` |
| Promote 已被 retract 的 channel 层 fact | 允许（提升"历史上的设定"进世界是合法救济）|
| Promote 后原分支的 hydration 缓存 | 世界层变化不改变 `act_id` 键；`memory` 的已知设定装填每次重新查询 `effective_facts`，蒸馏缓存不含 fact 文本 → 无需失效 |
| 定稿事务中 `MaterializeAdopted` 部分成功后失败 | 整个定稿事务回滚；幂等键保证重试无重复 |
| 并发：两人同时 Resolve 同一冲突 | 第二个 `E_CONFLICT_RESOLVED`（行级互斥 + 状态检查）|
| `ActRecord` 对整理草稿尚未创建就被查看 | `rehearsal` 读取时容忍缺失并即时创建（与 `ActOpened` 订阅二者取先）|

## 7. 验收与测试

守护：**INV-4**（V-4a：批注表以 `annotation_` 前缀白名单为元数据；导出与 hydration 不读它）、**INV-5**（V-5a / V-5b）、INV-6（物化后立即受触发器保护）。

| AC | 覆盖用例 | 测试 |
|---|---|---|
| AC-CUR-01 | `author_role_of` / `default_layer` 四种出处；"调用即失败"替身 | T-CUR-01 单元：driver → world；seat(agent) / seat(human) → channel；importer → world；system → 拒绝。T-CUR-02：`ExplodingSemanticConflictJudge` 注入且语义关闭 → `RegisterCandidates` 完成且替身未被调用 |
| AC-CUR-02 | Adopt 两路径 + MaterializeAdopted | T-CUR-03 集成：草稿期 adopt → commit → fact `born_act_id = 该幕`、`provenance.kind ∈ {driver, adopted}`。T-CUR-04：幕已定稿、分支无草稿 → adopt 返回 `draft_opened = true`、`draft_act` 为整理草稿；定稿该草稿后 fact 出生于它 |
| AC-CUR-03 | `structural_conflicts` | T-CUR-05 单元：`李四 located_in 城外` vs 生效 `李四 located_in 雾郡` → 一条 structural；替身零调用。T-CUR-06：相同三元组 → `duplicate_of_fact_id`，无冲突 |
| AC-CUR-04 | 语义检测开关 | T-CUR-07 集成：开 → 用 test 模型脚本返回 verdict → `Conflict(semantic, existing_fact_id)`；关 → 无。T-CUR-08：verdict 引用不在检索集 → 被丢弃 |
| AC-CUR-05 | Resolve 三选一 | T-CUR-09：take_new → 定稿后新 fact + 既有 `resolution` 终止 `act_id = 本幕`；T-CUR-10：keep_existing → 候选 discarded、无新 fact；T-CUR-11：both_as_claim → 候选 discarded、原事件仍在；T-CUR-11b：语义冲突 both_hold → 候选 adopted、既有不变；结构冲突 both_hold → `E_VALIDATION` |
| AC-CUR-06 | Pick | T-CUR-12：有草稿 → 出生于草稿、`draft_opened = false`；T-CUR-13：无草稿 → 自动整理草稿，响应含 `draft_act`；T-CUR-14：同线 / 世界层 → `E_VALIDATION` |
| AC-CUR-07 | Promote | T-CUR-15：新世界层 fact；原 fact `retract` 终止（`act_id = null`）；分支 B 的 `effective_facts` 含新 fact 且不含旧 fact；对世界层 fact 调用 → `E_FACT_NOT_CHANNEL_LAYER` |
| AC-CUR-08 | Annotation 隔离 | T-CUR-16：创建线头后，任一席位 hydrate 文本与模组交换文档均不含其 `text`（与 memory / export 的集成测试共享夹具）|
| （前置）| 物化前置 | T-CUR-17：两条互相矛盾的单值候选都 adopted → commit `E_VALIDATION`，`blockers` 含之 |
| （幂等）| MaterializeAdopted | T-CUR-18：同一 `transaction_scope()` 内调用两次 → fact / termination 各一条 |
| （清理）| ClearActDecisions | T-CUR-19：redo 保留 picked fact、删候选冲突、迟采纳回 pending；T-CUR-20：弃稿删除出生于草稿的 fact 与终止 |
| （事件）| 领域事件 | T-CUR-21：Adopt / Resolve / Pick / Promote 各自派发的事件类型与顺序；事务回滚时不派发（AC-KER-02）|

属性测试（hypothesis）：T-CUR-P1 随机生成候选批次与生效 fact 集，断言 `structural_conflicts` 输出中每条冲突的 `(subject, predicate)` 相同、`object_key` 不同，且不存在遗漏的单值矛盾对。
