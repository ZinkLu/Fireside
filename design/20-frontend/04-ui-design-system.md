# 04 · 设计系统包 `@fireside/ui`

## 1. 职责与边界

| 提供 | 不提供 |
|---|---|
| 设计令牌（三层 CSS 变量）、主题与视觉方向切换 | 任何业务类型、任何 `@fireside/api-client` 调用 |
| 基础组件（机关：按钮、开关、弹层、抽屉、提示……） | 路由、查询、状态管理 |
| 稿纸排版组件（戏文、旁白、舞台提示、私下内嵌……） | 可见性判断——组件只渲染拿到的东西，"该不该拿到"由服务端 `as_seat` 裁决（原则 A9、D-015） |
| 轨道图原语（SVG） | 轨道图布局算法（在 `@fireside/domain.layoutTrackGraph`） |
| 打印样式表、可访问性基线 | 文案——所有用户可见字符串由调用方以 props 传入，本包不含 i18n 资源 |

依赖：仅 `@fireside/config`。`eslint-plugin-boundaries` 禁止本包 import `api-client` / `domain` / `web`（`00-monorepo.md §2`）。

**立场（继承原型 v2/v3 结论）**：纸上只有戏，桌上才是机关。正文是深色书桌上的一张稿纸；席位、方向、花费、按钮退到桌面。信息分层靠**材质**（纸 / 桌两层的背景与内阴影），不靠卡片边框。色彩收敛为三支笔：朱（批注与命门）、靛（平行线）、苔（世界与设定）。

## 2. 设计令牌：三层

全部以 CSS 自定义属性实现，前缀 `--fs-`。命名 `--fs-<层>-<类别>-<名>`：`p` 原始、`s` 语义、`c` 组件。运行时只允许组件读取 `--fs-s-*` 与 `--fs-c-*`；`--fs-p-*` 只在主题文件中被引用。

### 2.1 原始层（primitive）

| 类别 | 令牌 | 说明 |
|---|---|---|
| 色阶 | `--fs-p-ink-{50…900}` `--fs-p-paper-{50…300}` `--fs-p-desk-{700…950}` `--fs-p-vermilion-{300…700}` `--fs-p-indigo-{300…700}` `--fs-p-moss-{300…700}` `--fs-p-neutral-{50…900}` `--fs-p-red-{500,600}` | 每阶为 OKLCH 值，保证跨主题亮度可比 |
| 字族 | `--fs-p-font-song`（宋体族：Noto Serif CJK SC → 思源宋体 → serif）`--fs-p-font-kai`（楷体族：LXGW WenKai → KaiTi → cursive 回退到宋）`--fs-p-font-sans`（Inter → Noto Sans CJK SC → system-ui）`--fs-p-font-mono` | 字体文件不随包分发，包只声明 font-face 回退链；`web` 决定是否自托管 |
| 字号 | `--fs-p-size-{11,12,13,14,15,16,18,20,24,28,34}` | px 基准，组件用 rem 引用 |
| 间距 | `--fs-p-space-{0,1,2,3,4,6,8,12,16,24,32}` | 4px 网格 |
| 圆角 | `--fs-p-radius-{0,2,4,8,12,full}` | |
| 阴影 | `--fs-p-shadow-inset-{1,2}` `--fs-p-shadow-lift-{1,2,3}` | 纸的"压痕"用 inset，弹层用 lift |
| 层级 | `--fs-p-z-{paper:0,desk:1,tray:10,popover:20,drawer:30,dialog:40,toast:50,banner:60}` | |
| 动效 | `--fs-p-duration-{fast:120ms,base:200ms,slow:320ms}` `--fs-p-ease-out` | `prefers-reduced-motion` 下全部置 0 |

### 2.2 语义层（semantic）

