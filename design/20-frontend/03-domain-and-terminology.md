# 03 · 前端领域层与术语

`@fireside/domain`：无 React、无 DOM、无 IO 的纯 TypeScript 包。它是术语表在代码中的唯一落点（INV-8），也是所有可被属性测试的界面算法（轨道图布局、事件插入、金额格式、能力表）的家。

## 1. 职责与边界

| 负责 | 不负责 |
|---|---|
| 从 `@fireside/api-client` 短名再导出契约类型 | 发请求、缓存 |
| 前端专用视图模型（`TrackGraphLayout`、`ScreenBlock`、`ViewMode`）| 组件与样式 |
| `terms`：用户可见术语的唯一来源 | 整句文案（属于 `web/src/shared/i18n`，可引用 `terms`）|
| 纯函数：`layoutTrackGraph` `lineagePath` `insertEventIntoScreen` `buildScreenBlocks` `formatMoney` `formatQuote` `formatChars` `looksLikeDialogue` `canSee` `actDepthLabel` | 可见性判定（`canSee` 只决定**显示什么**，服务端决定**给什么**）|

## 2. 模型

### 2.1 再导出的契约类型

`World` `Entity` `CharacterProfile` `Fact` `FactTermination` `Channel` `PermissionMatrix` `ChannelSettings` `Seat` `SubChannel` `Event` `TimelineView` `Act` `Branch` `ActDetail` `ActRecord` `Direction` `ActPlan` `Run` `Summary` `FactCandidate` `Conflict` `Reminder` `Annotation` `Comparison` `Diagnostics` `Suspension` `OocSignal` `Quote` `Usage` `UsageAggregate` `ModelSpec` `Preferences` `ExportJob` `ImportJob` `Principal`，以及 id 品牌类型 `WorldId` `EntityId` `FactId` `ChannelId` `SeatId` `SubChannelId` `EventId` `ActId` `BranchId` `RunId`…（`type ActId = string & { readonly __brand: 'act' }`，由 `isId('act', s)` 守卫构造）。

### 2.2 前端视图模型

```ts
export type ViewMode =
  | { kind: 'author' }
  | { kind: 'seat'; seatId: SeatId; entityId: EntityId; displayName: string; locked?: boolean };  // locked = 客人（P2）

export type LineStyle = 'ink' | 'indigo' | 'dashed';        // 正传墨线 / 平行线（推进中）靛线 / 番外·弃稿虚线

export interface TrackActNode {
  kind: 'act'; id: string; actId: ActId; col: number; row: number;      // row = depth
  depth: number; title?: string; status: Act['status'];
  isKeyAct: boolean; isCanon: boolean; isDraft: boolean; isTip: boolean; isFork: boolean;
  branchId: BranchId; lineStyle: LineStyle;
}
export interface TrackFoldedNode {
  kind: 'folded'; id: string; col: number; rowFrom: number; rowTo: number;
  actIds: ActId[]; depthFrom: number; depthTo: number; branchId: BranchId; lineStyle: LineStyle;
  label: string;                                                          // "第四至七幕"
}
export type TrackNode = TrackActNode | TrackFoldedNode;
export interface TrackEdge { from: string; to: string; style: LineStyle; isForkEdge: boolean }
export interface TrackGraphLayout {
  nodes: TrackNode[]; edges: TrackEdge[]; columnCount: number; rowCount: number;
  columns: Array<{ col: number; branchId: BranchId; name: string; lineStyle: LineStyle; isCanon: boolean }>;
  actToNode: Record<ActId, string>;
}

export interface ScreenBlock {                         // 稿纸按幕分块
  act: Act; depthLabel: string; isDraft: boolean;
  items: ScreenItem[];
}
export type ScreenItem =
  | { kind: 'event'; event: Event }                                                   // 主公屏事件（含降级摘要）
  | { kind: 'private-inset'; subChannelId: SubChannelId; events: Event[]; authorOnlyLabel: boolean }   // 作者视图：可展开的私下块
  | { kind: 'direction-note'; subChannelId: SubChannelId; events: Event[] };         // 作者视图：幕前指令
```

