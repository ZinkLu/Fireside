# 07 · 前端测试策略

与 `40-delivery/03-verification-matrix.md` 的四道门禁对齐；前端在每道门禁里跑什么、断言什么，都在这里定死。测试用例编号 `T-FE-<域>-nn`，每条标注它支撑的 `AC-FE-*` 或 `V-*`。

## 1. 分工总览

| 门禁 | 前端跑什么 | 工具 | 触发 |
|---|---|---|---|
| 1 架构与扫描 | `eslint-plugin-boundaries`（包间 + FSD 层间）、`no-forbidden-terms`、`no-forbidden-components`、`single-stamp-usage`、`tsc --noEmit`、令牌对比度计算 | ESLint、TypeScript、自写脚本 | 每个 PR |
| 2 单元 + 属性 + 组件 | `@fireside/domain` 纯函数、`@fireside/ui` 组件、`web` 的 entities / features 钩子 | Vitest、fast-check、Testing Library、msw | 每个 PR |
| 3 契约 | `gen:api` 漂移 diff、`ApiError` 文案覆盖、SSE 处理器夹具 | 脚本、Vitest | 每个 PR |
| 4 端到端 | Playwright 金路径子集（PR）/ 全量（主干）、axe、视觉回归、性能预算 | Playwright、axe-core、storybook test-runner、Lighthouse CI | PR 子集 / 主干全量 |

覆盖率门槛：`domain` 行覆盖 ≥ 90%；`ui` 组件每个导出至少一个渲染测试与一个交互测试；`web/features` 每个 feature 至少一个成功路径与一个错误路径测试。

## 2. 单元与属性（`@fireside/domain`）

| 编号 | 对象 | 断言 | 支撑 |
|---|---|---|---|
| T-FE-DOM-01 | `layoutTrackGraph(TimelineView)` | 性质（fast-check 随机幕树 ≥ 1000 例）：每个 committed 幕恰有一个节点；正传血统上的节点在第 0 列且边 kind=canon；非正传分支列号 ≥ 1 且同一分支单列；父子节点 y 严格递增；无分岔的连续过场幕（非命门、非分岔点、非 tip）被折叠成一个 `FoldedRange` 且折叠区不含命门 | AC-FE-LINES-01 |
| T-FE-DOM-02 | `layoutTrackGraph` 幂等与稳定 | 同输入同输出；追加一幕后已有节点坐标只允许 y 整体平移，不换列 | AC-FE-LINES-01 |
| T-FE-DOM-03 | `lineagePath(timeline, actId)` | 返回根到该幕的幕 id 序列，与后端 `lineage()` 定义一致（随机树对照参考实现） | AC-FE-STAGE-01 |
| T-FE-DOM-04 | `formatMoney(usdMicros, prefs)` | 整数微单位 → 显示货币；四舍五入到分；`0` 显示 "¥0"；汇率变更即变；从不出现浮点尾差 | AC-FE-SHELL-02、AC-FE-STAGE-03 |
| T-FE-DOM-05 | `canSee(viewMode, capability)` 表 | 作者视图全真；角色视图下 `direction` `summary` `candidates` `conflicts` `reminders` `annotations` `lines` `compare` `insights` `export` `settings` `cost` 全假，`stageCue` `screen` `humanTurn` 为真；表是穷举的（枚举每个 capability 都有行） | AC-FE-VIEW-02 |
| T-FE-DOM-06 | `terms`（术语键） | 每个键的 zh-CN 值不含禁用词；键集合覆盖 `06-glossary.md §1–§6` 用户可见列（脚本从术语表生成期望集） | AC-FE-SHELL-03 |
| T-FE-DOM-07 | `mergeAppendedEvent(screen, event)` | 按 `act_id` 定位幕、按 `seq` 插入、同 `id` 幂等；乱序到达最终顺序一致（性质：任意排列的事件序列合并结果相同） | AC-FE-STAGE-01 |
| T-FE-DOM-08 | `errorCopy(code)` | 对 `04-errors.md` 全部 code 返回非空文案，且文案不含禁用词 | §0.4 |