| 角色 | 令牌 | 用途 |
|---|---|---|
| 稿纸 | `--fs-s-color-paper` `--fs-s-color-paper-rule`（朱丝栏线）`--fs-s-color-paper-shade`（折叠区、旧幕） | 一切"戏"所在的平面 |
| 桌面 | `--fs-s-color-desk` `--fs-s-color-desk-raised`（托盘、席位牌） | 一切"机关"所在的平面 |
| 墨 | `--fs-s-color-ink` `--fs-s-color-ink-muted` `--fs-s-color-ink-faint` | 戏文、正传线、默认前景 |
| 朱 | `--fs-s-color-vermilion` `--fs-s-color-vermilion-soft` | 批注、命门印、冲突"相抵"、偏离标记 |
| 靛 | `--fs-s-color-indigo` `--fs-s-color-indigo-soft` | 平行线、对照中"另一条" |
| 苔 | `--fs-s-color-moss` `--fs-s-color-moss-soft` | 世界、属于世界的设定、收进世界 |
| 静默 | `--fs-s-color-muted-fg` `--fs-s-color-muted-bg` | 灰置、"后续"、说明文字 |
| 失败 | `--fs-s-color-danger` `--fs-s-color-danger-soft` | **仅**用于运行失败、提供方不可达等错误提示；不得用于任何对作品内容的标记 |
| 焦点 | `--fs-s-color-focus` | 2px 外描边，所有可交互元素统一 |
| 字体角色 | `--fs-s-font-script-dialogue`（宋，戏文台词）`--fs-s-font-script-narration`（楷，旁白）`--fs-s-font-annotation`（楷，红批，字号 -1 级）`--fs-s-font-ui`（无衬线，机关）`--fs-s-font-mono`（**仅** id 与调试信息，不出现于任何用户面组件） | |
| 行高 | `--fs-s-leading-script: 1.9` `--fs-s-leading-ui: 1.45` | 戏文疏朗，机关紧凑 |
| 材质 | `--fs-s-surface-paper: background + inset shadow 组合` `--fs-s-surface-desk` | 以 `@property` 组合变量导出，组件一行引用 |

对比度约束：`ink` 对 `paper`、`ui` 前景对 `desk` 均 ≥ 4.5:1；`muted-fg` 对其背景 ≥ 3:1（仅用于非必读文字）。主题文件的 CI 测试会计算全部语义对（见 `07-testing.md`）。

### 2.3 组件层（component）

组件层令牌只是语义令牌的别名，方便单点调整。示例：

```css
--fs-c-button-cost-fg: var(--fs-s-color-ink-muted);      /* 按钮上的"约 ¥0.11" */
--fs-c-badge-world-bg: var(--fs-s-color-moss-soft);       /* 属于世界 */
--fs-c-badge-channel-bg: var(--fs-s-color-muted-bg);      /* 只属于这次 */
--fs-c-stamp-color: var(--fs-s-color-vermilion);          /* 命门朱印 */
--fs-c-track-canon: var(--fs-s-color-ink);                /* 正传墨线 */
--fs-c-track-parallel: var(--fs-s-color-indigo);          /* 平行靛线 */
--fs-c-track-extra: var(--fs-s-color-ink-faint);          /* 番外虚线 */
--fs-c-banner-role-bg: var(--fs-s-color-desk-raised);
--fs-c-stagecue-fg: var(--fs-s-color-ink-muted);
--fs-c-private-inset-rule: var(--fs-s-color-indigo-soft);
```

## 3. 主题与视觉方向

两个正交维度，都只是**令牌集**（Q-017 的缺省假设：一套信息架构、令牌化主题）：

| 维度 | 取值 | 根属性 |
|---|---|---|
| 明暗 | `light` `dark` `auto`（跟随系统，解析为前两者之一） | `<html data-theme="light|dark">` |
| 视觉方向 | `study`（A 炉边书房：深桌浅纸）`atlas`（B 世界手札：明亮档案）`theatre`（C 雾中剧场：全屏舞台，纸退为字幕带） | `<html data-direction="study|atlas|theatre">` |

