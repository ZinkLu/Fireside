# 12 · 剧本外壳、故事主题过渡与舞台（目标，D-068）

| | |
|---|---|
| **状态** | 目标 / 待实现。2026-10-14 用户评审后定稿；实现前以 [05](05-screens.md) §3、[11](11-information-architecture.md) §2.2、[08](08-story-themes.md) §5 描述的现状为准 |
| **决策** | [D-068](../40-delivery/04-decisions.md)：剧本内用「剧本侧栏」；故事主题的颜色作用到整个界面并渐变过渡；舞台只留正文与一个主操作；瞬时状态一律浮层提示 |
| **取代** | 11 §2.2「剧本顶栏」；05 §3 的舞台布局（含工作区未提交的三栏方案：左幕目录 / 中稿纸 / 右人物检查）；08 §2「应用控件保持稳定」中关于颜色的部分 |
| **不改** | API、权限（`canSee`）、查询键、实时消息、模块登记表里的名称；纯前端改动，`check:api` 不应有差异 |

## 0. 评审结论（为什么改）

在演示数据副本上截图（桌面 1440×900、1100×800，手机 390×844；作者视图；已定稿、草稿、空剧本三种状态）：

1. **主题割裂**：只有稿纸套用故事主题。例如「海港主题」的蓝色稿纸嵌在默认灰绿的侧栏和控件中间，进入剧本没有「换场」感。
2. **正文之前有四层控件**：面包屑 + 标题 + 累计花费 + 视角徽标 → 七个模块页签 → 故事线选择 + 「角色 n 与内心独白」+「写下一幕」→ 幕目录（含「加载更早的幕」）。桌面首屏正文从 y≈660 才开始；手机首屏没有一行正文，模块页签还被横向截断（「导出与…」）。
3. **幕导航重复**：左侧幕目录和稿纸里折叠的旧幕行做同一件事。旧幕行桌面每行 86px、手机 170px。
4. **常显按钮过多，主次不分**：每句台词旁都有「配音」；幕标题旁有「已定稿 / 配音 0/16 / 查看事件」；草稿托盘里「方向与工具」下面还有三层折叠（调整方向与在场角色 / 旁白与私下对话 / 重推或弃掉草稿）；人物栏有「调用记录」按钮，外加一段说明文字。
5. **提示挤占版面**：「连接中断，正在重连…」是插在剧本顶栏上方的整宽横幅，实测把整页往下推了 67px；角色视图的说明横幅也占一整行。
6. **浮层互相遮挡**：通知栈和 Agent 悬浮球都在右下角，叠在一起；悬浮球还会压住人物栏正文和首页世界列表的右侧统计。

## 1. 原则

1. **一屏一个焦点。** 舞台的焦点是稿纸正文，加上当前状态下唯一的主操作（开幕 / 继续推演 / 这一幕定稿 / 出手）。
2. **渐进披露，不是藏起来。** 次要操作收进「本幕操作」菜单、「本幕工具」抽屉、人物面板，或者悬停 / 聚焦时显示；每个操作仍只有一个固定位置（11 §1 原则 1）。菜单按内容命名，不设「更多」之类的收纳入口（11 §1 原则 2 约束的是导航模块，本节约束的是页内操作，两者一致）。
3. **状态不挤版面。** 瞬时状态和后台结果用浮层提示；跟某个表单或对象绑定的错误、冲突与空态留在原处（§5.3）。任何提示出现或消失都不得让正文位移。
4. **进入剧本 = 灯光换场。** 颜色约 0.7s 渐变，同时品牌位从「Fireside」变成世界名；离开时反向。不允许瞬切。`prefers-reduced-motion: reduce` 时直接切换。
5. **触屏有等价入口。** 改成悬停显示的控件，在触屏上必须能点出来；键盘聚焦等同悬停。

## 2. 剧本外壳

### 2.1 范围

- 作者视图与自有席位视图下的 `/channels/:channelId/*`（AppShell 内）用剧本侧栏（§2.3）。
- `/theatre/:channelId`（访客外壳，不在 AppShell 内）只套用 §3 的主题过渡，不改外壳。
- 世界页 `/worlds/:id` 不在范围：主题属于剧本（08 §4），世界目前没有主题数据。世界级主题要先有数据，另立决策。剧本内的「世界与设定」页属于剧本路由，会随剧本主题变色。

### 2.2 品牌位变形

| | 书房模式（剧本外） | 剧本模式 |
|---|---|---|
| 图标位 32×32 | 火焰标志（链接到 `/`） | 返回按钮（左箭头，`aria-label="返回首页"`）；角色视图隐藏 |
| 第一行 | `Fireside`（叙事字体，display 字号） | 世界名（叙事字体，`--fs-font-size-2xl`，单行省略，完整名放 `title`）；作者视图链接到 `/worlds/:id`，角色视图为纯文本 |
| 第二行 | — | 剧本名（界面字体，`--fs-font-size-sm`，`--fs-color-muted`，至多两行省略），链接到舞台 |