## 3. 组件测试（`@fireside/ui` 与 `web` widgets）

| 编号 | 对象 | 断言 | 支撑 |
|---|---|---|---|
| T-FE-UI-01 | `Button cost` 插槽 | 渲染 "继续推演 · 约 ¥0.11"；`loading` 时保留宽度；`disabledReason` 出现在 `aria-describedby` 指向的元素与 `title` | AC-FE-STAGE-03 |
| T-FE-UI-02 | `Toggle locked / later` | `locked` 不可切换且显示原因；`later` 显示"后续"徽记且 `aria-disabled` | AC-FE-SETTINGS-01 |
| T-FE-UI-03 | `Badge glyph` | 有 `glyph` 时 `aria-label` 为完整 `label` | AC-FE-WORLD-01 |
| T-FE-UI-04 | `Stamp` | `role="img"` + `aria-label="命门"`；`prefers-reduced-motion` 下无动画类 | AC-FE-LINES-01 |
| T-FE-UI-05 | `StageCue` | 文本原样渲染于 `〔〕` 内、居中、楷体角色令牌；不做任何拼接 | AC-FE-STAGE-05 |
| T-FE-UI-06 | `ScriptPaper` + `aria-live` | 追加子节点后播报区域文本更新且 2 秒内最多一次 | 可访问性 |
| T-FE-UI-07 | `ThemeRoot` | 切换 `theme` / `direction` 只改根属性，子树不重挂载（记录挂载计数） | AC-FE-SHELL-04 |
| T-FE-UI-08 | 令牌对比度 | 对 6 份语义映射文件计算 `ink/paper`、`ui 前景/desk`、`muted-fg/bg` 等对，正文 ≥ 4.5、静默 ≥ 3.0 | 可访问性 |
| T-FE-UI-09 | `print.css` | jsdom 下用 `matchMedia('print')` 模拟：`[data-plane="desk"]` 隐藏、`.fs-gm-notes` 有灰底 | AC-FE-EXPORT-03 |
| T-FE-WID-01 | `ScriptPaper` widget（含虚拟化） | 给定 3 幕共 300 条事件的 screen 数据：按 (幕位置, seq) 顺序渲染；SSE 追加事件插入正确位置；重复 `id` 不重复渲染；旧幕缺省折叠 | AC-FE-STAGE-01 |
| T-FE-WID-02 | `SummaryOverlay` | 三栏渲染；候选 `此/世/抵` 徽记随 `default_layer` / 冲突；点击"收进世界"调用 adopt(layer=world)；"只留这次"调用 adopt(layer=channel)；冲突选项调用 resolve；"留着，记成线头"调用 annotations；"这一幕定稿"在 `capabilities.can_commit=false` 时灰置并显示 blockers 文案 | AC-FE-STAGE-06 |
| T-FE-WID-03 | `SeatTray` + 弹层 | 三个动作各触发对应回调；`absent` 席位无"换成我来演" | AC-FE-STAGE-02 |
| T-FE-WID-04 | `DriverTray` | 粒度切换更新 `granularity`；输入 `「…」他说` 后 hint 出现且不阻止提交；报价刷新防抖（fake timers）| AC-FE-STAGE-03 |
| T-FE-WID-05 | `ReminderCard` | "知道了" → dismiss；"这幕用它" → use；`use` 响应后卡片消失、方向文本追加 | AC-FE-STAGE-04 |
| T-FE-WID-06 | `TopBar` | `usage.updated` 补丁后累计文本变化；角色视图下页签只剩"舞台" | AC-FE-SHELL-02、AC-FE-VIEW-02 |
| T-FE-WID-07 | `TrackGraph` | 三种 edge kind 映射到三种类名；命门节点含 `Stamp`；节点键盘可达并触发弹层 | AC-FE-LINES-01、02 |
| T-FE-WID-08 | 角色视图渲染 | 用角色视图夹具（服务端已过滤的 `ActDetail` / screen）渲染舞台：DOM 中不存在 `ReminderCard` / `PrivateInset` / `DirectorNote` / `AnnotationMark` / 驱动席托盘；存在 `HumanTurnTray` 与横幅 | AC-FE-VIEW-02 |
| T-FE-WID-09 | `ImportProgress` | 显示 "已读 n / total 段"，DOM 无 `role="progressbar"` 百分比 | AC-FE-IMPORT-02、INV-8 |

