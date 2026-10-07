# 07 · 前端测试策略

本页记录可运行检查与尚未建立的验收门禁。测试目标继续对应 `AC-FE-*` 和 [交付验证矩阵](../40-delivery/03-verification-matrix.md)；列为目标不代表已有测试或已经通过。

## 1. 当前可运行检查

在 `frontend/` 执行：

```sh
pnpm typecheck
pnpm lint
pnpm test
pnpm check:api
pnpm build
```

在仓库根目录执行现有 Node 内置测试；需要支持这些测试所用 TypeScript 加载方式的 Node 环境：

```sh
node --test $(rg --files frontend/packages -g '*.test.mjs')
```

本次修订时（2026-10-06）有 21 个 `node:test` 文件、88 个测试用例，最终本机全套通过，其中 streamCache 有14个用例，覆盖缺幕缓存与旧HTTP快照下的跨run乱序；数字是执行记录，不是未来构建的自动保证。Node 24 支持测试中的 TypeScript 加载与 registerHooks。

| 测试文件（`frontend/packages/` 下） | 当前范围 |
| --- | --- |
| `domain/src/money.test.mjs` | 金额格式化与未知价格 |
| `domain/src/trackFold.test.mjs` | 折叠/focus/方向键；200 幕/5 分支归属、连通、重要节点与布局预算 |
| `api-client/src/typedClient.test.mjs` | 生成路径、身份/编码、结构化错误、取消与网络失败 |
| `theme/src/theme.test.mjs` | 主题规格、安全回退、变量、对比度与作用域 |
| `ui/src/components/choiceNavigation.test.mjs` | 选项键盘导航的纯逻辑 |
| `web/src/features/themes/themeState.test.mjs` | 主题版本与响应顺序 |
| `web/src/features/authoring/model.test.mjs` | 创作提案相关纯逻辑 |
| `web/src/features/authoring/conversationState.test.mjs` | 会话状态与上下文 |
| `web/src/widgets/events/eventChronicleModel.test.mjs` | 事件记录派生、筛选与定位 |
| `web/src/widgets/events/eventGraphModel.test.mjs` | 图谱邻域边界和稳定布局 |
| `web/src/widgets/stage/stageSelection.test.mjs` | 场次选择与路由状态 |
| `web/src/widgets/stage/virtualWindow.test.mjs` | 5000 行窗口与长段落测量高度 |
| `web/src/widgets/stage/announcementThrottle.test.mjs` | 2 秒限频、持续流不饿死、空闲与卸载取消 |
| `web/src/entities/timelineRefresh.test.mjs` | 创建分支后等待新时间线再导航，旧在飞读取不得覆盖确认 |
| `web/src/shared/api/streamCache.test.mjs` | 真实 QueryClient 的回滚/回放/终态/跨 run 与视角；无幕缓存、旧 HTTP 快照与迟到 started 的运行身份；5000 信封批次一次写入 |
| `web/src/shared/api/mediaCache.test.mjs` | 共享 blob 引用、LRU/字节淘汰、取消与清库 |
| `web/src/shared/api/upload.test.mjs` | XHR 进度、身份、取消与错误 |
| `web/src/shared/view/seatAccess.test.mjs` | 恢复席位必须为本人 human 占据 |
| `web/src/shared/view/lastRoute.test.mjs` | 按剧本/视角恢复且拒绝受限或外部路径 |
| `web/src/shared/ui/readingMarkdown.test.mjs` | 阅读 Markdown 子集及 HTML 安全边界 |
| `web/src/features/publicationSource.test.mjs` | 作品快照来源、正传血统与已定稿终点 |

这些测试不覆盖全部 React 交互或网络生命周期。已有 Playwright 桌面/移动 Chromium 套件与 `frontend/package.json` 的 `test:e2e`、`gen:api`、`check:api` 命令；`contract.typecheck.ts` 的负类型断言随 api-client typecheck 运行。尚无 Vitest、fast-check、Testing Library、msw、Storybook 或全站 axe/Lighthouse 管线。