- 文件组织：`tokens/primitive.css`、`tokens/semantic.{study,atlas,theatre}.{light,dark}.css`（6 个语义映射文件）、`tokens/component.css`。切换 = 改根属性，CSS 变量重新解析，**组件不重挂载**、无 JS 主题上下文透传。
- `ThemeRoot` 组件：只负责把 props 写到根属性并监听 `prefers-color-scheme`；持久化由 `web` 通过 `PUT /settings/preferences` 完成（AC-FE-SHELL-04）。
- 打印强制 `data-theme="light"` 且方向令牌退化为 `study`（纸白墨黑）。
- 新增方向 = 新增两份语义映射文件，不改组件。

## 4. 基础组件（机关）

全部组件：无业务、受控优先、支持 `className` 透传、forward ref、键盘可达。以下为 props 草图（TS 片段为签名约定）。

```ts
type Tone = 'ink' | 'vermilion' | 'indigo' | 'moss' | 'muted' | 'danger';

// 花费长在按钮上（原型决策"待决 #4"）：cost 是一等插槽，不是子元素拼接
interface ButtonProps { variant: 'primary' | 'secondary' | 'ghost' | 'link'; size?: 'sm' | 'md' | 'lg';
  tone?: Tone; loading?: boolean; disabled?: boolean; disabledReason?: string /* 以 title + aria-describedby 暴露 */;
  cost?: { label: string /* 已格式化，如 "约 ¥0.11" */; emphasis?: 'quote' | 'actual' }; icon?: ReactNode; children: ReactNode }

interface ToggleProps { checked: boolean; onChange(next: boolean): void; label: string; description?: string;
  locked?: { reason: string } /* 被矩阵约束关死时用，显示锁形并保留说明 */; later?: boolean /* "后续" 灰置 */ }

interface DialogProps { open: boolean; onClose(): void; title: string; size?: 'sm' | 'md' | 'lg' | 'full'; children; footer? }
interface DrawerProps { open; onClose; side: 'right' | 'bottom'; title; children }          // 席位档案、设定详情
interface PopoverProps { anchor: HTMLElement | null; open; onClose; placement?; children }   // 席位弹层、节点弹层
interface ToastProps { tone?: Tone; message: string; action?: { label; onClick }; ttlMs? }
interface TabsProps { items: { id; label; disabled?; laterHint?: string }[]; value; onChange }
interface FieldProps { label: string; hint?: ReactNode /* 灰字一行；台词提示走这里 */; error?: string; children }
interface TextareaProps { value; onChange; autoGrow?: boolean; minRows?; maxRows?; placeholder? }
interface BadgeProps { tone: Tone; glyph?: string /* 单字如 "世" "此" */; label: string /* 完整文字，glyph 存在时作 tooltip 与 aria-label */ }
interface BannerProps { tone: Tone; sticky?: boolean; children; action?: { label; onClick } }  // 角色视图横幅
interface TableProps<T> { columns: { key; header; render?; width? }[]; rows: T[]; rowKey(row: T): string; empty?: ReactNode }
interface SkeletonProps { lines?: number; shape?: 'text' | 'block' | 'paper' }
interface SegmentedControlProps<V extends string> { options: { value: V; label: string; hint?: string }[]; value: V; onChange(v: V): void }
interface StampProps { text: string /* "命门" */; tilt?: number /* 缺省 -8° */ }   // 全站唯一用印，见 §4.1
```

### 4.1 用印规则

`Stamp` 是签名元素：歪着的朱印"命门"，盖在幕节点右上角。**全站只此一处用印**——lint 规则 `single-stamp-usage` 检查 `web` 中 `<Stamp` 仅出现在 `widgets/TrackGraph` 与 `pages/stage` 的场次条内（同一语义"命门幕"的两个视图）。不得用于强调、成功、推荐等任何其他语义。

### 4.2 禁止提供的组件（INV-8 在组件 API 层兜底）

本包**不导出**、lint 也禁止 `web` 自建以下名字或语义的组件：`Rating` `Stars` `Score` `Grade` `ProgressPercent` `Gauge` `Meter`（作为"质量"含义）`Thumbs`。运行进度用 `RunProgress`（见 §5，只显示"第几轮 · 谁在出手"，无百分比条）。导入进度可以显示 `done / total` 计数，但不用百分比条形——`ImportProgress` 以"已读 12 / 40 段"文字呈现。