- 世界名与剧本名相同时（示例里常见），只显示剧本名一行。规则同现在 `ChannelTopBar` 的 `world.name !== channel.title`。
- 品牌块高度在两种模式下**固定且相等**（建议 64px），下面的导航不随文字变化上下跳。
- 数据未就绪时继续显示 `Fireside`，不闪空；资料就绪时才变形（§3.4 的同步规则）。
- **动画**：两层叠在同一个网格格子里（`grid-area: 1 / 1`）。
  - 进入剧本：`Fireside` 层透明度 1→0、上移 6px、模糊 0→2px，280ms，`cubic-bezier(.4,0,1,1)`；世界名层透明度 0→1、从下方 8px 移入，420ms，延迟 160ms，`--fs-ease-enter`；剧本名同样移入，延迟 240ms。火焰与返回箭头在图标位交叉淡变。
  - 离开剧本：反向。剧本层 240ms 淡出，`Fireside` 层延迟 120ms、360ms 淡入。
  - 剧本之间直接切换（最近的剧本、浏览器前进后退）：旧剧本层以 `channelId` 为键保留到淡出结束（200ms），新层 320ms 淡入。
  - 全程不超过 700ms，与颜色过渡对齐。减少动态效果时只做 120ms 透明度切换，或直接切换。
  - 正在淡出的层加 `aria-hidden` 与 `inert`。
- `document.title`：书房为「Fireside」；剧本内为「剧本名 · 模块名 · Fireside」。
- 手机（≤760px）：顶栏左侧的「Fireside / 剧本」换成一行「世界名 · 剧本名」（省略），只做淡变，不做位移。

### 2.3 剧本侧栏

宽度不变（222px；≤1180px 为 200px）。剧本侧栏是一个纵向弹性布局：品牌块与「创作」导航固定在顶部，「管理」与底部信息固定在底部，**只有幕目录区域滚动**（`flex: 1; min-height: 0; overflow: auto`）。

```text
[‹] 灰港                      ← 品牌块（§2.2）
    长夜的信（主线与分支）

舞台                          ← 创作：STORY_MODULES 中 group = 创作，按 canSee 过滤
世界与设定
故事线
故事诊断

幕目录 12          正传 ▾      ← 只在舞台上出现（§2.5 插槽）；故事线选择只在作者视图、多于一条故事线时出现
  加载更早的幕                 ← hasMore 时的文字按钮
  第七幕  未命名幕
  …
▍ 第十二幕  未命名幕   ·        ← 当前幕：强调色左边线 + 浅底，aria-current="location"；草稿带小圆点

───────
调用记录                       ← 管理：group = 管理，按 canSee 过滤，字号略小
导出与发布
剧本设置
累计 ¥21.63 · 作者视图 · 全知   ← 底部信息（花费按 canSee(usage)）
✦ 创作助手                     ← 原悬浮球的入口（§2.6）
```

- 导航项沿用书房侧栏的样式（`.primary-nav a` 的尺寸、悬停与 `.active`）。剧本模块不加图标，避免为新图标另起名字。
- 侧栏正文的切换（书房导航 ↔ 剧本侧栏）随路由立即发生，并做 250ms 淡入；品牌位与颜色按 §3.4 的就绪时机一起变化。
- **角色视图**：没有返回按钮；创作只列 `canSee` 允许的模块（通常是舞台、世界与设定）；没有管理组；底部信息换成视角标记「张三 · 角色视图」，未锁定时带「回到作者视图」（`terms.backToAuthor`）。原 `ViewBanner` 整宽横幅取消，改为这个标记加上切换时的一次浮层提示：「已切换到张三的角色视图：仅显示该角色可见的内容。」
- **手机**：侧栏仍是抽屉（`≡`），内容同上；顶栏右侧在角色视图显示视角标记的简写（头像字 + 角色名）。
- 幕目录项：深度标签（xs、muted）+ 标题（sm、至多两行）+ 场景地点（xs，可省）。挂载和切幕时把当前项滚入可见区（`block: "nearest"`）。空剧本显示「开幕后，这里会列出故事的每一幕。」

### 2.4 内容区

- `ChannelLayout` 不再渲染 `ChannelTopBar`（面包屑、剧本标题、页签、花费、视角徽标都已迁走）和 `ViewBanner`。删掉这两个组件。
- 各剧本子页保留自己的 `<h1>`（已取自 `STORY_MODULES`）。舞台的 h1 仍是视觉隐藏的「舞台」，可见标题是幕名。
- 剧本内子页的抬头规则见 §6：标题加至多一个主操作。

### 2.5 插槽结构（实现约束）

侧栏 DOM 属于 AppShell，但剧本侧栏和幕目录需要剧本作用域（视角客户端、`useStageModel`）。用 React portal，保证上下文来自剧本作用域：

1. `AppShell` 提供 `ShellSlotsContext`，含侧栏正文节点（用回调 ref 存进 state）。路由匹配 `/channels/:channelId/*` 时不渲染书房导航，把正文节点留给剧本侧栏。
2. `ChannelLayout` 用 `createPortal(<StorySidebar/>, sidebarBody)` 渲染剧本侧栏。`StorySidebar` 内部留一个幕目录插槽节点，节点 state 放在 `ChannelLayout`，经 `StorySidebarSlotsContext` 提供给 `<Outlet/>`。
3. `StagePage` 用 `createPortal(<ActIndex model={model} …/>, indexSlot)` 渲染幕目录。`useStageModel()` 只在 `StagePage` 调用一次，分页状态不分叉。
4. 品牌位不经插槽，读 §3.4 的 `activeStory` 存储（含剧本身份）。AppShell 自己不发剧本请求，因此角色视图下不会用作者客户端读剧本。

### 2.6 Agent 悬浮球