在 `frontend/` 执行 `FIRESIDE_TEST_ROOT=/private/tmp/fireside-e2e-run pnpm test:e2e` 可运行浏览器回归。fixture 使用独立数据库与离线测试模型；`FIRESIDE_TEST_PORT` 可覆写默认 18765，`CHROMIUM_EXECUTABLE` 可指定本机 Chromium。不能与同端口的另一 fixture 并行运行；截图、trace、构建与原始响应均放 FIRESIDE_TEST_ROOT，默认也是系统临时目录。

## 2. 门禁目标与当前差距

| 门禁 | 保留目标 | 当前状态 |
| --- | --- | --- |
| 架构与扫描 | 包/FSD 层间边界、术语、评分组件、视角键和主题对比度检查 | 现有 ESLint/TypeScript 可运行；完整边界与自定义扫描规则未建立；主题对比度已有核心测试 |
| 单元/属性/组件 | 纯函数性质、控件交互、feature 成功/失败路径 | 上述 Node 与真实 QueryClient 回归可运行；没有完整 React 组件/Hook 测试基础设施或随机树属性套件 |
| 契约 | OpenAPI 类型生成漂移、错误码、SSE 事件集合 | `check:api` 比对后端 OpenAPI/生成类型，负类型断言和生成客户端测试已补；旧手写 DTO 未全部迁移，SSE 载荷并非全部运行时验证 |
| 端到端 | 核心故事流程、权限、辅助技术、视觉和性能 | 4 个 Playwright spec，桌面/移动共 24 例；部分操作语义与性能有门禁，全站 axe/读屏/主题视觉矩阵未建立 |

`.github/workflows/verify.yml` 已配置 TypeScript、ESLint、Node、契约漂移与浏览器回归；配置存在不代表已有远程 CI 成功执行记录。

原覆盖率目标保留为建设目标：领域行覆盖率至少 90%；UI 导出有渲染与交互测试；关键 feature 有成功和失败路径。当前未测量或强制这些门槛，不能标为已达标。

## 3. 领域、组件与操作目标

| 编号 | 验收目标 | 当前差距或执行方式 |
| --- | --- | --- |
| T-FE-DOM-01/02 | 轨道图唯一节点、正传列、父子顺序、确定性、稳定布局；连续非关键幕折叠不吞命门/分岔/tip | trackFold 覆盖小链和 200 幕/5 分支固定样本；1000 例随机树属性套件未建立 |
| T-FE-DOM-03 | lineage 返回根到指定幕，与后端定义一致 | 需要对应纯函数回归 |
| T-FE-DOM-04 | 微美元格式化、汇率、零值、舍入、未知价格不等于零 | 当前有 money 测试，后续金额改动继续运行 |
| T-FE-DOM-05/06/08 | `canSee` 能力穷举、术语和错误码覆盖 | 手写表存在，完整自动覆盖未建立 |
| T-FE-DOM-07 | 事件按幕/seq 合并、id 幂等、乱序收敛 | streamCache 用真实 QueryClient 覆盖回放/回滚/乱序批次；不是所有任意事件排列的属性证明 |
| T-FE-UI-01/02 | 按钮费用、加载与禁用原因可访问；锁定开关可理解 | disabledReason 已关联 aria-describedby；浏览器验证可访问描述，全部控件费用/锁定组合未穷举 |
| T-FE-UI-03~05 | 徽记、命门、舞台提示的文字与语义；减少动态偏好 | 需组件/浏览器回归，不固定已淘汰的组件 prop 或字体 token |
| T-FE-UI-06 | 公屏播报节流到 2 秒内最多一次，真人等待有明确提示 | 独立 polite 计数区真节流，fake clock 覆盖持续流/空闲/卸载；本人等待 assertive 与整幕无 live 区有浏览器回归 |
| T-FE-UI-07/08 | 明暗/故事主题切换不重挂载正文；主题可读且预览隔离 | 核心和状态已有测试；浏览器生命周期仍需检查，新主题规范见 [08](08-story-themes.md) |
| T-FE-UI-09 | 打印不带操作外壳，作者备注和正文可辨 | 检查现有样式的 print 规则及真实打印；没有独立 print.css |
| T-FE-WID-01 | 稿纸有序、幂等、折叠、定位、虚拟化和跟随 | 每页 6 幕窗口、focus、旧幕收起、超过 200 条虚拟窗口与跟随已实现；5000 实际事件验证暂停/恢复。未自动淘汰已加载的旧页 |
| T-FE-WID-02~05 | 总结采纳/冲突/定稿、席位换人、方向报价、提醒闭环 | 当前有 UI，缺完整组件和失败路径套件；报价防抖待实现 |
| T-FE-WID-06~08 | 用量更新、轨道键盘操作、角色可见性 | 席位私聊内容应按实际受众验证，不能笼统断言角色永远看不到 PrivateInset |
| T-FE-WID-09 | 导入块数、分页、相抵处理和失败续跑 | 需要网络/组件回归；世界 SSE 与持续轮询都已存在 |