### 4.3 布局原语（纸与桌两层）

| 组件 | props 草图 | 说明 |
|---|---|---|
| `TwoPlaneLayout` | `{ paper: ReactNode; leftTray?: ReactNode; rightRail?: ReactNode; bottomTray?: ReactNode; banner?: ReactNode }` | 舞台的骨架：中央纸，四周桌面托盘。响应式：< 1024px 时左托盘收进抽屉、底托盘吸底；纸始终居中且最先渲染 |
| `Tray` | `{ title?: string; children; collapsible?: boolean }` | 桌面上的一块托盘（`--fs-s-surface-desk`），内部机关文字用 `ui-sans` |
| `Rail` | `{ children }` | 竖向细栏（场次条），可滚动、`aria-orientation="vertical"` |
| `SeatCard` | `{ name: string; role: string /* "铁匠 · 寡言，认死理" */; occupant: 'agent' \| 'human' \| 'vacant' \| 'absent'; you?: boolean /* "你在演" */; onClick() }` | 席位牌：桌面材质，`absent` 灰置并标"不在场"，`you` 时朱色细边 |
| `Stack` / `Inline` | `{ gap: 1..8; align?; children }` | 间距原语，禁止在页面里手写 margin |
| `Page` | `{ title: string; lead?: string; children }` | 非舞台页面（书房、设置、导出）的统一版心：`max-width: 72rem` |

### 4.4 交互状态约定

| 状态 | 表达 |
|---|---|
| 禁用且有原因 | `disabled + disabledReason`：按钮变静默色，悬浮与 `aria-describedby` 给原因（原因文案由 `web` 从 `capabilities.blockers` 映射，见 `05-screens.md §0.4`） |
| 加载 | 页面级 `Skeleton shape="paper"`；按钮级 `loading`（保留宽度，防抖 300ms 再显示） |
| "后续" | `later=true`：灰置 + 右上角 `Badge tone="muted" label="后续"`；不可点但可读说明（原型：跑团写法、空席、Foundry） |
| 被约束锁死 | `Toggle.locked`：锁形 + 说明（"换成跑团写法时，幕前指令会被关死"） |
| 失败 | `Toast tone="danger"`，附一个动作（"重试" / "查看原因"）；不用红色标记内容本身 |
| 成功回执 | `Toast tone="moss"`（收进世界）/ `tone="ink"`（其他）；文案由调用方给出 |

## 5. 稿纸排版组件（戏）

稿纸组件渲染 `Event` 与相关标注的**呈现**；它们拿到什么就画什么，不判断可见性。

