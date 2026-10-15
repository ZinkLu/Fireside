# 04 · UI 组件与主题约束

`@fireside/ui` 提供展示控件和稿纸排版。业务查询、权限与世界内容留在 Web；主题规格与令牌生成由 `@fireside/theme` 负责。当前主题系统以 [08-story-themes.md](08-story-themes.md) 为准。

## 1. 当前主题层次

| 层 | 当前职责 |
|---|---|
| theme renderer | 字号、间距、字体栈、阴影、动画时长等基础值 |
| ThemeSpec | 浅深色语义色、背景、字体、密度、圆角的受限 JSON |
| CSS 语义变量 | `--fs-color-*`、`--fs-background-*`、`--fs-font-*`、`--fs-space-*` 等 |
| ui/web 样式 | 读取语义变量，负责控件和布局 |

`--ty-*`、`--accent` 等历史名由 renderer 作为兼容别名生成。旧 `--fs-p-* / --fs-s-* / --fs-c-*` 草图、六份 study/atlas/theatre 映射和 ui.ThemeRoot 已不作为现行实现要求。故事主题不会改变信息架构或角色权限；剧场没有独立强制 data-direction 模式。

故事内颜色和背景由根元素统一渐变约 700ms，字体、间距和圆角仅作用于阅读面；减少动态效果时立即切换。个人浅色/深色/跟随系统通过 preferences 保存；故事有独立主题快照、预览与 revision 冲突处理。组件不能执行主题内 CSS/HTML/URL；预览作用域与页面主题隔离。页面几何尺寸、响应断点不属于 ThemeSpec。稿纸与操作区仍应有清晰阅读层次，不靠附加宣传文案制造区别。

## 2. 当前组件出口

`packages/ui/src/index.ts` 是出口；实现位于 components，公共样式位于 styles。当前组件包括：

- Button、Dialog、Drawer、Menu、Collapsible、Tabs、Toggle、Field、Banner、Badge、Table/List。
- TextInput、TextArea、NumberInput（经输入封装使用）、Select、Combobox、MultiCheck、Checkbox、RadioGroup、FilePicker、ColorInput、RangeInput、AudioPlayer。
- Narration、Speech、Action、InnerThought、StageCue、PrivateInset；StreamingText（模型边写边显示的文字：逐字铺开、新字模糊带光晕淡入、渐变光标；节奏是纯函数 `advanceReveal`，钩子 `useStreamingReveal` 供不能拆字的 Markdown 用，D-070）。

没有已导出的 TwoPlaneLayout、Tray、Rail、Page、Stack/Inline、TrackCanvas、FoldedRange、Stamp、Toast、Skeleton 或独立 Popover 公共 API。通知和确认在 Web 的 NoticeProvider/ConfirmationProvider，骨架在 QueryState，轨道图在 LinesPage。不要按早期 props 草图调用不存在的组件。

通知由 NoticeProvider 在顶部居中显示，支持 key 原位替换、语气、操作、最多三条及悬停/聚焦暂停。连接状态与视角说明使用浮层提示，持久角色身份用紧凑标记。`Menu` 复用选择器的 top-layer 定位，提供方向键、Home/End、Esc、文字跳转和焦点归还。规则见 [12](12-story-shell-and-stage.md) §4–§5（D-068）。

Web 的 `shared/ui` 收纳跨页面复用的组合：页面级搜索用 SearchField，设置类分类导航用 SectionNav，离开应用的链接用 ExternalLink，删除/撤回类确认用 ConfirmButton 的 `danger`。新页面优先复用这些组合，不再手写相同结构。