- 剧本路由内（桌面）不显示悬浮球。它菜单里的三项在剧本侧栏都有位置：「调用记录」「剧本设置」（席位与 Agent 分区）在管理组，「创作助手」在侧栏底部（调 `useAuthoring()` 打开，与悬浮球同一动作）。
- 书房路由（桌面）保留悬浮球。`.workspace-content` 底部留白不少于 96px，保证最后一行内容能滚到悬浮球上方（修复首页世界列表右侧被遮挡）。
- 手机继续把入口放在应用顶栏，不变。
- 11 的模块地图与 `AgentOrb.tsx` 顶部注释同步改写。

## 3. 故事主题作用到整个界面

### 3.1 作用范围

| 变量 | 剧本外 | 剧本内（`ChannelScopeProvider` 之下，含剧场） |
|---|---|---|
| 颜色与背景：`--fs-color-*`、`--fs-chart-*`、`--fs-background-*` | 默认主题 | 故事主题，写在根元素 `document.documentElement` 上 |
| 字体 `--fs-font-narrative`、密度 `--fs-space-*` / `--fs-control-height` / `--fs-density`、圆角 `--fs-radius-*` | 默认主题 | 只作用于阅读面（稿纸、剧场正文），由 `useStoryThemeSurface` 写在阅读面元素上 |

控件尺寸进出剧本保持不变：密度和圆角不改全局，避免布局跳动。颜色由根元素统一提供，阅读面不再写颜色变量，否则阅读面会先于外壳瞬间变色。

### 3.2 主题包改动（`@fireside/theme`）

1. `storyChromeSpec(story: ThemeSpec): ThemeSpec` 返回 `{ ...DEFAULT_THEME, light: story.light, dark: story.dark, background: story.background }`，供根元素使用。
2. `surfaceThemeVariables(input, mode)` 只返回字体、间距、密度、控件高度、圆角这几组变量，供阅读面使用。
3. 抽出 `applyVariables(element, variables)`：保留现有的分层清理逻辑。`applyTheme(element, input, mode)` 改为基于它实现，行为不变。
4. **背景改成可插值的形状**：三种背景都用同一组已注册的变量表达，背景图字符串本身固定不变。

   | 变量 | 语法 | 纯色 | 渐变 | 点纹 | 网格 |
   |---|---|---|---|---|---|
   | `--fs-background-start` / `-end` | `<color>` | 都取 primary | primary / secondary | primary / secondary | primary / secondary |
   | `--fs-background-angle` | `<angle>` | 规格角度 | 规格角度 | 规格角度 | 规格角度 |
   | `--fs-background-grain` | `<color>` | primary 加 `00` 透明度 | 同左 | mark | 透明 |
   | `--fs-background-grid` | `<color>` | 透明 | 透明 | 透明 | mark |

   `--fs-background-image` 固定为：
   `radial-gradient(var(--fs-background-grain) .6px, transparent .6px), linear-gradient(var(--fs-background-grid) 1px, transparent 1px), linear-gradient(90deg, var(--fs-background-grid) 1px, transparent 1px), linear-gradient(var(--fs-background-angle), var(--fs-background-start), var(--fs-background-end))`

   `--fs-background-size` 固定为 `5px 5px, 32px 32px, 32px 32px, cover`。这样纯色、渐变、纹理之间切换时，起止色、角度和纹理色都能连续插值，纹理会淡入而不是突然出现。对比度检查（`backgroundStops`）照旧覆盖起止色。
5. 新增非颜色常量 `--fs-duration-theme: 700ms`、`--fs-ease-theme: cubic-bezier(.4, 0, .2, 1)`。
6. 导出过渡变量清单 `THEME_TRANSITION_TOKENS`（名称加语法）。规则：`themeVariables(DEFAULT_THEME, "light")` 中值为字面颜色的键，加上 `--fs-background-angle`。值是 `var(...)` 的别名（图谱色、`--accent` 等兼容名）不注册。
7. `scripts/generate-tokens.mjs` 据清单在 `tokens.css` 里生成以下内容（`pnpm --filter @fireside/theme tokens`）：
   - 每个变量一条 `@property --x { syntax: "<color>"; inherits: true; initial-value: <默认浅色值>; }`。
   - `:root { transition-property: <清单>; transition-duration: var(--fs-duration-theme); transition-timing-function: var(--fs-ease-theme); }`
   - `@media (prefers-reduced-motion: reduce) { :root { transition-duration: 0s; } }`

### 3.3 过渡机制与约束

- 只在根元素声明 `transition`，子元素继承每一帧的插值。不对 `*` 声明。
- **注册后计算值的格式会变**：`getComputedStyle(...).getPropertyValue("--fs-color-x")` 返回 `rgb(...)`，不再是十六进制。实施时检查所有读取这些变量的代码（`grep -rn 'getPropertyValue("--fs-'`，含图谱绘制），确认都接受 `rgb()`/`rgba()`。
- `ThemePreview` 在自己的元素上写全部变量，不声明过渡，预览即时更新，不受影响。
- `meta[name="theme-color"]` 跟随当前根主题的背景色。
- 打印样式照旧回到 Canvas 颜色（`system.css` 的打印规则）。
- **性能**：根元素上的继承变量每帧会引起整页样式重算。验收见 AC-THEME-06：已加载 1000 条以上事件的舞台，过渡期间不低于 30fps。达不到时，把清单缩到大面积颜色（bg、canvas、surface、raised、panel、overlay、text、muted、faint、border、border-soft、accent 系、背景五项），状态色等在过渡结束时一次切换，并在本节记下实测数据。
- 不采用 View Transitions API 做整页交叉淡变：它在过渡期间截获指针事件，且快照会冻结正在推送的稿纸内容（见 D-068 的否决理由）。

