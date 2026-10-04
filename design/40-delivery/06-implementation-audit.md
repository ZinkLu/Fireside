# 06 · 实现状态与待办

更新于 2026-10-04。本页记录对当前 `backend/libs/`、`frontend/`、全部 design 文档及 docs 的检查结论。主要产品模块均已有实现，但仍有下列功能与验收缺口；本次文档同步和调试产物清理没有修复这些产品代码问题。

## 当前实现与文档依据

- 后端为 `backend/libs/` 下 23 个 uv workspace 包，使用异步 SQLAlchemy、Alembic、IoC、Dynaconf YAML、Ruff 和 Pyrefly。旧 MVP 的 `backend/packages/` 不参与当前运行与测试。
- 前端为 api-client、domain、theme、ui、web 五包；API 类型和客户端为手写。新故事入口是 `/?new=1`，邀请是 `/join/:token`，创作助手是 `/assistant`。
- 世界创作、提案采纳、Wiki、事件图谱、故事主题与 Agent 模板已有实现。空世界默认进入起草与提案，已有实体默认进入档案；当前助手通过导航、快捷键和就地入口进入。
- REST 当前有 134 个路径、168 个操作；[REST 契约](../30-contracts/01-rest-api.md)与 `frontend/openapi.json` 已同步。SSE 使用资源标识和查询失效的实际行为见[事件契约](../30-contracts/02-sse-events.md)。Exchange 当前为 1.1。
- [里程碑](01-milestones.md)、[验收表](02-acceptance-criteria.md)保留未完成目标；[验证矩阵](03-verification-matrix.md)区分可运行检查和待建设门禁。通过既有测试不等于所有验收项已经覆盖。
- PRD 和原型中的作品发布、版本与取用流程仍是产品需求，尚未完整进入模块契约和实现。它们不是可删除的调试资料。

## 优先修复的行为问题

### B-01 · P1 · 四类模型调用缺少业务归因

`fireside_server/adapters.py` 的私聊摘要分类、桌外分类、折叠改写和语义冲突判断传入空 `CallContext()`。`fireside_llm/_pai.py` 从该 context 直接写入归因 ID，因此费用虽在总账本中，却不进入 world/channel/act/run 对应合计。语义检测已有实际调用路径，不能视作不可达占位。

应在领域端口和适配器传递调用归属，补“启用语义检测后完整费用与 run 用量一致”的测试，不能仅比较已筛选出 run_id 的子集。依据：INV-9、AC-REH-08。

### B-06 · P1 · 自动推进预算漏掉方向生成和失败 run 的费用

`fireside_rehearsal/application/advance.py` 在检查演出报价前调用 driver 拟方向，并只在 run 成功后累计 `run.usage.cost_usd_micros`。driver 调用带任务 job_id、无 run_id；这一固定步骤的费用不会进入 `task.spent`，失败 run 的费用也可能漏计。早期设计伪码存在同样问题，已将其标为待修正，不能把照抄伪码当作满足 INV-9。

应以任务完整关联账本统计费用，在拟方向前也检查估算预算。报价不能保证实际费用绝不超限，但不能系统性省略必经调用。

### F1 · P1 · 失败或取消后事件会被前端缓冲重新插入

`frontend/packages/web/src/shared/api/realtime.ts` 的 recent 缓冲在 run 失败/取消时没有同步清理；screen 查询成功后会回放它。已用真实 binder 源码和内存 QueryClient stub 复现：追加事件 → run.failed 删除事件 → 服务端空稿纸返回 → replayRecent 再次显示已回滚事件。redo 清掉的既有事件也有同类风险。

应清除或墓碑化对应 run 的缓冲，限制回放窗口，并加入真实 QueryClient 回归。依据：AC-FE-STAGE-08。

### B-02 · P2 · 内心独白绕过 hydration 预算和估算

`fireside_memory/application/hydration.py` 先执行 `fill_budget`，再加入 inner_thoughts；独白未参与预算预留、`tokens_by_block` 和截断统计，estimate 也未计入。临时 SQLite + CharCounter 复现：窗口 200、输出预留 0、五条各 240 字独白时，实际总量 1222、分块和估算均为 22，且没有截断标记。

应把独白纳入统一装填与估算，同时保留已有的本角色/血统隔离。依据：AC-MEM-05/07。

### F2 · P2 · 迟到 progress/awaiting 可以覆盖 run 终态

同一 realtime binder 的状态等级检查只覆盖生命周期事件，progress 和 awaiting 分支无条件写缓存。已复现 succeeded 后到达 awaiting_human 会重新写入 awaiting。HandTray/DriverTray 仍检查 activeRun，减轻部分显示影响，但不能据此认为终态缓存正确。

应对所有 run 事件检查归属和终态，补乱序、重连与跨 run 回归。

## 其余功能与交互缺口