### 2.3 术语表 `terms`

键名与 `06-glossary.md` 三栏表的"用户可见"列一一对应；值为 zh-CN 缺省词。`web` 把它注册为 i18n 命名空间 `term`，组件可 `terms.branch` 或 `t('term:branch')`，二者同源。

```ts
export const terms = {
  // 结构
  world: '世界', entityKind: { character: '人物', place: '地点', item: '物件', faction: '势力', concept: '概念' },
  profile: '角色档案', channel: { screenwriter: '剧本', trpg: '牌局' }, act: '幕', scene: '场次', seat: '席位',
  driver: { screenwriter: '导演', trpg: 'GM', generic: '驱动席' },
  subChannel: { private: '私下', director: '幕前指令', adjudication: '裁定', ooc: '桌外说话' },
  paper: '稿纸', mode: '写法', mechanism: '机关', narrator: '旁白',
  // 版本
  branch: '平行线', branchAlt: '另一种可能', canon: '正传', extra: '番外', discarded: '弃稿',
  commit: '这一幕定稿', redraft: '回到这里，换一条路', branchFrom: '从这里分一条平行线',
  pick: '把这条设定捡回正传', promote: '收进世界', compare: '对照', keyAct: '命门', fold: '把跑过的几遍并成一张流程图',
  // 资产
  fact: '设定', event: '发生的事', layer: { world: '属于世界', channel: '只属于这次' },
  knowledge: { common: '所有人', secret: '只有…' }, terminated: (depth: number) => `不再作数（自${actDepthLabel(depth)}）`,
  candidate: '新冒出的设定', conflict: '相抵', conflictPrompt: '哪个作数', thread: '线头', reminder: '提醒',
  summary: { achievement: '达成度', deviations: '偏离', candidates: '新冒出的设定' },
  direction: { intent: '简单方向', scene: '具体场景', label: '方向' }, intent: '意图', placeholder: '占位',
  // 导出导入
  exportScript: '导出剧本', exportModule: '导出模组', presentation: { boxed: '读给玩家听的', gm_notes: '只有主持人看的' },
  loadModule: '加载模组', importRulebook: '从规则书导入',
  // 模型与花费
  apiKey: '你的钥匙', tierRouting: '分层用模型', localModel: '本地模型', approx: '约', usageTotal: '累计', usageMonth: '本月已花',
  quoteBeforeRun: '开演先报价', parallelLimit: '并行上限', chars: '字符',
  // 视图与游玩
  authorView: '作者视图 · 全知', seatView: (name: string) => `你现在是${name}`, takeSeat: '换成我来演', handToAgent: '交给 Agent',
  emptySeat: '空席', invite: '发他一张链接', theatre: '剧场', backToAuthor: '回到作者视图',
} as const;
```

规则：新增术语先改 `06-glossary.md`，再改这里；`packages/config/forbidden-terms.json` 与词表 §7 同步。

## 3. 端口

### 3.1 依赖

仅 `@fireside/api-client` 的类型（`import type`）；无运行期依赖。

### 3.2 提供

