# 03 · 前端领域层与术语

`@fireside/domain` 保存无 React、DOM 或 IO 的公共纯函数。它从 api-client 再导出手写契约类型，提供术语、视图能力表、金额与文字格式、血统工具、稿纸事件合并和轨道图布局。

## 1. 当前模型与导出

`src/index.ts` 是公共出口；ID 当前是 api-client 中的 string 别名，没有品牌 ID 或 isId 守卫。

```ts
type ViewMode =
  | { kind: 'author' }
  | { kind: 'seat'; seatId: string; entityId: string; displayName: string; locked?: boolean };
type AsSeat = (SeatId & {}) | 'author'; // SeatId 当前是 string 别名。
type LineStyle = 'ink' | 'indigo' | 'dashed';
```

主要导出：`terms`、`canSee`、`asSeatOf`、`lineagePath`、`lineageIndex`、`layoutTrackGraph`、`foldTrackNodes`、`adjacentTrackNode`、`lineStyleOf`、`insertEventIntoScreen`、`insertEventsIntoScreen`、`removeRunEvents`、金额/文字格式函数，以及 Agent 角色工具集合。没有原草图中的 `buildScreenBlocks` 或独立 TrackFoldedNode 类型；折叠信息使用节点的 `fold` 字段，稿纸分组位于 web 的 ScriptPaper。

## 2. 术语与文案边界

`terms.ts` 覆盖世界、人物与事物、剧本/牌局、席位、幕、正传/故事线/番外、设定、事件、方向、总结、素材、Agent 配置等用户词汇。新增领域词应先与 `00-foundation/06-glossary.md` 对齐，再更新这里；改名时把旧说法加进 06-glossary §7.1。导航与页面名称不在 `terms.ts`，而在 web 的模块登记表 `shared/modules.ts`（[11](11-information-architecture.md)）。

当前没有 i18next 命名空间；禁用词（§7）与弃用说法（§7.1）由 `glossaryScan.test.mjs` 直接解析 06-glossary 扫描。部分组件使用 terms，很多中文说明仍在 TSX；不能宣称所有文案已经单一来源。界面只保留功能、操作、状态、费用、范围及错误说明，不新增 slogan；用户创作的正文、世界简介与故事内容不属于待删除的装饰文案。

## 3. 当前文件

```text
src/
├── index.ts
├── terms.ts
├── agents.ts
├── capabilities.ts
├── lineage.ts
├── track-graph.ts
├── trackFold.ts
├── trackFold.test.mjs
├── screen.ts
├── money.ts
├── money.test.mjs
└── text.ts
```

## 4. 纯函数行为与覆盖边界

### 4.1 血统

lineage 工具按 parent_act_id 回溯血统，供当前线事件与幕顺序使用；它们不执行可见性过滤。异常环/孤儿数据应被明确处理并进入回归，不能由界面悄悄猜测新的事实。

### 4.2 轨道图

当前 `layoutTrackGraph(timeline)`：

1. 排除 discarded 幕、建父子索引，记录缺父的 warning。
2. 以父链重算深度；从正传 draft/tip 回溯，正传血统占第 0 列。
3. 其他幕按原 branch_id 分组，以深度区间排序并贪心分配列；同列相邻区间留一行间隔。
4. 每幕生成一个 TrackActNode，包含原 act、col/row、depthLabel、canon/draft/tip/fork/key 标记和线型；父子生成边。分岔也作为不可折叠的关键节点。
5. 正传为 ink，活动平行线为 indigo，abandoned 为 dashed；布局不调用模型或随机数。

6. `foldTrackNodes` 合并同列、父子直接相连的至少 3 个连续非 key/fork/tip/draft 过场；折叠 ID 使用首幕 ID，边重映射到可见节点并去重，空行压缩。每条过场的首幕仍可见；展开 ID 集或单个 focus 幕使对应段恢复原节点。LinesPage 的 `?focus=` 展开、滚动与键盘聚焦依此执行，方向键通过 `adjacentTrackNode` 空间导航。