| 编号 / 优先级 | 当前实现与差异 | 后续工作 |
|---|---|---|
| B-03 / P2 | PDF 导入默认关闭是产品策略；显式开启后，容器的 pdf_extractor 仍为 None。错误提示中的 `fireside[pdf-import]` 和导出侧 `fireside[pdf]` extras 未声明。HTML/浏览器打印与 WeasyPrint renderer 已存在 | 补解析适配器、条件装配及有效安装路径；不能把浏览器打印也说成缺失 |
| B-04 / P2 | 文本/媒体网关提供方通过固定分支构造；`fireside.providers`、`fireside.media_providers` entry point 尚未发现或注册。导入、导出、裁定插件另已有实现，OpenAI-compatible/ComfyUI 也可配置 | 实现 registry/discovery 或明确延期，保留已支持的扩展路径 |
| B-05 / P2 | memory 先过滤已知事实，再用 Python cosine 或词项重合排序；未接上设计中的 FTS/BM25 与 sqlite-vec KNN。不是没有向量检索，也未发现因此越权 | 以大世界基准决定补索引路径；未测量前不声称达到规模性能目标 |
| F3 / P2 | 角色和访客缺少已开私聊的直接编辑器。当前可由作者启动子场次 run，轮到本人后通过 HandTray 发言并写入私聊 | 补设计中的直接 messages 交互；不能声称玩家完全不能私聊 |
| F4 / P2 | 稿纸已有逐幕折叠和指定幕展开定位，但请求完整血统并全量渲染；没有窗口加载、虚拟化、自动跟随或 SSE 帧批处理 | 落实长篇阅读与 5000 事件预算，当前未做规模性能实测 |
| F5 / P2 | 平行线图有分岔和线型，但布局明确无折叠，全树按行高展开，也没有 focus 深链和完整方向键导航 | 补过场折叠、定位和键盘操作；已有平行线业务仍可用 |
| F6 / P2 | entities/channel 的部分查询键不含 asSeat；显式 enter/exit 清缓存有缓解作用。owner 刷新、席位换给另一 human 及交叉路由恢复仍不完整 | 补查询键与身份恢复测试。此处是静态隔离欠账，尚未复现服务端越权或实际秘密泄漏 |
| F8 / P2 | 角色横幅是普通布局，会滚离视口；FactsPanel 仍显示层标记；关系图把全部 believed 边画成虚线，未区分 own | 对齐角色视角呈现要求；这是显示语义差异，不等于返回了秘密数据 |
| F9 / P2 | Button 的 disabledReason 仅 title；稿纸将整幕正文设为 aria-live，缺少节流提示区；轮到本人没有 assertive 提示 | 补辅助技术与组件回归。现有弹层焦点、Tabs/Select 键盘和 reduced-motion 已实现 |
| C2 / P2 | `media.*` 和 `binding.changed` 当前仅发作者；角色不会收到自己可见素材变化的实时通知 | 按可见性裁剪后推送，不能直接把完整素材及生成描述广播给角色 |
| C5 / P2 | 设置页修改提供方 endpoint 只更新进程内配置；密钥写 secrets.yaml，端点没有跨重启持久化 | 暂按 YAML 持久配置；补端点保存/恢复后再承诺设置页修改永久生效 |

较低优先项仍保留：无效 branch 只回退显示、未修正 URL；媒体 blob 使用组件生命周期管理，没有共享 LRU/上传进度；角色托盘的画像/档案入口、剧场独立记忆面板与最后路由恢复尚未全部提供。对照页的事实计数条形图与早期文字行设计不同，不能误报为作品评分，需产品确认呈现方式。

任务进度当前使用 SSE 与持续轮询并行。**ImportPage 已订阅世界流并在 import.progress 时失效查询**，同时每两秒轮询；此前“未订阅”的审计判断已纠正。只在断流时启用轮询、乐观更新等仍是可选的实现优化或后续目标，不能表述为当前行为。

## 交付和持续验证缺口

### C3 · 首次运行与发行包

当前源码运行按根 README 启动后端与 Vite 两个进程。后端支持手工指定 `server.static_dir`，但仓库尚无前端自动嵌入 Python 包的发行步骤。默认临时配置启动 TestClient 后，`GET /` 返回提示启动 Vite 的 text/plain。因此 `fireside serve --open` 单命令交付完整界面的 M0 目标仍未完成；前端构建本身通过。

### C4 / F7 · 契约生成、CI 与完整 bench

API 客户端仍为手写泛型请求，OpenAPI 快照现已更新，但没有自动生成或持续漂移门禁。仓库没有 CI workflow；提交钩子也不执行全部 pytest、前端测试、浏览器金路径与契约验证。现有后端 AST、固定种子随机性质、数据库和 HTTP 流程测试，以及前端 node:test 都是有效覆盖，不应因未采用原设计指定工具而忽略。

`fireside bench` 只注册 foundation，指标已有 decay_series、fork_act_id、terminal_diff_entities。完整人格趋同、hydration 保真、上下文增长等观测尚未提供；一次 foundation 报告不等于 PRD 全部地基观测通过。完整浏览器权限切换、SSE 乱序/回滚、长篇性能和外部提供方仍需验收。