```ts
export function lineagePath(acts: readonly Act[], actId: ActId): ActId[];                    // root … act
export function lineageIndex(acts: readonly Act[], tipActId: ActId): ReadonlyMap<ActId, number>;
export function layoutTrackGraph(timeline: TimelineView, opts?: LayoutOptions): TrackGraphLayout;
export function insertEventIntoScreen(screen: ScreenView, event: Event, index: ReadonlyMap<ActId, number>): ScreenView | null;
export function buildScreenBlocks(screen: ScreenView, viewMode: ViewMode, subChannels: readonly SubChannel[]): ScreenBlock[];
export function formatMoney(usdMicros: number, prefs: Pick<Preferences, 'currency' | 'fx_rate'>): string;   // "¥0.11"
export function formatQuote(quote: Quote | undefined, prefs: …): string | undefined;                         // "约 ¥0.11"
export function formatChars(tokens: number): string;                                                          // "12.6万"
export function looksLikeDialogue(text: string): boolean;
export function canSee(view: ViewMode, feature: Feature): boolean;
export function actDepthLabel(depth: number): string;                                                         // "第十二幕"
export function lineStyleOf(branch: Branch, canonBranchId: BranchId): LineStyle;
```

## 4. 内部结构与算法

```
packages/domain/src/
├── types.ts            再导出 + 品牌 id + ViewMode + 视图模型
├── terms.ts
├── lineage.ts          lineagePath / lineageIndex
├── track-graph.ts      layoutTrackGraph
├── screen.ts           insertEventIntoScreen / buildScreenBlocks
├── money.ts            formatMoney / formatQuote / formatChars
├── text.ts             looksLikeDialogue / actDepthLabel / chineseNumeral
├── capabilities.ts     canSee
└── index.ts
```

### 4.1 `lineagePath` / `lineageIndex`

以 `parent_act_id` 建父表；从 `actId` 回溯到根，`visited` 集合防环（环视为数据错误，截断并返回已收集部分）；`lineageIndex(tip)` 把血统上的每个 `act_id` 映射到其位置（0 = 根），供事件插入与"幕在 lineage 的位置"比较。O(depth)。

### 4.2 `layoutTrackGraph`

**输入**：`TimelineView { canon_branch_id, branches[], acts[] }`（`acts` 含 `status`、`parent_act_id`、`branch_id`、`depth`、`is_key_act`、`has_draft`、`title`）。
**选项**：`{ minFoldRun = 2, pinnedActIds?: ReadonlySet<ActId>, expandedNodeIds?: ReadonlySet<string> }`——`pinned` 由调用方传入（聚焦幕、提醒 / 悬置引用的幕），`expanded` 是用户点开的折叠节点。

**步骤**：

1. **建树**：`children: Map<ActId, ActId[]>`；`parent_act_id` 缺失或指向不存在的幕 → 视为根并记入 `layout.warnings`（不抛错）。`depth` 以父链重算，覆盖输入值。
2. **正传血统**：canon 分支的 `draft_act_id ?? tip_act_id` 回溯到根 → `canonSet`。tip 为空（尚未开幕）→ 空布局。
3. **列分配**：
   - 正传血统上的幕 → `col = 0`。
   - 其余幕按 `branch_id` 归组；每个非正传分支的"起始行" = 其 `forked_from_act_id` 的 `depth + 1`，"结束行" = 该分支上最深幕的 `depth`。
   - 分支按 `(起始行, branch.id)` 升序，用**区间贪心**分配最小可用列：维护每列 `lastRow`，选 `lastRow < 起始行 − 1` 的最小列（保留一行空隙），否则新增列。分岔幕本身不占新列（在父线的列上）。
   - 非正传分支中出现在正传血统上的幕（正传曾切换）已在第 1 条归到 0 列，不重复放置。
4. **行**：`row = depth`（幕序垂直向下；两条线的"第九幕"同一行）。
5. **标记**：`isTip = ∃ branch: tip_act_id = act`；`isFork = children.length ≥ 2 ∨ ∃ branch: forked_from_act_id = act`；`isKeyAct = is_key_act ∨ children.length ≥ 2`（命门印只盖 `is_key_act ∨ isFork`）；`isDraft = status === 'draft'`。
6. **折叠**（同列内）：把该列的幕按 `depth` 排序，切成父子相连的段；在每段内取满足 `isPassing(a)` 的**极大连续子段**：
   `isPassing(a) = status === 'committed' ∧ ¬is_key_act ∧ ¬isFork ∧ ¬isTip ∧ ¬isDraft ∧ a ∉ pinned ∧ 该幕不是所在列的第一幕（分支头）`。
   子段长度 ≥ `minFoldRun` 且其节点 id 不在 `expandedNodeIds` 中 → 合成 `TrackFoldedNode { rowFrom, rowTo, label: 第${中文(depthFrom)}至${中文(depthTo)}幕 }`；否则逐幕 `TrackActNode`。折叠节点 id = `fold:${firstActId}`，稳定可用于展开状态。