## 3a. features 钩子测试（`web/src/features/*`）

每个 feature 暴露一个 `useXxx()` 钩子（内部 `useMutation`），测试用 `renderHookWithProviders`（QueryClient + msw + ViewMode 假 store）驱动；**每个 feature 至少一条成功路径 + 一条错误路径**，错误路径断言 Toast 文案来自 `errorCopy(code)` 且查询缓存被回滚。

| 编号 | feature | 成功路径断言 | 错误路径（注入 code） |
|---|---|---|---|
| T-FE-FEAT-01 | `open-act` | 调 `POST /branches/{b}/acts`；`timeline` 失效；返回的 `reminders` 写入 `act` 缓存 | `E_DRAFT_EXISTS` |
| T-FE-FEAT-02 | `run-act` | `POST /acts/{id}/runs` 后 `act.runs` 出现 `queued`；不等待 SSE 即返回 | `E_RUN_ACTIVE`、`E_PROVIDER_UNAVAILABLE` |
| T-FE-FEAT-03 | `commit-act` | `POST /acts/{id}/commit`；`timeline` `channels` 失效；`act` 缓存 `status=committed` | `E_TIP_MOVED`、`E_SUMMARY_REQUIRED` |
| T-FE-FEAT-04 | `decide-candidate` | adopt 传 `layer`；乐观更新候选状态；失败回滚 | `E_CANDIDATE_DECIDED` |
| T-FE-FEAT-05 | `resolve-conflict` | 三种 `choice` 各发一次；`conflicts(open)` 失效 | `E_CONFLICT_RESOLVED` |
| T-FE-FEAT-06 | `take-seat` | `PATCH /seats/{id}` 后调用 `switchView(seat)`；`seats` 失效 | `E_NOT_FOUND` |
| T-FE-FEAT-07 | `create-branch` | 成功导航到新分支；`E_PARALLEL_LIMIT` 时**不**弹 Toast 而是返回 `needsForce=true` 供内联确认；带 `force` 重发 | `E_PARALLEL_LIMIT` |
| T-FE-FEAT-08 | `redraft` | 返回 `{branch, draft_act}`；导航参数正确 | `E_ACT_NOT_DRAFT`（对草稿幕调用时的服务端拒绝） |
| T-FE-FEAT-09 | `pick-fact` | `target_branch_id` = 正传；`facts` `compare` 失效；响应含整理草稿时 Toast 追加句 | `E_NOT_FOUND` |
| T-FE-FEAT-10 | `promote-fact` | `facts` `graph` 失效；Toast tone=moss | `E_FACT_NOT_CHANNEL_LAYER` |
| T-FE-FEAT-11 | `set-canon` | `PUT /channels/{id}/canon`；`timeline` 失效 | `E_NOT_FOUND` |
| T-FE-FEAT-12 | `open-private` / `close-private` | 开：POST sub-channels 后 POST run；关：POST close 后等待 `subchannel.closed` 才移除"进行中"标 | `E_PERMISSION_MATRIX` |
| T-FE-FEAT-13 | `human-turn` | 只在 `run.awaiting.seat_id === 当前席位` 时可用；提交后清空输入 | `E_RUN_NOT_AWAITING` |
| T-FE-FEAT-14 | `export-projection` | json 同步 `ready` 立即可下载；pdf 202 后等待 `export.ready` | `E_EXPORT_FAILED` |
| T-FE-FEAT-15 | `load-module` / `import-rulebook` / `accept-import` | 前者 201 后导航；后者 202 后订阅进度；accept 后 `facts` `entities` `worlds` 失效 | `E_IMPORT_INVALID`、`E_IMPORT_POLICY` |
| T-FE-FEAT-16 | `switch-view` | 进入角色视图：所有活动查询以新 `asSeat` 键重取，旧键**不复用**（D-032）；SSE 重连带 `as_seat`；退出恢复 | — |
| T-FE-FEAT-17 | `manage-keys` / `test-provider` | PUT 后 GET 只见掩码；实测结果行内显示 | `E_PROVIDER_REJECTED` |
| T-FE-FEAT-18 | `save-preferences` | 乐观改根属性；失败回滚根属性并 Toast | `E_VALIDATION` |
| T-FE-FEAT-19 | `edit-permissions` | 切 `trpg` 时客户端先按蕴含约束改写再 PUT；服务端拒绝时开关回滚 | `E_PERMISSION_MATRIX` |
| T-FE-FEAT-20 | `advance-branch` | 202 后逐幕 SSE 更新 `timeline`；预算耗尽的 `run.failed(E_BUDGET_EXCEEDED)` 显示专用文案 | `E_BUDGET_EXCEEDED` |