### 3.4 生命周期与同步（`features/themes`）

1. `activeTheme.ts` 扩展为 `activeStory` 存储：`{ owner, channelId, spec: ThemeSpec | null, identity: { title, worldName, worldId } | null, ready: boolean }`。保留「新路由的拥有者不会被旧路由清掉」的语义。
2. `StoryThemeBinding` 在剧本作用域内读取 `useStoryTheme`、`useChannel`、`useWorld`。剧本身份与主题都返回后（主题失败也算返回，此时用默认颜色），或等满 800ms，**一次**写入存储。品牌位变形和颜色过渡因此在同一帧开始。
3. `app/Theme.tsx` 是根元素唯一的写入者，计算 `spec = active?.spec ? storyChromeSpec(active.spec) : DEFAULT_THEME`。不再在根元素上叠第二层，避免偏好变化重设时层序错乱。
4. **剧本之间直接切换不经过默认主题**：新剧本的主题未返回时，根元素保持上一部剧本的颜色（最多 800ms），返回后直接从旧色过渡到新色。
5. 离开剧本时存储清空，根元素过渡回默认主题，品牌位反向变形。
6. 在剧本设置里保存主题后，存储更新，根元素颜色渐变到新主题；切换浅色 / 深色偏好也走同一过渡。
7. `useStoryThemeSurface` 改为只写 `surfaceThemeVariables`。

## 4. 舞台

### 4.1 布局

| 宽度 | 结构 |
|---|---|
| ≥1280px | 剧本侧栏 + 内容区。内容区有：顶部吸附的幕栏、居中的单幕稿纸（正文最大宽 72ch）、底部吸附的创作坞。人物面板打开时在右侧占 320px 列，稿纸保持正文宽度并左移；默认收起 |
| 761–1279px | 同上，但人物面板以右侧抽屉（`Drawer`）打开，覆盖在正文上 |
| ≤760px | 侧栏进抽屉；幕栏标题换成场次选择；创作坞固定在视口底部（带安全区留白），稿纸底部留出坞的高度（用 ResizeObserver 写入 `--stage-dock-height`）；人物面板以抽屉打开 |

「创作坞」（dock）是设计文档用语，不是界面文案。

### 4.2 幕栏

- 吸附在内容区顶部，高 48px。背景用 `color-mix(in srgb, var(--fs-color-bg) 88%, transparent)` 加 6px 背景模糊；页面滚动后才显示底部细线。
- 左侧：「第十二幕 · 未命名幕」（sm）加状态标签：「草稿」（强调色）、「已定稿」（muted）、「历史幕 · 只读」（查看非最新幕时）。手机上这一块换成 `Select`（`aria-label="查看场次"`），列出已加载的幕。
- 右侧，从左到右：
  1. 「连播本幕」：图标按钮，带文字提示。只在本幕有已配音句子时出现，来自 `ActVoiceActions` 的播放部分。
  2. 「人物」：带文字的按钮，`aria-expanded` / `aria-controls` 指向人物面板。
  3. 「本幕操作」：图标按钮（⋯），`aria-label="本幕操作"`，打开菜单。菜单项：
     - 「配音 已配/总数」：作者可见，打开现有的批量配音对话框，来自 `ActVoiceActions` 的配音部分。
     - 「查看事件」/「返回阅读」：切换每句的事件详情链接。
- 菜单需要在 `@fireside/ui` 新增 `Menu` 组件（触发按钮加菜单面板；`role="menu"` / `menuitem`；方向键、Home/End、Esc、首字母跳转；选中或点外部即关闭；焦点回到触发按钮）。弹层定位复用 `useChoicePopover` 的做法。web 不得手写原生按钮（ESLint 规则）。

### 4.3 稿纸（舞台）

- **只渲染选中的幕**（默认最新一幕），不再渲染其他幕的折叠行，因为幕目录已在侧栏。`ScriptPaper` 新增 `layout: "single-act" | "all-acts"`：舞台用 `single-act`；剧场暂时保留 `all-acts`（现有折叠行为）。
- 幕首：深度标签（xs、强调色）→ 幕名（叙事字体、display 字号）→ 场景行（时间 · 地点 · 室内/室外）。幕首不再放任何按钮。
- **场景图**（`ScenePlate` 的 scene 槽位）作为幕首上方的横幅：稿纸全宽，最高 260px，`object-fit: cover`，中等圆角，底部渐隐到页面背景，点击打开原图（现有链接）。封面槽位不在舞台显示，它属于首页书册。
- **配乐 / 环境音**：放在场景行下方，一行紧凑播放控件（用户点击才播放，规则不变），不再各占一个折叠块。
- 人物名保持强调色的名字按钮，点击后打开人物面板并选中该人物（现有 `onInspectSeat`）。
- **逐句配音控件**（`VoiceLineControl`）：
  - 能悬停的设备（`@media (hover: hover)`）：默认透明度 0，悬停该句或焦点在该句内（`:focus-within`）时显示。正在播放、生成中或失败的句子常显。
  - 触屏（`hover: none`）：已有音频的句子常显一个小播放图标。轻点句子正文（不含链接和按钮）切换该句的选中态（`.is-selected`），选中时显示完整控件。
  - 控件绝对定位在正文右侧的栏外区域，出现和消失都不引起文字重排。窄屏没有栏外空间时，浮在该句右上角并带底色。