操作测试沿用 T-FE-FEAT-01~20 的范围：开幕、推演、定稿、候选、冲突、入座、分支、改写、捡回事实、提升世界层、选正传、私聊、真人回合、导出、导入、视角、服务配置、偏好、权限矩阵、自动推进。断言当前请求体、服务端错误、查询刷新和路由结果，不要求所有操作都包装成同名独立 Hook，也不把乐观更新当成每个操作必须已有的机制。

重点失败路径包括 `E_DRAFT_EXISTS`、`E_RUN_ACTIVE`、`E_TIP_MOVED`、`E_SUMMARY_REQUIRED`、`E_PARALLEL_LIMIT`、`E_RUN_NOT_AWAITING`、`E_PERMISSION_MATRIX`、导入/导出失败及 `E_BUDGET_EXCEEDED`。具体码以接口契约为准；失败后不得丢作者输入或静默显示成功。

## 4. 实时与视角回归目标

`streamCache.test.mjs` 使用真实 QueryClient 与 binder 的可控序列，浏览器 recovery/access-scale 补实际服务端时序；以下矩阵不代表每项所有组合均已覆盖。

| 编号 | 场景与必须断言 |
| --- | --- |
| T-FE-SSE-01/02 | 事件 seq 乱序和重复 id；最终顺序一致且不重复 |
| T-FE-SSE-03 | 断线带 Last-Event-ID 续传；重同步后恢复权威状态，连接提示随状态变化 |
| T-FE-SSE-04 | succeeded/failed/cancelled 后迟到 progress/awaiting 不让状态倒退；旧 run 进度不污染新 run |
| T-FE-SSE-05 | 每类事件更新/失效正确查询；失败/取消清理稿纸后，再完成 GET screen 和 recent 回放仍无已回滚事件；redo 同样验证 |
| T-FE-SSE-06 | 显式切视角关闭旧流、清缓存并以新席位重取；离开故事后重新进入、刷新、席位改给另一真人同样验证 |
| T-FE-SSE-07 | 只有当前应出手的席位可以提交；作者开启的私聊 run 等待真人时，human-turn 写入正确私聊 scope |

recent 回滚清理/墓碑、run 终态及归属保护、通用视角键已补。现有回归覆盖失败/取消后旧快照与迟到正文不复活、summary 失败保留正文、旧 run 不覆盖下一 run、跨视角回放及 5000 信封一次写入。解析器全部分片边界、每类失效映射和任意快速切换/mutation 并发仍可扩大覆盖，见 [02](02-api-client-and-realtime.md) 和 [06](06-view-mode.md)。

## 5. 端到端目标

正式 Playwright spec 已存在：