7. **线型**：`lineStyleOf(branch)`（与 `03-domain-model.md §5.3` 的派生规则一致）：canon → `ink`；非正传且 `status === 'active'` → `indigo`（平行线，推进中）；非正传且 `status === 'abandoned'` → `dashed`（番外 / 弃稿）。对照页"以 X 为正传"= `PUT canon` + 把另一条 `PATCH status=abandoned`，因此原正传自动变为番外。幕的线型取其所在列分支的线型；正传列恒 `ink`。
8. **边**：对每对父子幕，若二者不在同一节点，则 `edge(node(parent) → node(child))`，`style = 子节点线型`，`isForkEdge = 父在 0 列 ∧ 子不在 0 列 ∨ 父子列不同`。同一折叠节点内部无边。
9. **输出**：`columnCount = max(col)+1`，`rowCount = max(depth)`，`columns` 元数据（图例用），`actToNode`。

复杂度 O(n log n)（排序）；结果对同一输入确定（无随机、无时间）。

### 4.3 `insertEventIntoScreen`

```
块 = screen.acts.find(b => b.act.id === event.act_id)
若无块 → return null（调用方失效查询）
若块内已有同 id → return screen（同引用，表示无变化）
在 块.events 上按 seq 二分找插入点；若发现相同 seq 不同 id → 记日志、保留先到者、return screen
返回新 screen（只替换该块与 events 数组；其余块共享引用，便于 React 记忆化）
```

`index` 用于校验 `event.act_id` 是否在当前血统（不在 → `null`）。

### 4.4 `buildScreenBlocks`

- 对每幕：主公屏事件（`sub_channel_id = null`）按 seq 为 `event` 项；`degraded_summary` 也是主公屏事件，原样保留（渲染层用舞台提示样式）。
- **作者视图**：某子 channel 的事件组成一个 `private-inset`（`kind = private`）或 `direction-note`（`kind = director`）项，插在其**首条事件 seq** 应处的位置；`authorOnlyLabel = true`（"只有你看得见"）。
- **角色视图**：服务端已只返回本席位可见的事件；本席位所属的私聊事件以 `private-inset` 呈现但 `authorOnlyLabel = false`（"私下 · 与周衡"）；不产出 `direction-note`（若服务端误返，仍不渲染——但这是契约违规，测试用 `console.assert` 捕获，不做产品级二次过滤）。
- `depthLabel = actDepthLabel(act.depth)`。

### 4.5 `formatMoney` / `formatQuote` / `formatChars`

- `amount = usdMicros / 1_000_000 × fx_rate(currency)`；`currency = USD` 时 `fx_rate` 视为 1。
- 四舍五入到 2 位（`JPY` 0 位），**半数进位**（`Math.round(x * 100 + Number.EPSILON) / 100`）；`< 0.005` 显示 `¥0.00`（不省略，成本必须可见，INV-9）。
- 符号：`CNY ¥`、`USD $`、`EUR €`、`JPY ¥`、`GBP £`，其他货币显示 ISO 码 + 空格。
- `fx_rate` 缺失或 ≤ 0 → 回退 USD 并在返回值前加 `≈`（`≈$0.02`），提示未设汇率。
- `formatQuote`：`quote` 为空 → `undefined`；否则 `${terms.approx} ${formatMoney(total_usd_micros)}`；`parallel_factor = 2` 时追加 ` ×2`。
- `formatChars(n)`：`n < 1e4` → 千分位；`< 1e8` → `x.x万`；否则 `x.x亿`（zh-CN）；后接 `terms.chars`。