- 「查看事件」模式下，每句的「事件详情」链接放在同一栏外区域。
- **幕末翻页**：左侧「‹ 上一幕 · 第十一幕 名称」，右侧「下一幕 · … ›」，只在相邻幕存在时出现。上一幕未加载（`hasMore`）时，先加载更早的幕再跳转。
- 深链 `?act=`、`focus_act_id`、跟随最新、超过 200 条的虚拟窗口、polite 计数播报，规则都不变（05 §3、04 §4）。
- 空剧本：稿纸显示「稿纸还空着」与一句说明（现有文案），创作坞直接展开开幕表单，并把焦点放进方向输入框。

### 4.4 创作坞

位于稿纸栏底部，`position: sticky; bottom: 0`，与稿纸同宽。面板底色、顶部阴影、上方两角大圆角。展开后最高 50vh，内部滚动。

**作者**：

| 状态 | 坞的内容 | 主操作 |
|---|---|---|
| 还没有幕 | 展开的开幕表单：「本幕方向」文本框（3 行，自动聚焦）+「标题与演出设置」折叠 +「开幕」 | 开幕 |
| 最新幕已定稿、没有草稿 | 收起时是一行输入「写下一幕的方向…」加上「开幕」。聚焦或点击后展开成开幕表单。Esc 收起，已输入的内容保留 | 开幕（有方向后才可用） |
| 草稿，未在推演 | 左：「草稿 · 本幕花费 ¥x」。右：「本幕工具」（角标为提醒数加对话申请数）、「生成总结」或「查看总结」、「这一幕定稿」、「继续推演 约 ¥x ×n」。没有总结时主按钮是继续推演；有总结时主按钮是这一幕定稿 | 唯一 |
| 推演中 | 「推演中：第 n 轮 · 张三在出手」+ 细进度动画 +「停止推演」 | 停止推演 |
| 等待真人 | 「等待 张三 提交」+「跳过此回合」「由 AI 代演此回合」+「切换到该席位」（仅限自己占的席位） | — |
| 上次推演失败 | 草稿态，坞内多一行提示「上次推演失败，可以重试。」（不是横幅） | 继续推演 |
| 查看历史幕 | 「历史幕 · 只读」+「查看当时的创作方向」（在坞内展开）+「返回当前草稿」或「回到最新一幕」 | 返回 |

手机（≤760px）上，草稿态的坞只放「本幕工具」和主按钮两个控件，其余操作（生成总结 / 查看总结、非主的定稿或继续推演）放进本幕工具抽屉最上面的「本幕进度」一节。这一节只在手机上出现。

**角色视图**（原 `HandTray`）：

| 状态 | 坞的内容 |
|---|---|
| 左侧常驻 | 自己的画像（有则显示）与「张三」。档案链接移到人物面板 |
| 轮到我 | 「轮到你」+ 台词、动作两个输入 +「出手」（主按钮）。保留 assertive 播报「轮到张三出手」 |
| 别人的回合 | 「李四在出手…」或「等待其他角色完成回合…」 |
| 未开幕 / 已定稿 / 本轮结束 | 现有的状态文字 |
| 私下对话 | 右侧「私下对话 n」按钮打开抽屉，里面有已开的私下对话与「申请私下对话」 |

### 4.5 本幕工具（抽屉）

由坞上的「本幕工具」打开，标题为「本幕工具 · 第四幕 名称」。各节用小标题顺序排列，**不嵌套折叠**：

1. （仅手机）本幕进度：坞里放不下的推进操作。
2. 方向：现有 `DirectionEditor`，包括粒度、本幕方向、方向建议、在场、标为关键幕、保存方向；推演中禁用。
3. 提醒：`ReminderList`。
4. 旁白：输入框加「写下旁白」。
5. 私下对话：`OpenSubChannelForm`、`SubChannelItem` 列表、私下对话申请列表。
6. 重推或弃掉：「重推这一幕」「弃掉这一幕」（危险操作；保留现有确认对话框），放在抽屉最底部。

### 4.6 人物面板

- 默认收起。打开方式：幕栏「人物」，或点击稿纸里的人物名（同时选中该人物）。开合状态按标签页记在 sessionStorage，默认收起。
- ≥1280px 为右侧列，面板头部有关闭按钮；<1280px 为抽屉。关闭后焦点回到触发处。
- 页签：「登场人物」、「伏笔 n」（伏笔页只在作者视图出现）。
- 登场人物页：人物选择（头像或首字、名字、在场标记）→ 选中人物卡（名字用叙事字体；AI 演绎 / 真人演绎 / 空席；简介）→ 本幕内心独白列表（只从当前视角已返回的本幕事件中筛选，规则不变）。人物卡右上角有「人物操作」菜单（`Menu`）：调用记录（作者）、由我扮演（`terms.takeSeat`）、交给 AI 演绎、管理席位、进入剧场。原来常显的「调用记录」按钮和说明文字删除，调用记录抽屉本身不变（`TraceList` 按 `act_id` + `seat_id` 过滤，打开才查询）。
- 伏笔页：`AnnotationsPanel` 列表。「收线」在可悬停设备上随行悬停或聚焦显示，触屏常显。
- 角色视图默认选中自己的席位，档案链接（原 HandTray 的「查看档案」）放在人物卡里。

### 4.7 按钮去向清单（审查用）

