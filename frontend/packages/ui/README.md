# @fireside/ui

Fireside 的展示组件库。**这个包是 PRD §17.1 硬约束的落实点**——审查界面文案与形态只看这里。

## 规则（加组件前先读）

1. **纯展示**：props 进、事件出。不 fetch、不 import `web` 的任何东西（包括 `src/domain`）。
   每个组件自己声明**最小 props 形状**，靠 TS 结构化类型让调用方直接传领域对象。
2. **术语包装（P6）**：文案里不出现 branch / commit / channel / fact / hydrate 等技术词，
   一律用 PRD §10.2 的包装表（平行线 / 这一幕定稿 / 设定 / 正传……）。
3. **不出现评分（P1）**：没有分数、星级、百分比式质量指标。诊断呈现为观测，不是判决。
4. **样式走 tokens**：颜色 / 字体只用 `styles/tokens.css` 里的变量，不写裸色值。
5. 组件清单跟着 PRD §17.2 的核心界面对象走，不为一次性需求加组件。
6. **不用浏览器原生控件形态**：
   - `<select>` 禁用 → 用本包的 `Select`（自绘下拉）
   - `window.prompt` / `window.confirm` / `window.alert` 禁用 → 用 `Dialog`，业务确认用 `web` 的 `useConfirmation`
   - 裸 `<input>` / `<textarea>` 只允许出现在本包内部，且必须走 `system.css` 的基础元素样式或 `fs-*` 封装类；
     `web` 里一律用 `TextInput` 等组件
   - `web` 中的按钮、折叠区、弹窗、音频播放器一律使用 `Button`、`Collapsible`、`Dialog` / `Drawer`、`AudioPlayer`
   - 选项用 `Select` / `Combobox`，复选与单选用 `Checkbox` / `MultiCheck` / `RadioGroup`，文件、颜色、范围分别用 `FilePicker`、`ColorInput`、`RangeInput`
   - 选项组（`MultiCheck`、`RadioGroup` 或含多个控件的组合选择器）放进 `Field` 时传 `group`：以 role=group 命名，避免外层 label 把标签文字的点击转给第一个选项
   - 底层 HTML 控件只在本包内部使用，统一绘制外观并保留键盘与辅助技术支持；页面的标题、段落、链接、表格等继续使用语义 HTML
   - ESLint 检查 `web` 的裸交互标签与浏览器确认框，避免新增页面绕过组件规范