当前 Button 使用 HTML 按钮 props，附加 `cost?: string`、`loading?`、`disabledReason?`；主题类名由调用方传入。Field 默认以 label 包裹单个控件；选项组（MultiCheck、RadioGroup、组合选择器）传 `group`，改用 role=group 命名，避免点击标签文字时切换第一个选项。Field 为提示与错误生成稳定 ID，经上下文交给内部控件：控件合并已有的 `aria-describedby`，字段有错误时设 `aria-invalid`，错误消失即清除；`group` 时说明挂在 role=group 上（[13](13-frontend-audit.md) FE-A03）。NumberInput 的增减按钮与 Combobox 的展开按钮只供指针使用，对辅助技术隐藏，不混进字段名称。列表里每行各有操作时，加载状态按该行的请求参数判断，不让一次请求转动所有行的按钮。Dialog/Drawer 使用统一 ModalSurface。Tabs 使用 key/value/onChange，方向键、Home/End 切换。具体签名以组件导出类型为准，设计不再重复过时签名。

## 3. 控件与文案规则

- Web 的交互控件使用 ui 封装；底层 button/input/select/textarea/dialog/audio 等标签只在组件库实现。ESLint 已约束主要裸交互标签和 window alert/confirm/prompt。
- 提供键盘可达、明确标签、焦点样式、pending 与禁用状态。不要用装饰文字替代输入要求、费用或错误说明。
- 不新增作品评分、星级或质量百分比。运行进度用轮次/席位，导入用完成段数；事实差异的数量图不是质量分数。
- 文案通常由业务调用方传入；当前 ui 仍有少量缺省中文，尚无 no-literal-copy/禁用词扫描，不能宣称零字面量。
- 页面仍使用 className、内联 style 与布局 CSS，未实施“所有布局必须 Stack/Inline、组件禁 style”规则。主题颜色、字体等仍优先使用语义变量。
- 等宽字体当前用于模型/颜色等技术输入，不应让故事正文变成调试界面；旧“任何用户面都禁等宽”的规则不再描述当前做法。

## 4. 首页、稿纸与场景

`StudyPage` 用不同的内容形状区分入口：剧本为带书脊、页缘与进度的书册，世界为带折角、简介与统计的设定文档。`LibraryCover` 复用现有封面绑定和身份媒体请求，接近视口后才加载；缺图或加载失败保留书册/文档标记。标题使用叙事字体，操作与摘要使用界面字体，颜色仍取语义变量。手机书册为两列，文档为单列。

舞台由剧本侧栏、48px 吸附幕栏、单幕稿纸和底部创作栏组成。幕目录经 portal 放进应用侧栏，StagePage 只持有一份分页模型。人物面板默认收起，开合按标签页记忆；≥1280px 时是右侧 320px 列，更窄时用 Drawer。人物与伏笔分为两个页签；从人物名打开时选中对应席位，关闭后归还焦点。

稿纸 widget 位于 `web/src/widgets/stage/ScriptPaper.tsx`，由 ui 的 Narration/Speech/Action/InnerThought/StageCue/PrivateInset 排版；一行的排版在 `ScriptLines.tsx`，落库的事件与正在写的块共用，后者的文字由 StreamingText 铺开（[12](12-story-shell-and-stage.md) §4.3）。舞台用 `single-act`，只渲染所选幕；剧场保留 `all-acts` 的折叠行为。幕末提供相邻幕翻页，上一幕未加载时先取旧页。事件详情由「本幕操作」开启，携带 branch/act/event 深链。

ScenePlate 在舞台把场景图放在幕首上方，配乐和环境音放在场景行下，封面只用于书册；剧场保留原场景/封面的折叠展示。无挂载不占位，声音仍由用户播放。逐句配音控件绝对定位，桌面随悬停或聚焦显示，触屏轻点正文显示；播放中、生成中及失败常显，文字不重排。

CharacterInspector 的独白仅从当前视角已经取得的本幕事件筛选。「人物操作」提供调用记录、换人演绎及管理入口，作者调用记录仍按 act_id 与 seat_id 过滤、打开后才查询；角色视角只提供允许的操作，档案链接从出手托盘移至人物卡。

底部创作栏根据状态只突出一个主操作：开幕、继续推演、定稿、停止或出手。「本幕工具」抽屉平铺方向、提醒、旁白、私下对话与重推/弃掉五节，手机另有本幕进度。危险操作须确认。手机用 ResizeObserver 测得创作栏高度，为稿纸留出底部空间。