| 现在的位置 | 控件 | 去向 |
|---|---|---|
| 剧本顶栏 | 面包屑「首页 › 世界 › 剧本名」 | 侧栏：返回按钮 + 世界名（链接）+ 剧本名 |
| 剧本顶栏 | 累计花费、「作者视图 · 全知」 | 侧栏底部信息 |
| 剧本顶栏 | 舞台 / 世界与设定 / 故事线 / 故事诊断 | 侧栏「创作」 |
| 剧本顶栏 | 调用记录 / 导出与发布 / 剧本设置 | 侧栏「管理」 |
| 舞台工具条 | 故事线选择 | 侧栏幕目录标题行（多条故事线时） |
| 舞台工具条 | 「角色 n 与内心独白」 | 幕栏「人物」 |
| 舞台工具条 | 「写下一幕」/「工具」 | 创作坞（常驻） |
| 舞台工具条（手机） | 查看场次 | 手机幕栏标题 |
| 幕目录栏 | 加载更早的幕 | 侧栏幕目录顶部的文字按钮 |
| 稿纸 | 其他幕的折叠行 | 删除；幕末上一幕 / 下一幕 |
| 幕首 | 已定稿 / 草稿 | 幕栏状态标签 |
| 幕首 | 连播本幕 | 幕栏图标按钮 |
| 幕首 | 配音 已配/总数、查看事件 | 幕栏「本幕操作」菜单 |
| 每句 | 播放 / 配音 / 重配 / 重试配音 | 悬停或聚焦时在栏外显示；播放中、生成中、失败的常显；触屏轻点显示 |
| 布景 | 场景图 / 封面折叠块 | 场景图作幕首横幅；封面不在舞台显示 |
| 布景 | 配乐 / 环境音 | 场景行下的紧凑播放 |
| 草稿托盘 | 当前草稿、本幕花费 | 坞左侧状态 |
| 草稿托盘 | 继续推演 / 生成总结 / 查看总结 / 定稿 | 坞右侧，只有一个主按钮 |
| 草稿托盘 | 方向与工具 › 三层折叠 | 「本幕工具」抽屉，五节，不嵌套 |
| 人物栏 | 登场人物列表 | 人物面板（默认收起） |
| 人物栏 | 「调用记录」按钮与说明 | 人物操作菜单 |
| 人物栏 | 席位与演绎（由我扮演 / 交给 AI / 管理席位 / 进入剧场） | 人物操作菜单 |
| 人物栏 | 伏笔 | 人物面板「伏笔」页签 |
| 全局 | Agent 悬浮球 | 剧本内隐藏；侧栏底部「创作助手」 |
| 全局 | 「连接中断，正在重连…」横幅 | 浮层提示（§5.2） |
| 全局 | 角色视图横幅 | 侧栏视角标记，加切换时一次提示 |

### 4.8 无障碍

- 地标：剧本侧栏 `nav aria-label="剧本导航"`；幕目录 `nav aria-label="幕目录"`；幕栏 `role="toolbar" aria-label="本幕"`；坞 `section`，作者视图 `aria-label="创作"`，角色视图 `aria-label="出手"`（e2e 里的 `.hand-tray` 定位器随之调整）。
- 打开抽屉时焦点到抽屉标题，关闭后回到触发按钮。坞展开时焦点进方向输入框。
- 稿纸的 polite 计数区与角色的 assertive「轮到…出手」保留。

## 5. 提示与状态

### 5.1 浮层提示（升级 `NoticeProvider`）

- 接口：`notify(text, tone?, options?)`。
  - `tone`：`info | success | warning | danger`。
  - `options`：`{ key?: string; duration?: number | "sticky"; action?: { label: string; onClick: () => void } }`。
  - 另加 `dismiss(key)`。
  - 同一 `key` 原位替换，不新增、不重放入场动画。没有 `key` 时，文字相同的提示去重（现有行为）。
- 位置：**视口顶部居中**。桌面上居中于内容区（左侧让开侧栏宽度），距顶 12px，宽不超过 440px；手机在应用顶栏下方 8px，左右各留 12px。不放在底部，避开创作坞和悬浮球。
- 时长：info / success 4s；warning 6s；danger 8s 或常驻带操作。悬停或聚焦时暂停计时。同时最多 3 条。
- 关闭：右侧 × 图标按钮（`aria-label="关闭提示"`），取代「知道了」文字按钮。
- 外观：raised 底色、`--fs-shadow-md`、左侧 3px 语气色边线。不整块染色，在任何故事主题下都清楚。
- 动效：入场淡入加下移 8px，180ms；退场淡出 140ms；减少动态效果时只淡入淡出。
- 无障碍：容器 `role="region" aria-label="通知"`；info / success 用 `role="status"`，warning / danger 用 `role="alert"`。
- `useAction` 的 `successText` 用 success 语气，失败用 danger（现在两者都走 info / danger）。

### 5.2 连接状态

`StreamBinder` 不再返回横幅，改为调用提示：

| 情况 | 提示 |
|---|---|
| `reconnecting` 持续超过 1.5s | key `connection`，warning，常驻，「连接中断，正在重连…」，带转圈图标 |
| 已显示上一条后恢复为 `open` | 同一 key 原位换成 success「已重新连接」，2s 后消失 |
| `closed` 且是访客 | 同一 key，danger，常驻，「故事连接已停止。若席位或会话发生变化，请刷新并联系邀请人。」，操作「刷新页面」 |

短于 1.5s 的抖动不提示。全过程版面不动（AC-NOTICE-01）。

### 5.3 什么留在原处