### 4.6 `looksLikeDialogue`

客户端镜像，仅用于即时灰字提示（服务端 `Direction.looks_like_dialogue` 为准）：
`/[「“"][^」”"]{2,}[」”"]/.test(text) && /(说|道|喊|问|答|叫)/.test(text)`；或以人名 + `：` 起头的行 ≥ 2 行。不阻止提交（AC-FE-STAGE-03、AC-REH-09）。

### 4.7 `canSee`

```ts
export type Feature = 'direction' | 'summary' | 'candidates' | 'conflicts' | 'reminders' | 'annotations'
  | 'lines' | 'compare' | 'insights' | 'export' | 'channelSettings' | 'secretFacts' | 'usage'
  | 'runControls' | 'seatSwitch' | 'privateInsetOthers' | 'directorNotes' | 'globalSettings' | 'study';
const seatHidden: ReadonlySet<Feature> = new Set(['direction','summary','candidates','conflicts','reminders','annotations',
  'lines','compare','insights','export','channelSettings','secretFacts','usage','runControls','seatSwitch','privateInsetOthers','directorNotes']);
export const canSee = (v: ViewMode, f: Feature) =>
  v.kind === 'author' ? true : v.locked ? !seatHidden.has(f) && f !== 'globalSettings' && f !== 'study' : !seatHidden.has(f);
```

隐藏清单与服务端 `as_seat` 语义（`01-rest-api.md §12`、AC-ACC-02）逐项对应：方向 / 总结 / 候选 / 冲突 / 提醒 / 批注 / 非成员子 channel / 秘密设定。前端额外隐藏 `lines` `compare` `insights` `export` `channelSettings` `usage` `runControls` `seatSwitch`——这些是驱动席 / 作者的能力，PRD §6.3 要求坐在席位上时不可见。

### 4.8 `actDepthLabel`

`第${chineseNumeral(depth)}幕`；`chineseNumeral` 支持 1–99（一…九十九，10 → 十，11 → 十一，20 → 二十）；≥ 100 回退 `第 ${depth} 幕`。

## 5. 关键流程

```mermaid
flowchart TB
  T[TimelineView] --> A[建树 · 重算 depth]
  A --> B[正传血统 canonSet]
  B --> C[列分配：正传 0 列 · 其余分支区间贪心]
  C --> D[标记 tip / fork / key / draft]
  D --> E[同列折叠 isPassing 极大连续段 ≥ minFoldRun]
  E --> F[线型 lineStyleOf]
  F --> G[边：父子跨节点]
  G --> L[TrackGraphLayout]
```