没有可配置 minFoldRun 或多 pinnedActIds 参数；当前策略是固定 3 幕阈值与单一 focus。节点内 `fold: {ids, expanded}` 替代独立 TrackFoldedNode，并保留原幕属性和入口。

`trackFold.test.mjs` 覆盖小链折叠/展开及方向键，还有 200 幕/5 分支的单节点归属、连接、正传/废弃线型、分岔/关键幕/tip/draft 保留、focus 和确定性。25 次本机布局采样 p95 约 0.32ms，预算 50ms。尚未建立 1000 例随机树属性测试或完整孤儿/环边界回归，这些仍是保留的覆盖目标。

### 4.3 稿纸事件

`insertEventIntoScreen(screen, event, index?)` 找对应 act 块；不在屏幕或指定血统时返回 null。同 ID 返回原引用；按 seq 二分插入；同 seq 异 ID 记 warning、保留先到者。只替换变化的块/数组。

`insertEventsIntoScreen` 对一批事件按幕/seq 合并，以一次 screen 写入替代逐事件更新。`removeRunEvents(screen, runId)` 删除该 run 的事件；Web 的 `streamCache` 另管理 recent 清理、run 墓碑与重推清理。真实 QueryClient 回归覆盖旧快照回放、迟到追加和跨视角边界，详见 [02-api-client-and-realtime.md](02-api-client-and-realtime.md)。

当前 ScriptPaper 在 Web 按 sub_channel_id 分组：普通事件依次渲染、私下/幕前/桌外场景形成内嵌块；角色模式不渲染 director 块，主要可见性仍由服务端返回值保证。若后续提取 `buildScreenBlocks`，需保持当前深链、事件顺序和角色 DTO 语义，不能新增前端权限裁决。

### 4.4 金额、报价与用量

- 整数微美元换算为显示货币；非有限输入归零，负值钳制为零。USD 不用汇率，其他货币缺有效汇率时回退 `≈$`。
- 默认保留两位，JPY 为零位；四舍五入，不省略小额。零金额例如 `¥0.00`，不是旧测试草图中的 `¥0`。
- `formatQuote` 对未知价格输出“价格未知”或已知小计与总价未知；并行因子为 2 时已知报价追加 ×2。
- `formatUsageCost` 对缺数据显示占位，对部分未知价格明确标记总额未知，不能视作免费。
- `formatChars` 根据数量显示千分位、万、亿，并使用术语后缀。

现有 `money.test.mjs` 包含未知价格/费用行为回归；不等于所有边界都已覆盖。

### 4.5 文字提示

`looksLikeDialogue` 检查引号及说话动词，或至少两行人名冒号形式，仅作方向输入提示，不阻止提交；服务端提示为准。`actDepthLabel` 在 1–99 使用中文幕号，其他值回退阿拉伯数字。

### 4.6 能力表

`canSee` 在角色视图隐藏方向、总结、候选、冲突、提醒、批注、故事线、对比、故事诊断、调用记录、导出与发布、剧本设置、作者秘密面板、费用、运行控制、换席位、他人私聊、幕前指令及演出记录入口。locked 访客额外不能进入书房和全局设置。访客的全局路由拦截由 AppShell 负责。

此表控制显示能力，不过滤 DTO 内容，也不代替后端权限。角色设定隐藏作者层标记与编辑入口；关系图 own 信念用实线，其他被相信的关系用虚线，见 06。

## 5. 验收目标

保留 AC-FE-LINES-01（线型、分岔、折叠）、AC-FE-STAGE-01（幂等有序）、AC-FE-STAGE-03（方向提示）、AC-FE-SHELL-03（术语）、AC-FE-VIEW-02（能力表）、INV-9（成本透明）。

折叠/规模与 QueryClient 回归已经建立；后续仍可扩展随机幕树、lineage 异常、文字边界、能力表穷举和术语同步。当前可运行测试清单见 [07-testing.md](07-testing.md)；原 T-FE-DOM 编号是验收索引，不代表每一编号均有完整独立测试。