| 文件 | 当前覆盖 |
| --- | --- |
| `creative-flow.spec.ts` | 创作、采纳、定稿、分支、对照、导出；同一样本模组 JSON→内存上传→新世界开幕，人物/事实与新 ID 保留且无旧事件、原剧本不变；访客刷新/私聊；无效 branch URL 与窄屏控件 |
| `recovery.spec.ts` | 实际故障和取消后的正文回滚/刷新；流中断续传不重复 |
| `publications.spec.ts` | 不可变发布、独立取用后编辑/推演、撤回阻止新取用且保留既有故事 |
| `access-scale.spec.ts` | 5000 实际事件的挂载/滚动/跟随；换 Agent/另一 human 后私聊隐藏；拥有者跨路由/刷新归属与书房恢复角色/Wiki 路径；禁用描述与本人通知 |

补齐模组往返、书房恢复和无幕缓存的 run 乱序保护后，仅重测桌面/移动的创作金路径、owner 恢复、失败和取消共 8 条，均通过；此前其余已通过的浏览器用例没有在该轮重复运行。

下表保留更完整的 E2E 验收范围，并非已全覆盖清单。

| 编号 | 流程与断言 |
| --- | --- |
| T-FE-E2E-01/02 | 空库、示例、空白世界、新故事向导；当前路由与默认页签正确，重试不重复资源 |
| T-FE-E2E-03/04 | 开幕→推演→总结→采纳世界/剧本设定→定稿；稿纸顺序、费用与缓存一致 |
| T-FE-E2E-05/06 | 分支→推进→对照→捡回设定→选正传；只读对照不调用模型，既有内容不被删除 |
| T-FE-E2E-07 | 导出模组→导入为新世界→新故事；世界资料保留，旧故事事件不混入 |
| T-FE-E2E-08 | 作者→角色→全局页→同一故事→刷新→退出；受限内容不进入 DOM，缓存范围正确 |
| T-FE-E2E-09 | 申请/开启私聊→作者启动回合→真人出手→关闭；成员可读，非成员只能看到允许的迹象 |
| T-FE-E2E-10 | 推演失败/取消/重演→权威 screen 重取→实时重连；失败事件不复活、方向保留 |
| T-FE-E2E-11 | 策略允许/禁止跑团，权限矩阵约束，保存失败回滚 |
| T-FE-E2E-12 | 邀请认领、有效/失效会话、剧场我所知与公屏/私聊真人回合，客人无作者入口 |
| T-FE-E2E-13 | 主题预览/保存/冲突/刷新、跨故事切换、全局恢复与头像 |

预算验收继续覆盖未知价格、自动推进上限与预算耗尽的停止和反馈；当前不能仅靠报价数值大于零的检查证明完整预算保护。作者助手另覆盖会话世界隔离、保留输入、请求失败、提案审阅与并发版本冲突，详见 [10-world-authoring](10-world-authoring.md)。

CI 配置在 push/PR 运行现有完整套件；Playwright 将失败 trace/截图放临时 outputDir。远程产物上传、全覆盖率报告和独立视觉基线仍未配置。

## 6. 可访问性、视觉与性能目标

保留键盘焦点顺序、模态焦点循环/归还、下拉方向键、图谱节点导航、错误关联与读屏检查。未来页面自动检查以严重/致命 axe 违规为零为目标；当前没有完整自动门禁。视觉基线应覆盖实际主题规格与浅深色、桌面和窄屏，不沿用已被新主题系统替代的“三方向 × 两明暗”文件结构。

| 编号 | 保留预算 | 当前状态 |
| --- | --- | --- |
| T-FE-PERF-01 | 书房 LCP ≤ 2 秒，本机生产预览、4× CPU 节流 | 未建立持续测量 |
| T-FE-PERF-02 | 5000 事件滚动帧 p95 ≤ 16ms，初次渲染 ≤ 1.5 秒；虚拟化 DOM < 300 节点 | access-scale 通过真实 API 写入 5000 条，10 个滚动位置验证全部事件容器后代 <300；本机结果与测量定义如下。不是整个应用 DOM 或 4× CPU 节流后的保证 |
| T-FE-PERF-03 | SSE 单事件合并 ≤ 2ms，前台批处理、后台减少刷新 | 16ms 追加批次与一次缓存写入已回归；单事件耗时和显式后台积累未建立门禁 |
| T-FE-PERF-04 | 首屏 JS ≤ 350KB gzip，重型图谱按路由加载 | 当前有路由懒加载；没有包体预算门禁，需以实际构建统计验证 |