Q-024 的双进程锁、Q-028 的导出页手动删除未实施，已在[待决问题](05-open-questions.md)中明确。强类型 ID 工厂已有，但公开服务/模型参数仍大量为 str，静态防误传也没有全面贯通。

## 检查覆盖与证据

审查覆盖全部地基、22 篇后端模块、13 篇前端模块、4 篇契约和交付文档；按职责、关键算法、路由、配置和现存测试核对，没有把“文件存在”当作完成判据。

| 范围 | 已核对的主要实现 | 保留问题 |
|---|---|---|
| 地基、kernel、store、server、CLI | 边界、知晓者/受众过滤、资产分类、定稿触发器、ORM/兼容迁移、IoC、任务、路由、样例 | 费用/类型贯通、静态分发、进程锁、持续门禁 |
| world、timeline、channel、access | 生效事实、出生值、血统、分岔、修订/撤回、个人图、私聊摘要、邀请与会话 | F3、F6；浏览器长期身份变化未完整验收 |
| memory、rehearsal、curation、insight | 回合 hydrate、人类回合、总结失败保留事件、候选采纳/冲突、pick/promote、对照/诊断/折叠 | B-01/02/05/06、F1/2 |
| llm、agents、adjudication | 网关、模型槽位/模板、工具隔离、harness、逻辑调用聚合账本、裁定过程/结果 | B-01/04；真实模型费用与效果未验收 |
| import、export、media、mediagen | 模组/剧本与素材往返、小说分块/续跑、投影、bundle、Foundry 源包、上传/绑定/生成/出处 | B-03/04、C2；真实媒体与 Foundry 客户端未验收 |
| authoring、theme、Wiki、事件图 | 世界快照并发、提案 revision/部分采纳/原子回滚、查询只读、跨世界引用、联网限制、主题快照 | 现有代码/测试未发现新增明确缺陷；不等于全部交互与模型效果已验证 |
| 前端架构、领域、UI、逐页与角色视角 | 路由、状态容器、缓存、术语、图布局、组件、入口、角色与访客读取 | F1–F9 及较低优先项 |
| 契约与交付 | REST 方法/路径、SSE payload/过滤、Exchange、错误登记、工具命令与里程碑 | C2–C5、F7 |

下列运行结果来自 2026-10-04 的实现审查，在本次仅改文档后没有重复全量执行：

| 检查 | 结果 | 限制 |
|---|---|---|
| 后端 pytest | 479 passed；10 条提供方适配弃用警告 | 不代表每个 AC 均有覆盖 |
| Ruff / Pyrefly | Ruff 通过；裸 Pyrefly 项目模式返回 0 diagnostics、60 suppressed | 该模式可能排除 uv editable 源码，不能据此宣称全量类型通过；应按验证矩阵使用逐文件钩子，suppressed 不算修复 |
| 前端 node:test | 9 个文件、47 passed | 主要为纯函数/交互状态，不是浏览器全流程 |
| 前端 typecheck / lint / build | 通过 | 构建不等于发行包完整 |
| REST / 错误码 | 原主契约 149/149 方法路径存在；服务端共 168 操作；36 个错误码都有文案 | 其余 19 个操作已补入契约；字段语义不能只由路径存在证明 |
| 实时 binder 与 memory 最小复现 | F1/F2/B-02 复现 | 临时验证尚未转成正式回归测试 |

本次文档维护另检查了本地引用、JSON、删除范围和产品文件哈希，重新导出了 OpenAPI；保留的原型引擎测试 18/18 通过。提交前再次核对产品文件与上述测试基线一致，并通过所有配置内提交钩子：Ruff 格式/lint、本次变更源码的逐文件 Pyrefly、ESLint、前端全部包类型检查。没有发起真实模型/媒体调用，也没有宣称完成完整浏览器或规模验收。

## 文档同步与清理结果

已同步当前目录/配置/工具链、Agent 记账与清理命令、路由、主题、SSE/REST、Exchange 1.1、验收状态，以及历史 ADR 的适用范围。一次 UI 审阅报告已改为可重复的[界面检查指南](../20-frontend/09-ui-audit.md)，移除了临时环境路径和一次性“全部通过”结论。

`docs/` 已删除 199 个调试/审阅文件，共 7,341,830 字节（约 7.34 MB）：reviews 下 190 个文件、coffin-queue 下 7 个运行快照 JSON、原型下 2 个绑定本机环境的浏览器调试脚本。清理前 239 个文件；新增 docs/README 后现余 41 个文件。已跟踪删除 15 个，另 184 个原为未跟踪审阅附件。

保留了 PRD、ADR 决策历史、原型、故事正文、Exchange 文档、host-plan、provenance 与原型引擎测试。旧 MVP、一次性 codemod、数据库兼容迁移、产品 Agent trace/prune 功能和本地故事数据库均不在这次删除范围。

今后的截图、DOM、临时检测 JSON 与日志放到 `.artifacts/` 或仓库外目录；`.gitignore` 已定向忽略 `.artifacts/` 和 `docs/reviews/`。长期 docs 只保留可理解、可维护的需求、设计、决策和示例，清理规则见 [docs 索引](../../docs/README.md)。
