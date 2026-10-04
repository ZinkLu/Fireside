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

个人浅色/深色/跟随系统通过 preferences 保存；故事有独立主题快照、预览与 revision 冲突处理。组件不能执行主题内 CSS/HTML/URL；预览作用域与页面主题隔离。页面几何尺寸、响应断点不属于 ThemeSpec。稿纸与操作区仍应有清晰阅读层次，不靠附加宣传文案制造区别。

## 2. 当前组件出口

`packages/ui/src/index.ts` 是出口；实现位于 components，公共样式位于 styles。当前组件包括：

- Button、Dialog、Drawer、Collapsible、Tabs、Toggle、Field、Banner、Badge、Table/List。
- TextInput、TextArea、NumberInput（经输入封装使用）、Select、Combobox、MultiCheck、Checkbox、RadioGroup、FilePicker、ColorInput、RangeInput、AudioPlayer。
- Narration、Speech、Action、InnerThought、StageCue、PrivateInset。

没有已导出的 TwoPlaneLayout、Tray、Rail、Page、Stack/Inline、TrackCanvas、FoldedRange、Stamp、Toast、Skeleton 或独立 Popover 公共 API。通知和确认在 Web 的 NoticeProvider/ConfirmationProvider，骨架在 QueryState，轨道图在 LinesPage。不要按早期 props 草图调用不存在的组件。

当前 Button 使用 HTML 按钮 props，附加 `cost?: string`、`loading?`、`disabledReason?`；主题类名由调用方传入。Dialog/Drawer 使用统一 ModalSurface。Tabs 使用 key/value/onChange，方向键、Home/End 切换。具体签名以组件导出类型为准，设计不再重复过时签名。

## 3. 控件与文案规则

- Web 的交互控件使用 ui 封装；底层 button/input/select/textarea/dialog/audio 等标签只在组件库实现。ESLint 已约束主要裸交互标签和 window alert/confirm/prompt。
- 提供键盘可达、明确标签、焦点样式、pending 与禁用状态。不要用装饰文字替代输入要求、费用或错误说明。
- 不新增作品评分、星级或质量百分比。运行进度用轮次/席位，导入用完成段数；事实差异的数量图不是质量分数。
- 文案通常由业务调用方传入；当前 ui 仍有少量缺省中文，尚无 no-literal-copy/禁用词扫描，不能宣称零字面量。
- 页面仍使用 className、内联 style 与布局 CSS，未实施“所有布局必须 Stack/Inline、组件禁 style”规则。主题颜色、字体等仍优先使用语义变量。
- 等宽字体当前用于模型/颜色等技术输入，不应让故事正文变成调试界面；旧“任何用户面都禁等宽”的规则不再描述当前做法。

## 4. 稿纸与场景

当前稿纸 widget 在 `web/src/widgets/stage/ScriptPaper.tsx`，由 ui 的 Narration/Speech/Action/InnerThought/StageCue/PrivateInset 排版。以幕分块，当前或指定幕展开，其他幕可折叠；每条事件提供事件详情深链，携带 branch/act/event。

ScenePlate 通过 slots 查询显示场景图、封面、配乐和环境音；无挂载不占位，声音由用户播放。角色媒体沿用带身份/视角的请求。人物画像主要显示在 Wiki，舞台席位当前是文字牌，原席位画像/档案弹层入口仍未完整实现。

当前稿纸全量渲染，不等于已有虚拟化；最新幕整个内容区有 aria-live，但没有节流播报。长列表、自动跟随及播报目标见 01/07。

## 5. 图谱与轨道

平行线使用 domain 的确定性布局，墨/靛/虚线表示正传、活动平行线、番外，文字标记命门；没有独立 Stamp 组件。保持命门语义只用于相应幕，不应把印章扩成通用装饰；原 single-stamp-usage lint 尚未建设。

轨道当前每幕一个节点，链接和按钮可 Tab 访问；折叠过场、pinned/expanded 节点以及同深度左右键导航仍待实现。事件图是另一组件，已实现有界节点、缩放/拖动/键盘选择与主题色，详见 [10-event-graph.md](10-event-graph.md)。世界关系图与事件图不得混淆。

## 6. 可访问性现状与剩余目标

| 项 | 当前实现 | 保留的验收/差距 |
|---|---|---|
| 主题对比度 | renderer 校正文字与按钮等语义对；theme 测试覆盖 | 不能替代真实页面、图谱、禁用和悬浮状态检查 |
| 焦点/浮层 | ModalSurface 管理焦点、Esc、返回触发器；Tabs/Select 有键盘操作 | 必须覆盖嵌套弹层、StrictMode、移动端及错误态 |
| 禁用原因 | Button title 显示 disabledReason | 待用 aria-describedby 等方式让辅助技术可靠读取 |
| 稿纸播报 | 最新幕整段 aria-live=polite | 待节流为≤1次/2秒的简短状态；人类回合待 assertive 提醒 |
| 角色标识 | 顶栏和普通 Banner 提示视角 | 角色横幅尚未固定在视口，长文/弹层下常驻目标未完成 |
| 动效 | 语义时长、reduced-motion 规则 | 避免正文逐字与图谱持续运动；逐页检查缩减动效 |
| 触控 | 自绘控件与响应布局 | 保留主要操作约40×40命中区目标，未做全站自动门禁 |

## 7. 打印

当前打印规则位于 `ui/src/styles/system.css`，隐藏应用导航/通知/按钮并转成纸面颜色；导出 HTML/PDF 的内容由服务端 renderer 生成并由 iframe 预览。没有独立导出的 ui/print.css，也没有已实施的“所有幕自动换页、六方向打印退化”组件契约。保留打印不得包含操作区、稿纸可读、主持人说明与普通正文区分的验收目标（AC-FE-EXPORT-03）。

## 8. 验证与维护

当前只有选项导航纯函数测试直接位于 ui，主题测试位于 theme；没有“每个组件一个渲染和交互测试”的完整套件，也没有 Storybook 或像素回归基线。已有的焦点/控件实现应通过 09 的浏览器步骤检查；后续组件、axe 和视觉门禁见 [07-testing.md](07-testing.md)。

旧三方向截图目录、每组件固定目录结构和静态六主题对比测试不再作为当前工具清单。需要新增验证时优先覆盖真实用户操作、权限边界、错误与大数据，不以已有截图数量代替覆盖证明。