5000 条规模测量（本机生产静态构建、Chromium 桌面与 iPhone 13 视口模拟、无 CPU 节流）：

| 指标 | 桌面 | 移动视口 |
| --- | --- | --- |
| navigation start → 尾部记录首次 DOM 提交 | 560.6ms | 553.7ms |
| 滚动期间最多已挂载行/全部容器后代元素 | 14 / 100 | 13 / 93 |
| scroll 事件 → 虚拟窗口 DOM 更新 p95，10 个位置 | 1.1ms | 1.1ms |
| 两次 requestAnimationFrame 间隔 p95 | 9.2ms | 8.4ms |

DOM 提交耗时与帧间隔分别记录，前者不等于绘制完成；当前主机约 120Hz，不能从该帧间隔推断所有 60Hz 设备也满足严格 16ms。首次 DOM 提交、应用更新及本机帧间隔均在预算内，仍须在目标设备做帧/绘制和 CPU 节流测量。200 幕布局固定 5 分支样本采样 25 次，p95 约 0.32ms，未代替随机幕树压力测试。规模附件随 Playwright 生成，原始 JSON、日志与 trace 只留系统临时目录。

视觉截图本身不能证明性能、可访问性、权限或网络状态正确。人工检查按 [09](09-ui-audit.md) 执行。

## 7. 数据、契约与维护

- 使用隔离的 `FIRESIDE_HOME` 和离线测试模型准备数据，不能在用户日常数据库内造测试内容或清理数据。具体启动方式见 [09](09-ui-audit.md)。
- 角色夹具来自服务端已过滤的形态；不能拿作者数据在测试前手工过滤来证明服务端或查询缓存隔离。
- SSE 夹具包含乱序、重复、断线、终态后迟到消息和回滚后重取。失败注入方式以当前后端测试设施为准，不假定某个自然语言标记必定触发失败。
- `gen:api` / `check:api` 已生成和核对 OpenAPI 类型；`gen:msw`、术语同步、完整边界自定义 ESLint 与视觉快照仍未建立。旧手写 DTO 和全部 SSE 事件不能因此视为已自动比对。
- 新增或修改关键交互时补对应成功/失败回归。契约漂移与浏览器回归已接入 verify CI；后续扩展覆盖率、属性/组件与性能预算门禁。维护 AC 对应关系，不能因当前没有测试删除原验收目标。

## 8. AC 对应范围

| 验收组 | 主要验证范围 |
| --- | --- |
| AC-FE-SHELL-01~04 | 路由、用量、术语、主题；E2E-02/03/13、UI-07/08 |
| AC-FE-STUDY-01~03 | E2E-01/02、向导成功/失败 |
| AC-FE-STAGE-01~08 | DOM-07、WID-01~05、SSE-01~07、E2E-03/04/09/10 |
| AC-FE-LINES-01~03 | DOM-01/02、轨道交互、E2E-05 |
| AC-FE-COMPARE-01~04 | E2E-05/06、差异与定位 |
| AC-FE-WORLD-01~04 | Wiki、层级、来源、角色范围与 E2E-04 |
| AC-FE-INSIGHT-01/02 | 事实观测与定位，无评分 UI |
| AC-FE-EXPORT-01~03 | UI-09、E2E-07、各格式与鉴权 |
| AC-FE-SETTINGS-01~04 | 权限矩阵、服务/席位/主题、E2E-11/13 |
| AC-FE-IMPORT-01/02 | WID-09、E2E-07、分页与恢复 |
| AC-FE-VIEW-01~03 | SSE-06、E2E-08/12，服务端裁决与缓存隔离 |
| AC-FE-THEATRE-01~04 | E2E-09/12、剧场与续玩目标 |