## 4. 架构与静态检查

| 编号 | 规则 | 实现 | 支撑 |
|---|---|---|---|
| T-FE-ARCH-01 | 包间依赖 | `eslint-plugin-boundaries` `elements` 声明 `config / api-client / domain / ui / web / e2e`，规则同 `00-monorepo.md §2` | 原则 A2 |
| T-FE-ARCH-02 | FSD 层间依赖 | `web/src/{app,pages,widgets,features,entities,shared}` 只允许向下 import；同层禁止互相 import | 原则 A2 |
| T-FE-ARCH-03 | `no-forbidden-terms` | 规则读取 `packages/config/forbidden-terms.json`（由 `06-glossary.md §7` 同步；CI 校验两者一致）；扫描 `shared/i18n/**/*.json` 的值与 JSX 字面量；命中即错；例外需同行注释 `// glossary-exception: <理由>`，CI 另出一份例外清单供评审（AC-FE-SHELL-03） | INV-8 / V-8a |
| T-FE-ARCH-04 | `no-forbidden-components` | 禁止定义或导入名匹配 `/^(Rating|Stars?|Score|Grade|ProgressPercent|Gauge|Meter|Thumbs)/` 的组件；`ui` 的 `index.ts` 导出快照测试 | INV-8 |
| T-FE-ARCH-05 | `single-stamp-usage` | `<Stamp` 在 `web` 中只允许出现在 `widgets/TrackGraph/**` 与 `pages/stage/**` | `04-ui-design-system.md §4.1` |
| T-FE-ARCH-06 | 角色视图查询键 | 自写规则：任何调用 `qk.screen` / `qk.act` / `qk.facts` 的地方必须传入 `asSeat` 参数（可为 `undefined`，但必须显式），防止遗漏视角 | D-032、AC-FE-VIEW-01 |
| T-FE-ARCH-07 | `mono` 字体 | 样式扫描：`--fs-s-font-mono` 只在 `data-debug` 作用域内被引用 | INV-8 |

## 5. 契约测试

| 编号 | 内容 | 支撑 |
|---|---|---|
| T-FE-CON-01 | `pnpm gen:api` 后 `git diff --exit-code packages/api-client/src/generated`；漂移即失败 | 原则 A8 |
| T-FE-CON-02 | 从生成的 `schema.d.ts` 抽取全部 `code` 枚举值，与 `shared/i18n/errors.zh-CN.json` 键集合比较：一一对应，无多无少 | §0.4、`04-errors.md` |
| T-FE-CON-03 | `ApiError` 构造：problem+json 各字段映射；缺 `code` 时落 `E_INTERNAL`；`errors[]` 字段级信息可取 | 05-cross-cutting §3 |
| T-FE-CON-04 | 生成类型中不存在字段名匹配 `/score|rating|grade|rank|quality/i`（与后端 AC-SRV-06 双向兜底） | INV-8 / V-8b |
| T-FE-CON-05 | SSE 事件名集合（`02-sse-events.md`）与 `api-client` 的 `subscribe` 处理器类型键一致（快照） | 02 契约 |

## 6. SSE 处理测试