| 组件 | props 草图 | 规则 |
|---|---|---|
| `ScriptPaper` | `{ children; density?: 'normal' \| 'compact'; ariaLabel }` | 纸的容器：`--fs-s-surface-paper`、朱丝栏（`background-image` 画横线）、最大行宽 38em、内含 `aria-live="polite"` 区域供追加播报 |
| `ActHeader` | `{ no: string /* "第十二幕" */; title?; scene?: { time?, place?, setting?: 'int' \| 'ext' }; status?: 'running' \| 'draft' \| 'committed'; stamp?: boolean }` | 场次页头："夜 · 内 · 城南酒馆"；`status=running` 显示"进行中"文字标；`stamp` 时右上角 `Stamp` |
| `FoldedActs` | `{ label: string /* "第四至七幕" */; expanded; onToggle; children }` | 过场折叠，纸色略深（`paper-shade`） |
| `Narration` | `{ author: string /* "旁白" */; by?: string /* "你" \| Agent 名 */; children }` | 楷体旁白，左侧作者小字 |
| `Speech` | `{ speaker: string; occupant?: 'agent' \| 'human' \| 'vacant'; children }` | 宋体戏文；人名 + 台词 `「…」`；`occupant` 只影响人名后的小标（Agent / 你） |
| `Action` | `{ actor: string; children }` | 动作描写，楷体，缩排 |
| `StageCue` | `{ text: string }` | 降级摘要：`〔…〕` 居中楷体小字，颜色 `stagecue-fg`。文本来自服务端模板（D-013），组件不拼接 |
| `PrivateInset` | `{ title: string /* "私下 · 王五与周衡（两条）" */; note: string /* "只有你看得见" */; children; expanded; onToggle }` | 作者视图内嵌私聊：靛色细线包裹、缩排；`web` 只在作者视图渲染它 |
| `DirectorNote` | `{ to: string; children }` | 幕前指令：灰底楷体，"→ 张三" |
| `AnnotationMark` | `{ tone?: 'vermilion'; children }` | 红批：直接写在纸上的楷体红字，用于线头、事后关联 |
| `ReminderCard` | `{ text: string; source?: string /* "（世界 · 兄长的钥匙）" */; onAcknowledge(); onUse?(); useLabel?: string /* "这幕用它" */ }` | 事前提醒：纸边贴条；两个动作都是一下点选（§17.1-4） |
| `RunProgress` | `{ round: number; roundsTotal: number; whoseTurn?: string; awaitingHuman?: boolean }` | 文字："第二轮 · 周衡在出手"；无百分比 |
| `CostLine` | `{ label: string; value: string; secondary?: string }` | "累计 ¥3.84 · 12.6万 字符"；纯文字 |

排版细节：戏文首行不缩进、段间距 0.6em；台词引号用 `「」`；旁白与动作用楷体并降一级字号；人名用小型大写替代品——中文下以字重 600 表达。

## 6. 轨道图原语

轨道图布局（谁在哪一列、哪些幕折叠）由 `@fireside/domain.layoutTrackGraph(TimelineView)` 计算，输出坐标；本包只画：

```ts
interface TrackNodeProps { x; y; kind: 'canon' | 'parallel' | 'extra'; label: string /* "第八幕" */; title?: string;
  status?: 'committed' | 'draft'; keyAct?: boolean /* 命门 → Stamp */; selected?; onClick(); onKeyDown() }
interface TrackEdgeProps { from: {x,y}; to: {x,y}; kind: 'canon' | 'parallel' | 'extra' /* 墨实线 / 靛实线 / 墨虚线 */; curved?: boolean }
interface FoldedRangeProps { x; y; height; label: string /* "第四至七幕 ⌄" */; onExpand() }
interface BranchLabelProps { x; y; name: string; kind; costLabel?: string /* "已花 ¥1.12" */; isCanon?: boolean }
```

- 容器 `TrackCanvas` 是一张**画在纸上的**竖向轨道图（幕序向下），不是自由画布，也不是 git graph（原型否决记录）。
- 节点用 `<button>` 语义（SVG `foreignObject` 或覆盖层）保证键盘可达；`Tab` 沿幕序、`←/→` 在同深度的分支间移动。

## 7. 打印样式表

导出 `print.css`，由导出预览页与舞台页共同引用：

```css
@media print {
  [data-plane="desk"], .fs-tray, .fs-banner, .fs-topbar, .fs-cost { display: none !important; }
  .fs-paper { box-shadow: none; background: #fff; color: #000; max-width: none; }
  .fs-act { break-before: page; }          /* 每幕一页起 */
  .fs-act:first-of-type { break-before: auto; }
  .fs-gm-notes { background: #eee; border-left: 3px solid #999; padding: .5em 1em; }   /* 只有主持人看的 */
  .fs-boxed { border: 1px solid #000; padding: .75em 1em; }                            /* 读给玩家听的 */
  .fs-private-inset { border-color: #666; }  /* 私下场次在剧本里不是秘密（PRD §6.5），照常打印 */
  .fs-stagecue { font-style: normal; }
  a[href]::after { content: none; }
}
```

## 8. 可访问性基线

