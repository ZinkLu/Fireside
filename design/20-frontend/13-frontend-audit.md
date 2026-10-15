# Fireside 前端设计与交互审计

审计日期：2026-10-15。状态：已实施（2026-10-15）；§3 保留为发现与验收依据，实施与出入见 §6。

当前前端已有清楚的产品身份：书册与设定文档区分内容类型，稿纸承担阅读，故事主题贯穿外壳，助手以正文和提案组织对话。下一轮应优先保护未保存的创作内容、修正平板宽度下的阅读空间，并补齐表单的可访问语义。现有灰绿配色、叙事字体和舞台结构值得保留。

## 1. 依据与覆盖范围

采用 Anthropic 官方 [frontend-design skill](https://github.com/anthropics/claude-plugins-official/blob/main/plugins/frontend-design/skills/frontend-design/SKILL.md) 的评审维度：设计是否来自产品用途，字体与布局是否有明确职责，装饰是否传递信息，动效是否服务操作，以及响应式、焦点、可读性和文案是否达到使用要求。将这些原则用于叙事工作台；具体产品约束以 [UI 设计系统](04-ui-design-system.md)、[信息架构](11-information-architecture.md) 和 [剧本外壳与舞台](12-story-shell-and-stage.md) 为准。

| 项目 | 本次范围 |
|---|---|
| 源码 | `b09588c64a675b792f2429b2c1aa006a671bb010` 加审查时工作区；前端已有 `openapi.json`、`generated.ts`、`types.ts`、`AgentEngineBadge.tsx` 的未提交改动，包含移除 Antigravity 引擎枚举与标记。因此提交号不能单独代表受测版本。 |
| 构建与数据 | 当前工作区的 Vite 生产构建；隔离数据库、灰港示例、离线 `test` 模型，补充长世界名与未保存编辑场景。助手格式及流式恢复测试部分使用可控的 HTTP / WebSocket 响应。 |
| 路由 | `route-audit.spec.ts` 的 20 个页面入口：首页、世界、助手、世界导出、8 个剧本页面、全局设置、导入、剧场、邀请、作品目录／详情／版本和 404。 |
| 视口 | 路由首屏及六种舞台／剧场状态在 1440×900、1100×800、390×844 截图并复核；助手、Wiki、长标题另检查 320、700、768、900px 等中间宽度。 |
| 主题 | 路由巡检使用默认浅色与示例故事主题；首页、助手、Wiki 和舞台草稿另检查深色。减少动态效果偏好下，这四类页面在采样时均无运行中的动画。 |
| 交互 | 助手历史、Markdown、流式回复、失败重试、刷新恢复、侧栏切换；Wiki 原位编辑与链接；舞台分页、焦点、触屏入口；设置深链；通知。另复现草稿丢失和表单语义缺失。 |

以下结论不覆盖完整后端正确性、所有权限组合、真实模型服务、真实读屏软件、Safari / Firefox 或手机软键盘。手机项目使用 Chromium 模拟设备。截图、日志和探针保留在系统临时目录，本文用稳定代码位置与复现步骤承载证据。

## 2. 应保留的设计与已解决的问题

| 维度 | 当前判断与证据 |
|---|---|
| 产品身份 | 首页用书脊、页缘与文档折角区分剧本和世界，形式对应内容类型。见 [library.css](../../frontend/packages/web/src/pages/library.css#L9)。应继续把视觉重点放在作品和稿纸上。 |
| 配色与字体 | 默认浅色以 `#f8f7f4`、`#fffefa`、`#f1f0e9` 承担背景层次，`#292d29` 为文字、`#536b54` 为强调色；深色有独立语义调色板。界面与叙事字体职责明确，Inter 已打包，中文叙事字体有回退栈。见 [theme/index.ts](../../frontend/packages/theme/src/index.ts#L60) 与 [system.css](../../frontend/packages/ui/src/styles/system.css#L1)。实际颜色还经过 renderer 的对比度校正。 |
| 阅读与操作层次 | 舞台已将导航移入侧栏，正文、幕栏和创作栏各司其职；所测定稿、草稿、运行、失败和真人状态均可访问。具体状态遵从 D-068，等待真人时没有强制主按钮是既定设计。见 [stage-acceptance.spec.ts](../../frontend/e2e/stage-acceptance.spec.ts#L16)。 |
| 助手排版 | 普通回复已采用开放正文，资料来源轻量折叠，提案保留独立容器；正文为 16px，手机发送按钮为 40×40px，空态使用世界名和创作任务。旧的多层套框、11px 操作字和 34px 发送按钮不再是当前问题。见 [authoring.css](../../frontend/packages/web/src/features/authoring/authoring.css#L100)。 |
| Wiki 手机布局 | 手机已用“当前档案／档案类型”选择器替代长索引；无关系时不再保留 215px 空侧栏。390px 样本中人物文章约从 y=299 开始，正文区约从 y=485 开始，首屏能读到人物设定。见 [entity-wiki.css](../../frontend/packages/web/src/widgets/wiki/entity-wiki.css#L131) 与 [EntityWiki.tsx](../../frontend/packages/web/src/widgets/wiki/EntityWiki.tsx#L97)。 |
| 基础交互 | 有键盘焦点样式、模态焦点管理、Tabs / Select 键盘操作及减少动态效果规则；助手失败恢复和通知布局已有浏览器回归。见 [ModalSurface.tsx](../../frontend/packages/ui/src/components/ModalSurface.tsx#L49)、[Tabs.tsx](../../frontend/packages/ui/src/components/Tabs.tsx#L20) 和 [system.css](../../frontend/packages/ui/src/styles/system.css#L158)。这些能力仍需与下述表单缺口分别判断。 |

## 3. 发现与优先级

这里的 P1 表示可能丢失用户输入、应优先修复；P2 表示影响常见使用场景；P3 表示可随相关界面改进处理。严重度是本次评审判断，不是自动化评分。

| 编号 | 优先级 | 发现 | 证据性质 |
|---|---|---|---|
| FE-A01 | P1 | 切换 Wiki 档案会静默丢弃未保存草稿 | 浏览器复现及代码确认 |
| FE-A02 | P2 | 768px 下全局侧栏与局部导航同时占位，阅读空间反而小于手机 | 截图、几何测量及 CSS 确认 |
| FE-A03 | P2 | Field 的提示和错误未关联到输入控件 | DOM 检查及代码确认 |
| FE-A04 | P3 | 手机长世界名依赖单行省略和悬停提示 | 截图及代码确认；设计改进 |
| FE-A05 | P3 | 常用入口的触控尺寸未统一 | DOM 测量及样式确认；设计改进 |

### FE-A01 切换档案会丢失正在编辑的内容

**复现与结果。** 打开灰港的“人物与事物”，编辑张三的简介，输入新内容但不保存；选择李四，再选回张三并进入编辑。简介恢复为原值。此次复现没有出现确认，也没有发送保存档案的 `PATCH` 请求；输入的内容无法从界面找回。

**原因。** 草稿只存在于 [useWikiEditor.ts:10](../../frontend/packages/web/src/widgets/wiki/useWikiEditor.ts#L10) 的组件状态中；[EntitiesPanel.tsx:95](../../frontend/packages/web/src/widgets/EntitiesPanel.tsx#L95) 用 `selected.id` 作为组件 key，切换选择会卸载旧编辑器。搜索／类型筛选也会改变 `selected`，而切换世界页签会卸载整个面板，均没有统一的草稿保护。

**建议。** 按 `worldId + entityId` 保留本标签页的未保存草稿，重新进入时恢复；对无法保留草稿的离开操作，提供“保存后离开／放弃修改／继续编辑”的明确选择。保留现有的外部更新冲突提示，不能在切换时自动把过期草稿覆盖到服务端。

**验收。** 补充浏览器回归，覆盖索引切换、手机选择器、搜索／类型筛选和页签切换。未保存内容应可恢复，或在用户明确放弃后才丢弃；保存失败留在编辑状态并保留输入。刷新恢复若纳入方案，应遵守现有身份隔离规则。

### FE-A02 中间宽度下的导航挤压正文

**复现与结果。** 在 768×844 打开世界的人物档案：全局侧栏占 200px，档案索引占 190px，文章外框仅约 306px；扣除边框与正文左右内边距后，文字宽度约 256px。相同内容在 390px 手机布局下有约 316px 的文字宽度。768px 样本中，世界页签和档案目录发生换行，正文区从 y≈587 才开始。

助手也存在同一断点问题：768px 时全局侧栏加会话栏占 392px，约为视口的 51%；对话区只剩 376px，尚未扣除正文内边距。页面没有整页横向溢出，但阅读宽度已经明显受损。

**原因。** [shell.css:74](../../frontend/packages/web/src/app/shell.css#L74) 在 760px 才收起全局导航；[entity-wiki.css:121](../../frontend/packages/web/src/widgets/wiki/entity-wiki.css#L121) 的局部索引直到 680px 才切为选择器；[authoring.css:63](../../frontend/packages/web/src/features/authoring/authoring.css#L63) 固定保留 192px 会话栏，也在 760px 才改布局。几个断点分别考虑视口，没有共同保证主内容的可用宽度。

**建议。** 以主内容宽度决定局部导航的折叠，优先复用现有选择器／抽屉。Wiki 正文和助手对话不足合适宽度时，先收起索引或会话列表。保留较宽桌面上的常驻导航便利。

**验收。** 在 760／768／820／900px 检查正文宽度、目录换行和编辑操作；768px 的 Wiki 文字区至少达到当前 390px 布局的约 316px。助手在窄平板下不应让两层常驻导航占据过半视口。把这些断点加入几何回归，而不只检查 `scrollWidth`。

### FE-A03 表单提示与错误缺少可访问关联

**复现与结果。** 在设置的模型服务中展开“服务地址与 API 密钥”，把服务地址填成 `invalid-address`。页面显示地址格式错误，但对应输入没有 `aria-invalid` 或 `aria-describedby`。API 密钥输入也没有关联“离开输入框即保存”的提示。

**原因。** [Field.tsx:15](../../frontend/packages/ui/src/components/Field.tsx#L15) 生成了标签 ID，但提示和错误只是独立兄弟节点，没有说明 ID 或连接控件的契约。错误虽然有 `role="alert"`，返回输入时仍不能通过控件语义定位错误。实际调用见 [GlobalServiceSettings.tsx:50](../../frontend/packages/web/src/pages/GlobalServiceSettings.tsx#L50)。

**建议。** 在 `@fireside/ui` 内统一 Field 与控件的关联：为 hint / error 提供稳定 ID，合并已有 `aria-describedby`，有字段错误时设置 `aria-invalid`。同时处理单控件和 `group`，避免每个业务页面各自补丁。

**验收。** TextInput、TextArea、Select、NumberInput 至少各有一个真实表单场景，验证可访问名称、描述和无效状态；错误消失后状态同步清除。以浏览器可访问描述断言覆盖，再补真实读屏软件复核。本次没有据此宣称整体 WCAG 合规或不合规。

### FE-A04 长世界名在手机上缺少直接展开方式

**复现与结果。** 世界名设为“北港群岛编年史：长夜未尽的航海者”。390px 下标题只分到约 185px，320px 下约 115px，名称被省略；“新建剧本”和菜单一直占据同一行。完整名称保留在 DOM 和 `title` 中，桌面悬停可查看，但手机没有明确的展开入口。

**依据。** [WorldPage.tsx:46](../../frontend/packages/web/src/pages/WorldPage.tsx#L46) 设置 `title`；[world-page.css:9](../../frontend/packages/web/src/pages/world-page.css#L9) 在手机继续使用单行省略与不换行的操作区。当前实现遵从紧凑抬头规则，此项是对长内容边界的补充建议。

**建议与验收。** 提供可触达的完整名称展示，或让长名称在窄屏占两行并调整操作布局。用两个相同前缀的长世界名验证用户可直接区分；保留正常短名称的紧凑抬头，无整页横向溢出。

### FE-A05 常用入口的触控尺寸仍有局部落差

**复现与结果。** 390px 下首页“继续创作”为约 74×34px，12px 字；打开导航按钮为 36×40px。它们小于项目提出的主要操作约 40×40px 目标。书册本身也可进入剧本，因此该项是操作舒适度问题，未构成入口不可达。

**依据。** [library.css:30](../../frontend/packages/web/src/pages/library.css#L30) 将继续创作入口设为 34px 高；[system.css:26](../../frontend/packages/ui/src/styles/system.css#L26) 将 `.icon-button` 设为 36px 宽。助手发送入口已单独修正为 40px，但这一尺寸尚未贯穿共享入口。

**建议与验收。** 把常用触屏操作的命中区收敛到共享尺寸，允许图标和视觉样式继续保持轻量。在 320／390px 下检查“继续创作”、导航、菜单和编辑入口的实际边界及互不覆盖。40px 是本项目的使用目标，不能直接作为 WCAG 判定阈值。

## 4. 验证结果与剩余覆盖

| 检查 | 本次结果 |
|---|---|
| `pnpm typecheck` | 通过，覆盖五个工作区包 |
| `pnpm lint` | 通过 |
| `pnpm test` | 165 通过，0 失败 |
| `pnpm check:api` | 通过，当前工作区契约与生成文件一致 |
| Vite 生产构建 | 通过，由 Playwright 隔离服务启动脚本构建并提供静态资源 |
| 选定 Playwright 回归 | 35 通过、3 跳过、0 失败；跳过的是移动项目中的桌面悬停场景，以及已经自行遍历三种宽度的两个路由审计用例 |
| 补充浏览器检查 | 发现 FE-A01～FE-A05；助手／Wiki／长名称的受测宽度没有整页水平溢出；这些补充探针不计入上面的 35 个回归用例 |

执行的浏览器回归入口：

```sh
pnpm exec playwright test \
  e2e/route-audit.spec.ts \
  e2e/stage-acceptance.spec.ts \
  e2e/wiki-assistant.spec.ts \
  e2e/assistant-conversation.spec.ts \
  e2e/settings-navigation.spec.ts \
  e2e/notices.spec.ts
```

[route-audit.spec.ts](../../frontend/e2e/route-audit.spec.ts#L6) 保存截图并检查溢出、内容位置等几何条件，没有像素比较基线，也没有覆盖 768px 这种临界宽度。`wiki-assistant.spec.ts` 验证保存和主动取消编辑，尚未防住未保存时切换档案。现有按钮禁用原因的可访问描述检查也不能替代 Field 的提示与错误检查。自动化通过与上述发现并不矛盾。

后续应把 FE-A01 的草稿保护、FE-A02 的中间断点、FE-A03 的表单语义做成针对性回归。完整浏览器套件、5000 条事件性能、全部主题组合、软键盘及真实辅助技术不在此次结果内；修复涉及相应能力时再执行对应验收。

## 5. 建议实施顺序

1. **先保护输入。** 修复 FE-A01，明确草稿生命周期，并验证保存失败与外部更新冲突。
2. **再处理共用基础。** 修复 FE-A03 的 Field 契约，以及 FE-A02 的导航断点协调。分别在组件层和布局层解决，减少页面特例。
3. **最后完善长内容和触屏。** 处理 FE-A04、FE-A05，检查标题、操作区和焦点样式在浅深色下的表现。

后续设计继续围绕作品、人物档案与稿纸展开。新增强调色、卡片或动画前，先确认它是否帮助用户辨认内容、理解状态或完成操作。

## 6. 实施记录

2026-10-15 按 §5 的顺序实施。五项都有浏览器回归，入口为 [frontend-audit.spec.ts](../../frontend/e2e/frontend-audit.spec.ts)（桌面与手机两个项目）。

| 编号 | 实施 | 回归 |
|---|---|---|
| FE-A01 | 草稿移进按标签页保存的草稿存储（[wikiDrafts.ts](../../frontend/packages/web/src/widgets/wiki/wikiDrafts.ts)）：键为「本标签页身份 · 世界 · 档案」，写在 sessionStorage。切换档案、手机选择器、搜索／类型筛选、换页签、离开页面和刷新都保留草稿；回到有草稿的档案时直接进入编辑，并提示「已恢复上次未保存的修改」；索引与手机选择器标出「未保存」。只有「取消编辑」会丢弃草稿，关闭标签页前由浏览器确认。保存前先取最新档案与草稿起点比对：档案已在别处更新时不写入（`C_DRAFT_OUTDATED`），随后显示原有的更新提示。保存失败留在编辑状态 | 两个 FE-A01 用例：切换、筛选、换页签与刷新后都能恢复，全程不发保存请求；保存失败保留输入；外部更新后不写入 |
| FE-A02 | 局部导航按自身容器宽度折叠（CSS 容器查询），不再按视口：Wiki 面板宽度 ≤639px 时换成「当前档案／档案类型」选择器（768px 视口约 512px）；世界页 ≤720px 时页签横向滚动；创作助手页 ≤760px 时会话栏收进顶栏。较宽的桌面仍保留常驻索引与会话栏 | 760／768／820／900px：Wiki 文字区 ≥316px、页签与档案目录各一行、索引与选择器只出现一种、编辑入口在视口内；助手对话区不小于半屏；1280px 保留会话栏 |
| FE-A03 | [Field](../../frontend/packages/ui/src/components/Field.tsx) 为提示与错误生成稳定 ID，经上下文交给内部控件。TextInput、TextArea、NumberInput、Select、Combobox、ColorInput、RangeInput、Toggle、Checkbox、RadioGroup 合并已有的 `aria-describedby`，字段有错误时设 `aria-invalid`，错误消失即清除；`group` 时说明挂在 role=group 上。NumberInput 的增减按钮与 Combobox 的展开按钮只供指针使用，对辅助技术隐藏，不再混进字段的可访问名称 | 服务地址（TextInput，提示与错误）、美元换算汇率（NumberInput）、收录到（Select）、默认工具（group）、初始认知（TextArea）的名称、描述与无效状态 |
| FE-A04 | 世界页抬头在页面宽度 ≤720px 时允许换行：短名称与操作仍在一行；放不下时名称独占一行（至多三行），「新建剧本」与世界操作移到下一行右侧 | 390／320px 下两个同前缀的长名称完整可见、短名称保持一行、无整页横向溢出 |
| FE-A05 | 共享命中尺寸 `--fs-touch-target: 40px`（`ui/src/styles/system.css`），用于图标按钮（打开导航）与 `Menu` 触发按钮；首页「继续创作」在触屏与窄屏用同一尺寸，桌面外观不变 | 320／390px 下打开导航、继续创作、世界操作、新建剧本、编辑档案都 ≥40×40 且互不覆盖 |

与建议的出入：

- FE-A01 没有做「保存后离开／放弃修改／继续编辑」对话框。应用内的离开操作都能保留草稿，没有必须当场选择的情形；唯一会丢草稿的是关闭标签页，只能用浏览器自带的离开确认。
- FE-A02 的折叠点按容器宽度取值：Wiki 面板 940／650／639／360px（沿用原有各级布局），世界页 720px，创作助手 760px。手机上这些容器与视口同宽，手机布局与原来一致。

实施后的检查（2026-10-15）：`pnpm typecheck`、`pnpm lint`、`pnpm test`（165 项）、`pnpm check:api` 通过；完整 Playwright 98 项通过、6 项跳过（只在另一个项目运行的用例），0 失败；后端 `pytest` 1245 项通过。真实读屏软件、Safari／Firefox 与手机软键盘仍不在覆盖范围内。