夹具：手写事件流文本（`fixtures/sse/*.txt`），用 `ReadableStream` 喂给 `subscribe()`；不依赖真实网络。

| 编号 | 场景 | 断言 | 支撑 |
|---|---|---|---|
| T-FE-SSE-01 | 乱序：`seq 3, 1, 2` 的 `event.appended` | 缓存中的幕内顺序为 1,2,3 | AC-FE-STAGE-01 |
| T-FE-SSE-02 | 重复：同 `id` 两次 | 只一条 | AC-FE-STAGE-01 |
| T-FE-SSE-03 | 断线续传：流中断后以 `Last-Event-ID` 重连，补发 5 条 | 全部合并且幂等；期间 TopBar 显示"连接中断，正在重连…"，恢复后消失 | AC-SRV-03（前端侧） |
| T-FE-SSE-04 | `run.*` 单调性 | 收到 `run.succeeded` 后再收到迟到的 `run.progress` 被忽略 | 02 契约"顺序与幂等" |
| T-FE-SSE-05 | 失效映射 | 每种事件触发 `02-sse-events.md` 表中对应查询键的 `invalidate` 或 `setQueryData`（用 QueryClient spy 逐事件断言） | 02 契约 |
| T-FE-SSE-06 | `as_seat` 参数 | 角色视图下订阅 URL 含 `as_seat`；切换视图时旧连接关闭、新连接建立 | AC-FE-VIEW-01 |
| T-FE-SSE-07 | `run.awaiting_human` | 仅当 `payload.seat_id` 等于当前席位或作者视图时显示出手托盘 | AC-FE-STAGE-07 |

## 7. 端到端（Playwright）

**环境**：`fixtures/global-setup.ts` 启动后端 `FIRESIDE_MODEL=test FIRESIDE_HOME=$(mktemp -d) fireside serve --port 8765`，安装示例世界（`POST /samples/{name}/install`），前端 `vite preview` 指向该端口。每个 spec 独立数据目录，避免串扰。

**金路径**（与 `03-verification-matrix.md §5` 逐步对应，按里程碑追加）：

| 编号 | 步骤 | 断言 | 里程碑 |
|---|---|---|---|
| T-FE-E2E-01 | 打开 `/` | 书房显示示例世界卡与"开局" | M0 |
| T-FE-E2E-02 | 开局 → 舞台 | 首幕方向预填；席位 3 个 Agent；URL 含 channelId | M0 |
| T-FE-E2E-03 | 开跑 | 事件按 seq 出现（DOM 顺序断言）；`RunProgress` 变化；顶栏字符数变化 | M1 |
| T-FE-E2E-04 | 收笔看总结 → 采纳一条候选（世）→ 定稿 | 世界页出现该设定且徽记"世"；舞台切到"给下一幕一个方向" | M1 / M3 |
| T-FE-E2E-05 | 平行线：第 1 幕节点 → 分一条平行线 → 推一幕 → 对照 | 对照页出现逐幕差异行；网络层断言响应头 `X-LLM-Calls: 0` | M2 |
| T-FE-E2E-06 | 捡回正传 → 以某线为正传 | 行内"✓ 已捡回正传"；页头墨 / 靛互换 | M2 |
| T-FE-E2E-07 | 导出模组 JSON → 加载为新世界 → 开桌 | 新世界出现；新剧本稿纸为空 | M4 |
| T-FE-E2E-08 | 坐进席位（角色视图） | 横幅出现；`page.locator('text=<私聊事件原文>')` 计数为 0（**V-1d**）；方向 / 总结 / 平行线页签不存在；退出后恢复 | M5 |
| T-FE-E2E-09 | 私下：开一段私聊 → 关闭 | 稿纸出现 `〔…〕` 舞台提示；内嵌可展开（作者视图） | M5 |
| T-FE-E2E-10 | 失败回滚（test 模型以特定方向文本触发注入失败） | Toast 文案；方向保留；本 run 事件消失 | M1 |
| T-FE-E2E-11 | 设置：切跑团（策略开启的测试配置） | 幕前指令开关变锁定；保存成功 | M7 |
| T-FE-E2E-12 | 剧场：客人链接进入 → 我所知 → 出手 | 只见可见内容；出手后稿纸追加 | M8 |
| T-FE-E2E-13 | 主题与头像：切换 → 刷新 | 根属性恢复；头像恢复 | M4 |