| 项 | 要求 |
|---|---|
| 对比度 | 语义对 ≥ 4.5:1（正文）、≥ 3:1（大字与静默文字）；CI 计算 |
| 焦点 | 统一 `--fs-s-color-focus` 2px 外描边；不移除 outline |
| 键盘 | Dialog / Drawer 焦点圈禁 + `Esc` 关闭 + 返回触发元素；Popover `Esc`；Tabs 方向键；轨道图见 §6 |
| 播报 | `ScriptPaper` 内 `aria-live="polite"` 区域；SSE 追加事件时以 ≤ 1 次 / 2 秒的频率播报"周衡说了话"（不读全文，避免刷屏）；`run.awaiting_human` 用 `aria-live="assertive"` |
| 动效 | `prefers-reduced-motion: reduce` 下 duration 置 0，Stamp 不做盖印动画 |
| 语义 | Badge 的 `glyph` 必须配 `aria-label` 全文；Stamp 有 `role="img" aria-label="命门"` |
| 触控 | 席位牌、节点、按钮最小 40×40 命中区 |

## 9. Storybook 组织与视觉方向比对

```
packages/ui/.storybook/
packages/ui/src/**/*.stories.tsx
  Tokens/      色板、字体角色、材质样例（自动从 CSS 变量生成）
  Controls/    Button（含 cost 插槽三态）、Toggle（locked / later）、Badge、Banner、SegmentedControl、Stamp
  Script/      Narration、Speech、Action、StageCue、PrivateInset、DirectorNote、ReminderCard、一整页稿纸样例
  Track/       TrackCanvas 三种线型、折叠、命门
  Patterns/    总结浮层骨架、席位弹层、节点弹层（仅布局，无数据）
```

- 全局工具栏两个开关：`theme`（light / dark）与 `direction`（study / atlas / theatre），切换即验证 §3 的"不重挂载"。
- 视觉方向比对：`storybook test-runner` 对 `Patterns/*` 与 `Script/一整页稿纸` 生成 3 × 2 网格截图，产出到 `packages/ui/visual/<story>.png`，评审时并排比较空间层次与阅读舒适度（原型验收说明 §02 的比较方法），而不是只比配色。

## 9a. 文件与导出约定

```
packages/ui/src/
├── tokens/           primitive.css · semantic.<direction>.<theme>.css ×6 · component.css · index.ts（导出令牌名常量，供测试计算对比度）
├── theme/            ThemeRoot.tsx
├── controls/         Button · Toggle · Dialog · Drawer · Popover · Toast · Tabs · Field · Textarea · Badge · Banner · Table · Skeleton · SegmentedControl · Stamp
├── layout/           TwoPlaneLayout · Tray · Rail · SeatCard · Stack · Inline · Page
├── script/           ScriptPaper · ActHeader · FoldedActs · Narration · Speech · Action · StageCue · PrivateInset · DirectorNote · AnnotationMark · ReminderCard · RunProgress · CostLine
├── track/            TrackCanvas · TrackNode · TrackEdge · FoldedRange · BranchLabel
├── print.css
└── index.ts          唯一公开出口；导出快照受 T-FE-ARCH-04 保护
```

- 每个组件一个目录：`<Name>.tsx` `<Name>.css`（只用 `--fs-s-*` / `--fs-c-*`）`<Name>.stories.tsx` `<Name>.test.tsx`。
- 组件不接受 `style` prop（防止绕过令牌）；接受 `className` 仅用于布局定位。
- 所有文案 props 类型为 `string | ReactNode`，本包 `src/` 内不得出现中文字面量（lint：`no-literal-copy`），保证禁用词校验只需覆盖 `web` 的资源文件。

## 10. 验收与测试

本包不直接对应 AC-FE 编号，但承担：AC-FE-SHELL-04（主题切换与恢复）、AC-FE-SHELL-03（组件内无硬编码文案，禁用词零命中）、AC-FE-LINES-01（三种线型与命门印）、AC-FE-STAGE-05（舞台提示样式）、AC-FE-EXPORT-03（打印样式）。测试用例编号 `T-FE-UI-*`，见 `07-testing.md §3、§4、§9`。

守护的不变式：INV-8（§4.2 禁止组件、`mono` 字体不出现于用户面）。