```mermaid
sequenceDiagram
  participant S as SSE binder
  participant D as domain.insertEventIntoScreen
  participant Q as QueryClient
  S->>D: (screen, event, lineageIndex)
  alt 幕在缓存
    D-->>S: 新 screen（仅该块引用变化）
    S->>Q: setQueryData
  else 幕不在
    D-->>S: null
    S->>Q: invalidateQueries(screen, timeline)
  end
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 空时间线 / 无 tip | 空布局，`columnCount = 0` |
| 只有草稿幕（首幕未定稿）| 单节点 `isDraft`，0 列 |
| 孤儿幕（父不存在）| 作为额外根，进 `warnings`，放在新列 |
| `depth` 与父链不一致 | 以父链为准 |
| 两条分支同一分岔幕 | 分别占 1、2 列（贪心）|
| 分支的 `forked_from_act_id` 不在 `acts` | 起始行取该分支最浅幕的 depth |
| 折叠段恰含被 `pinned` 的幕 | 该幕单独成节点，折叠段在其两侧各自判定长度 |
| 200+ 幕 | 折叠后节点数 ≈ 命门数 + 分岔数 + tips + 折叠段；布局 < 50 ms |
| `usdMicros` 非整数 / 负数 | 取整；负数视为 0 并记日志 |
| `fx_rate` 缺失 | `≈$` 回退 |
| `lineagePath` 遇环 | 截断 + `warnings` |
| `insertEventIntoScreen` 同 seq 异 id | 保留先到者，记日志 |
| `chineseNumeral(0)` / 负数 | 回退阿拉伯数字 |

## 7. 验收与测试

守护：INV-8（术语唯一来源；无评分字段的视图模型）、INV-1（`canSee` 隐藏清单 ⊇ 服务端隐藏清单，且前端不实现任何"看到但过滤掉"的逻辑）、INV-9（金额格式不省略小额）、D-032（视图模型不混合两种视图数据）。

| 验收 | 说明 |
|---|---|
| AC-FE-LINES-01 | `layoutTrackGraph` 提供墨 / 靛 / 虚线型、折叠、命门标记 |
| AC-FE-STAGE-01 | `insertEventIntoScreen` 幂等有序 |
| AC-FE-STAGE-03 | `looksLikeDialogue` 提示 |
| AC-FE-SHELL-03 | `terms` 为唯一术语来源 |
| AC-FE-VIEW-02 | `canSee` 隐藏清单 |

| 测试 | 类型 | 内容 |
|---|---|---|
| T-FE-DOM-01 | 属性（fast-check）| 随机幕树（≤ 200 幕、≤ 6 分支）：每个非 `discarded` 幕恰好出现在一个节点的 `actIds` 中 |
| T-FE-DOM-02 | 属性 | 正传血统上的幕全部 `col = 0`；0 列上无其他幕 |
| T-FE-DOM-03 | 属性 | 折叠节点不含 key / fork / tip / draft / pinned 幕；`actIds` 父子相连且长度 ≥ `minFoldRun` |
| T-FE-DOM-04 | 属性 | 边的 `to` 节点行 > `from` 节点行；同列节点行区间两两不交 |
| T-FE-DOM-05 | 属性 | 同输入两次布局深比较相等（确定性）|
| T-FE-DOM-06 | 单元 | 原型场景：1–2 折叠、3 pinned、4–7 折叠、8 命门分岔、两线各至 12 / 11、当前幕为 tip → 节点与标签快照 |
| T-FE-DOM-07 | 属性 | `insertEventIntoScreen`：任意顺序插入同一事件集合，结果按 seq 有序且与直接排序一致；重复插入返回同引用 |
| T-FE-DOM-08 | 单元 | `formatMoney`：`11_000 → ¥0.08`（fx 7.2）、`0 → ¥0.00`、`4_999 → ¥0.04`、JPY 0 位、fx 缺失 `≈$` |
| T-FE-DOM-09 | 单元 | `formatChars`：`9_999 → 9,999`、`126_000 → 12.6万`、`1.2e8 → 1.2亿` |
| T-FE-DOM-10 | 单元 | `chineseNumeral` 1–99 全表快照 |
| T-FE-DOM-11 | 单元 | `looksLikeDialogue` 正 / 反例各 10 条（含"占位"与"意图"句式为反例）|
| T-FE-DOM-12 | 单元 | `canSee` 在 `seat` 视图下对 AC-ACC-02 列出的每一项返回 `false`；`author` 全 `true`；`locked` 额外隐藏 `globalSettings` / `study` |
| T-FE-DOM-13 | 单元 | `terms` 的所有叶子值不含 `forbidden-terms.json` 中任何词（"Agent"、"模型"等已登记例外除外）|
| T-FE-DOM-14 | 单元 | `buildScreenBlocks`：作者视图产出 `private-inset` 且 `authorOnlyLabel = true`；角色视图只对本席位私聊产出 inset 且不产出 `direction-note` |