**运行策略**：PR 跑 T-FE-E2E-01 ~ 04 + 08（若里程碑已到）；主干跑全量。失败自动附 trace 与截图。

## 8. 可访问性

- 每个页面级 spec 结束前运行 `@axe-core/playwright`，`serious` / `critical` 违规为 0（T-FE-A11Y-01）。
- 键盘穿越测试：舞台页从 TopBar `Tab` 到驱动席按钮的焦点顺序快照；轨道图 `Tab` / 方向键可达每个节点并打开弹层（T-FE-A11Y-02）。
- 对比度由 T-FE-UI-08 在门禁 1 计算，不依赖运行时。

## 9. 视觉回归

- `storybook test-runner` 对 `Patterns/*`、`Script/一整页稿纸`、`Track/*` 在 3 视觉方向 × 2 明暗 生成截图，与基线像素比对（阈值 0.1%）；基线更新需 PR 内显式提交（T-FE-VIS-01）。
- 舞台页 Playwright 截图（作者视图 / 角色视图 / 运行中）作为里程碑归档，不设门禁。

## 10. 性能预算

| 编号 | 指标 | 预算 | 方法 |
|---|---|---|---|
| T-FE-PERF-01 | 首屏（书房）LCP | ≤ 2.0s（本机 `vite preview`，节流 4× CPU） | Lighthouse CI |
| T-FE-PERF-02 | 舞台 5000 条事件 | 滚动帧时间 p95 ≤ 16ms；初次渲染 ≤ 1.5s | Playwright + `performance.measure`，虚拟化生效断言（DOM 节点数 < 300） |
| T-FE-PERF-03 | SSE 追加 | 每条事件合并耗时 ≤ 2ms（Vitest 基准） | `mergeAppendedEvent` 微基准 |
| T-FE-PERF-04 | 包体 | `web` 初始 JS ≤ 350KB gzip；关系图库按路由懒加载 | `vite build --report` 门槛脚本 |

## 11. 测试数据与替身

- **msw 处理器**：从 OpenAPI `examples` 自动生成缺省处理器（脚本 `gen:msw`），保证夹具与契约同源；专用场景（角色视图夹具、失败注入）在 `fixtures/handlers/*.ts` 手写覆盖。
- **角色视图夹具**：必须是"服务端已过滤"形态（不含隐藏字段），组件测试据此断言 DOM 不含隐藏项——不允许用作者视图数据 + 前端过滤来造夹具（D-015）。
- **SSE 夹具**：`fixtures/sse/*.txt`，行格式与 `02-sse-events.md` 一致；包含乱序 / 重复 / 断线段。
- **后端 test 模型**：E2E 唯一的"模型"，输出确定性占位文本；特定方向文本（如包含 `[[fail-at-turn-4]]`）触发注入失败，供 T-FE-E2E-10。
- **术语与禁用词同步**：`packages/config/forbidden-terms.json` 与 `design/00-foundation/06-glossary.md §7` 由脚本 `check:glossary` 比对，漂移即门禁 1 失败。

## 12. AC → 测试映射