| 留在原处（行内） | 改为浮层提示 |
|---|---|
| 表单字段校验；某个编辑器自己的保存失败或冲突（世界编辑、Wiki 档案、故事主题）；空态；任务在自己面板里的进度（导入、导出）；某个区块的加载失败（`QueryState`，一行加「重试」） | 操作结果（已保存、已向驱动席申请……）；后台事件（席位安排已改变、推演失败）；连接状态；视角切换说明 |

持续的模式（角色视图）用外壳里的紧凑标记，不用横幅。

## 6. 全站同类问题

适用于每个页面的规则：

1. **抬头只占一行**：标题 + 至多一个主操作 + 一个次要入口；其余操作放进分区或「…操作」菜单。
2. **首屏见内容**：剧本内页面在 1440×900 下主要内容起点 y ≤ 200px；手机 390×844 下首屏至少一半是内容。
3. **提示按 §5.3**；页面里不再出现会被瞬时状态推开的横幅。
4. **同一导航只出现一次**：剧本内不再有页内面包屑或页签（侧栏已有）。
5. **悬停显示必须有触屏和键盘等价入口**（§1 原则 5）。
6. **浮层不遮挡**：悬浮元素不压正文和主操作；一个角落只放一类浮层。层级约定：内容 0、幕栏 10、创作坞 15、侧栏 30、抽屉 / 对话框 40、浮层提示 50、跳转链接 1000。

已发现、要随本设计一起处理的具体问题：

| 位置 | 问题 | 处理 |
|---|---|---|
| 首页（桌面） | 悬浮球压住世界列表右侧的统计与「打开世界」 | §2.6 底部留白 |
| 全局 | 通知栈与悬浮球同在右下角 | §5.1 顶部居中 |
| `app/ChannelLayout.tsx` | 连接状态是行内横幅 | §5.2 |
| `widgets/ViewBanner.tsx` | 角色视图整宽吸顶横幅 | §2.3 视角标记 |
| 剧本内全部子页（手机） | 模块页签横向截断 | 进侧栏抽屉 |
| `pages/ImportPage.tsx` | 运行中提示用整块 info 横幅 | 改成任务面板内的一行进度（低优先级） |

其余页面按 [09](09-ui-audit.md) §2 的路由表逐页截图检查（桌面 1440×900、1100×800，手机 390×844），套用上面六条规则，把发现补进本表再处理。**剧本内子页在剧本顶栏删除后必须逐页复查抬头**：世界与设定、故事线、对比故事线、故事诊断、调用记录、导出与发布、剧本设置、剧场。

## 7. 实施分期（交给实施者）

基线：工作区有上一轮未提交的舞台与首页改动（`CharacterInspector`、`stageWorkspace.css`、`LibraryCover`、`library.css`、`section-nav.css`、`e2e/library-stage.spec.ts` 等）。先由用户决定提交或另存，再在干净基线上按阶段实施。每个阶段单独提交，便于审查。

| 阶段 | 内容 | 主要文件 |
|---|---|---|
| A 提示与状态 | §5 全部；视角标记先放在现有外壳里；悬浮球底部留白 | `shared/ui/NoticeProvider.tsx`、`shared/ui/notice.ts`、`shared/api/useAction.ts`、`app/ChannelLayout.tsx`、`widgets/ViewBanner.tsx`（删）、`features/switchView.ts`、`ui/src/styles/system.css`、`app/shell.css` |
| B 主题过渡 | §3 全部 | `theme/src/index.ts`、`theme/scripts/generate-tokens.mjs`、`theme/src/tokens.css`（生成）、`theme/src/theme.test.mjs`、`app/Theme.tsx`、`features/themes/{activeTheme.ts,StoryThemeBinding.tsx,useStoryThemeSurface.ts}` |
| C 剧本外壳 | §2 全部 | `app/AppShell.tsx`、`app/ChannelLayout.tsx`、新 `widgets/StorySidebar.tsx`、`widgets/ChannelTopBar.tsx`（删）、`widgets/AgentOrb.tsx`、`app/shell.css`、`shared/modules.test.mjs` |
| D 舞台 | §4 全部；`@fireside/ui` 新增 `Menu` | `pages/StagePage.tsx`；`widgets/stage/` 新增 `ActBar.tsx`、`ActIndex.tsx`、`ActPager.tsx`、`StageDock.tsx`、`ActToolsDrawer.tsx`；改 `DriverTray.tsx`、`HandTray.tsx`、`OpenActForm.tsx`、`CharacterInspector.tsx`、`ScriptPaper.tsx`、`ScenePlate.tsx`、`AnnotationsPanel.tsx`、`widgets/voice/ScriptVoice.tsx`、`stageWorkspace.css`、`creative.css`；`ui/src/components/Menu.tsx` |
| E 全站检查与收尾 | §6；把 05 §3、04 §4、08 §2/§5、11 §2.2/§5、09 改写为现状；更新 06-implementation-audit | 文档与零散页面 |

每个阶段提交前都要跑：`pnpm typecheck && pnpm lint && pnpm test`、相关 e2e，并按 §6 截图三种宽度、逐张检查对齐、溢出和空白。没有接口变化，`pnpm check:api` 应保持无差异。

## 8. 验收