每页仍读取 6 幕，超过 200 条的事件由 VirtualEvents 按测量高度窗口渲染。页面与窗口支持跟随最新、手动上滚暂停和返回最新；指定幕深链保留定位。独立 polite 计数区每 2 秒最多播报一次，正文不设置整段 aria-live。回归见 `stage-acceptance.spec.ts`、`access-scale.spec.ts` 和 [12](12-story-shell-and-stage.md) §8。

## 5. 图谱与轨道

平行线使用 domain 的确定性布局，墨/靛/虚线表示正传、活动平行线、番外，文字标记命门；没有独立 Stamp 组件。保持命门语义只用于相应幕，不应把印章扩成通用装饰；原 single-stamp-usage lint 尚未建设。

轨道通过 foldTrackNodes 合并至少 3 幕连续非关键过场，保留分岔、命门、tip 与 draft；支持展开、`?focus=` 定位和方向键空间导航。当前使用展开 ID 集与单一 focus，旧多 pinned 节点参数不作为现行接口要求。固定 200 幕样本已有回归，随机树/异常血统覆盖仍可扩展。事件图是另一组件，已实现有界节点、缩放/拖动/键盘选择与主题色，详见 [10-event-graph.md](10-event-graph.md)。

## 6. 可访问性现状与剩余目标

| 项 | 当前实现 | 保留的验收/差距 |
|---|---|---|
| 主题对比度 | renderer 校正文字与按钮等语义对；theme 测试覆盖 | 不能替代真实页面、图谱、禁用和悬浮状态检查 |
| 焦点/浮层 | ModalSurface 管理焦点、Esc、返回触发器；Tabs/Select 有键盘操作 | 必须覆盖嵌套弹层、StrictMode、移动端及错误态 |
| 禁用原因 | Button 用稳定说明节点与 aria-describedby 关联 disabledReason，并保留 title | 已有浏览器可访问描述回归；全部费用/禁用组合仍未穷举 |
| 稿纸播报 | 独立 polite 状态区≤1次/2秒；本人回合使用 assertive/atomic | 时钟与浏览器回归已补；真实读屏软件组合仍需验证 |
| 角色标识 | 剧本侧栏与手机顶栏的 ViewIndicator 提示视角 | 长文保留身份；全部模态叠层与窄屏视觉组合仍需验证 |
| 动效 | 语义时长、reduced-motion 规则 | 避免正文逐字与图谱持续运动；逐页检查缩减动效 |
| 表单语义 | Field 的提示与错误经 `aria-describedby` 关联，有错误时 `aria-invalid`；浏览器回归覆盖 TextInput、NumberInput、Select、TextArea 与 group | 真实读屏软件仍需复核 |
| 触控 | 共享命中尺寸 `--fs-touch-target`（40px）：图标按钮、`Menu` 触发按钮，首页「继续创作」在触屏与窄屏；320／390px 浏览器回归覆盖导航、继续创作、世界操作、新建剧本、编辑档案 | 其余控件以 `--fs-control-height`（默认 40px）为准，未做全站自动门禁 |

## 7. 打印

当前打印规则位于 `ui/src/styles/system.css`，隐藏应用导航/通知/按钮并转成纸面颜色；导出 HTML/PDF 的内容由服务端 renderer 生成并由 iframe 预览。没有独立导出的 ui/print.css，也没有已实施的“所有幕自动换页、六方向打印退化”组件契约。保留打印不得包含操作区、稿纸可读、主持人说明与普通正文区分的验收目标（AC-FE-EXPORT-03）。

## 8. 验证与维护

当前只有选项导航纯函数测试直接位于 ui，主题测试位于 theme；没有“每个组件一个渲染和交互测试”的完整套件，也没有 Storybook 或像素回归基线。已有的焦点/控件实现应通过 09 的浏览器步骤检查；后续组件、axe 和视觉门禁见 [07-testing.md](07-testing.md)。

旧三方向截图目录、每组件固定目录结构和静态六主题对比测试不再作为当前工具清单。需要新增验证时优先覆盖真实用户操作、权限边界、错误与大数据，不以已有截图数量代替覆盖证明。