| AC | 主要测试 |
|---|---|
| AC-FE-SHELL-01 | T-FE-E2E-02（URL）+ 路由单元测试 |
| AC-FE-SHELL-02 | T-FE-WID-06、T-FE-E2E-03 |
| AC-FE-SHELL-03 | T-FE-ARCH-03、T-FE-DOM-06 |
| AC-FE-SHELL-04 | T-FE-UI-07、T-FE-E2E-13 |
| AC-FE-STUDY-01 ~ 03 | T-FE-E2E-01、02 + 向导组件测试 |
| AC-FE-STAGE-01 | T-FE-DOM-07、T-FE-WID-01、T-FE-SSE-01/02、T-FE-E2E-03 |
| AC-FE-STAGE-02 | T-FE-WID-03 |
| AC-FE-STAGE-03 | T-FE-UI-01、T-FE-WID-04 |
| AC-FE-STAGE-04 | T-FE-WID-05 |
| AC-FE-STAGE-05 | T-FE-UI-05、T-FE-E2E-09 |
| AC-FE-STAGE-06 | T-FE-WID-02、T-FE-E2E-04 |
| AC-FE-STAGE-07 | T-FE-SSE-07、T-FE-E2E-12 |
| AC-FE-STAGE-08 | T-FE-E2E-10 |
| AC-FE-LINES-01 ~ 03 | T-FE-DOM-01/02、T-FE-WID-07、T-FE-E2E-05 |
| AC-FE-COMPARE-01 ~ 04 | T-FE-E2E-05/06 + 对照页组件测试 |
| AC-FE-WORLD-01 ~ 04 | T-FE-UI-03、T-FE-E2E-04 + 世界页组件测试 |
| AC-FE-INSIGHT-01 ~ 02 | 观测卡组件测试（无 `progressbar` / 星级元素）+ 定位导航测试 |
| AC-FE-EXPORT-01 ~ 03 | T-FE-UI-09、T-FE-E2E-07 |
| AC-FE-SETTINGS-01 ~ 04 | T-FE-UI-02、T-FE-E2E-11 + 设置页组件测试 |
| AC-FE-IMPORT-01 ~ 02 | T-FE-WID-09、T-FE-E2E-07 |
| AC-FE-VIEW-01 ~ 03 | T-FE-ARCH-06、T-FE-SSE-06、T-FE-WID-08、T-FE-E2E-08 |
| AC-FE-THEATRE-01 ~ 04 | T-FE-E2E-12 |

守护的不变式：INV-1（T-FE-E2E-08 即 V-1d；T-FE-WID-08）、INV-8（T-FE-ARCH-03/04/07、T-FE-CON-04）、INV-9（T-FE-WID-06、T-FE-UI-01）。

## 13. 维护规则

- **新增界面 / feature 必须同时新增**：至少一条 T-FE-FEAT、对应 widget 组件测试、并在 §12 的 AC 映射表补行；PR 模板有勾选项。
- **里程碑结束**：把 §7 金路径的新步骤合入 `e2e/golden-path.spec.ts`，并把本文 §7 表格的"里程碑"列改为"已合入"。
- **禁用词表变更**：先改 `06-glossary.md §7`，再跑 `check:glossary` 同步 `forbidden-terms.json`；顺序反了门禁 1 会失败。
- **基线截图更新**：只允许在专门的"视觉基线"PR 中提交，并附三视觉方向的对比图。
- **flaky 处理**：E2E 允许重试 1 次；连续两周出现重试的用例必须修复或降级为非门禁并登记原因。

## 素材相关补充用例（M4 / M9）

| 用例 | 类型 | 内容 | 对应 |
|---|---|---|---|
| T-FE-MEDIA-01 | 组件 | `MediaCard` 出处徽章三态；音频卡显示时长；生成中卡显示进度 | AC-FE-MEDIA-01 |
| T-FE-MEDIA-02 | 组件 | `generate-media` 对话框：`polish=false` 时按钮旁"不花钱"；报价按参数变化防抖重算；`cost_unknown` 显示"未知价格"；`E_MEDIA_POLICY` 时入口不渲染 | AC-FE-MEDIA-02 |
| T-FE-MEDIA-03 | 单元 | `useMediaUrl`：同 id 二次调用不重新 `blob()`；LRU 淘汰时 `revokeObjectURL` 被调用 | §2.5 |
| T-FE-MEDIA-04 | E2E | 上传 PNG → 挂到人物为画像 → 舞台席位卡出现缩略图；挂到当前幕为场景图 → `ScenePlate` 出现；坐进未在场席位 → `ScenePlate` 消失 | AC-FE-MEDIA-03/04 |
| T-FE-MEDIA-05 | S | 素材相关 i18n 资源不含 `prompt` / `模型`（生成对话框的模型选择器以 `glossary-exception` 登记）| AC-FE-SHELL-03 |