| 编号 | 验收 |
|---|---|
| AC-SHELL-01 | 进入 `/channels/:id` 后 0.8s 内，品牌位从「Fireside」变成世界名与剧本名；中途截图可见两层交叉淡变；离开时反向 |
| AC-SHELL-02 | 剧本内没有面包屑与页签行；侧栏「创作」「管理」按 `STORY_MODULES` 顺序与 `canSee` 过滤；角色视图只有允许的模块，没有返回按钮 |
| AC-SHELL-03 | 侧栏模式切换不让内容区和侧栏导航产生位移（品牌块高度恒定） |
| AC-SHELL-04 | 剧本内桌面不显示悬浮球，侧栏底部「创作助手」能打开创作助手；书房页面最后一行内容能滚到悬浮球上方 |
| AC-THEME-01 | 进入剧本 1s 后，根元素 `--fs-color-accent` 的计算值等于 `themeVariables(storyChromeSpec(故事规格), mode)` 的强调色；150ms 时介于默认色与故事色之间 |
| AC-THEME-02 | 模拟 `prefers-reduced-motion: reduce` 时直接切换，没有中间值 |
| AC-THEME-03 | 纯色、渐变、纹理背景之间切换没有瞬切：中间帧的 `--fs-background-start` / `-end` 为插值，纹理色从透明渐显 |
| AC-THEME-04 | 两部剧本之间直接切换时，强调色不经过默认主题 |
| AC-THEME-05 | 进出剧本时阅读面以外的 `--fs-control-height`、`--fs-space-*`、`--fs-radius-*` 不变 |
| AC-THEME-06 | 已加载 1000 条以上事件的舞台，主题过渡期间帧率不低于 30fps（Performance 面板记录），否则按 §3.3 缩小清单 |
| AC-STAGE-01 | 1440×900、作者、最新幕已定稿：内容区首屏可见按钮（不含侧栏）不超过 5 个；正文第一行 y ≤ 180px |
| AC-STAGE-02 | 390×844：首屏正文起点 y ≤ 160px；坞固定在底部且不遮挡最后一行 |
| AC-STAGE-03 | 桌面上逐句配音控件默认不可见；悬停或键盘聚焦该句时出现，文字不重排；播放中、生成中、失败的常显；触屏轻点句子可显示 |
| AC-STAGE-04 | 草稿态坞内主按钮唯一（无总结时继续推演，有总结时这一幕定稿）；本幕工具抽屉有方向、提醒、旁白、私下对话、重推或弃掉五节，不嵌套折叠 |
| AC-STAGE-05 | 人物面板默认收起；点击人物名打开并选中该人物；≥1280px 为列，<1280px 为抽屉；关闭后焦点回到触发处 |
| AC-STAGE-06 | 稿纸只渲染选中幕；幕末上一幕 / 下一幕可用；`?act=` 深链、加载更早的幕、超过 200 条的虚拟窗口照常工作 |
| AC-NOTICE-01 | 连接断开 1.5s 后出现「连接中断，正在重连…」，恢复后「已重新连接」显示 2s；全过程 `main` 的 `getBoundingClientRect().top` 不变 |
| AC-NOTICE-02 | 同一 key 原位替换；最多 3 条；悬停暂停计时；warning / danger 为 `role="alert"` |
| AC-NOTICE-03 | 浮层提示在桌面和手机都不与创作坞、悬浮球、幕栏按钮重叠 |
| AC-ROLE-01 | 角色视图没有整宽横幅；侧栏底部和手机顶栏显示视角标记；未锁定时能回到作者视图；切换时出现一次说明提示 |

已有验收（AC-FE-STUDY、05 §3 的稿纸分页、播报与配音规则）继续有效。

## 9. 测试与守护的变化

- `shared/modules.test.mjs`：「导航外壳从登记表取名」的文件清单把 `widgets/ChannelTopBar.tsx` 换成 `widgets/StorySidebar.tsx`；「剧本内的每个子页都在剧本顶栏里有位置」改称剧本侧栏，断言不变。
- 要改的 e2e：`navigation.spec.ts`（剧本导航从「剧本内导航」顶栏改到侧栏「剧本导航」）、`creative-flow.spec.ts`（写下一幕 / 开幕 / 推演 / 定稿走创作坞与本幕工具）、`access-scale.spec.ts`（出手托盘、角色视图横幅；已知不稳定用例的处理见该用例的历史说明，先与干净基线对比）、`library-stage.spec.ts`（幕目录与人物检查的新位置）、`publications.spec.ts`、`agent-orb.spec.ts`（剧本内不显示悬浮球）、`assistant-conversation.spec.ts`。
- 新增 e2e：`theme-transition.spec.ts`（AC-THEME-01/02/04/05）、`notices.spec.ts`（AC-NOTICE-01..03；用 `page.routeWebSocket(/\/api\/v1\/ws$/, …)` 断开与恢复）、`stage-layout.spec.ts`（AC-STAGE-01..06 与 AC-SHELL-01..04，用几何断言，不依赖截图比对）。
- `theme.test.mjs` 新增：`storyChromeSpec` 只替换颜色与背景；`surfaceThemeVariables` 只含字体 / 间距 / 圆角 / 密度键；三种背景都产出同一个 `--fs-background-image` 字符串；`THEME_TRANSITION_TOKENS` 与 `tokens.css` 里的 `@property` 一一对应；对比度检查仍覆盖背景起止色。
- 新界面文案（本幕工具、本幕操作、人物操作、幕目录、返回首页、已重新连接、刷新页面、关闭提示、上一幕 / 下一幕、写下一幕的方向…）先对照 [06-glossary](../00-foundation/06-glossary.md) §1–§7。改名或新增的说法按 11 §4 登记。

## 10. 不在本次范围

世界页主题；剧场（访客）外壳的侧栏改造；任何接口变化；故事主题编辑器改版；新建剧本向导里的主题预览；快捷键。
