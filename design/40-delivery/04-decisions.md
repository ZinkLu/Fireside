# 04 · 设计决策记录（D-xxx）

本设计做出的、影响多个模块的决策。每条含：决策、理由、被否决的备选、影响的不变式 / 模块。与 `docs/adr/` 的关系：ADR 是产品级架构决策（已采纳并被本设计遵守）；这里是**本设计文档集内部**的决策，实施时若要推翻需在此追加条目并说明。

实施状态核对于 2026-10-07。本表保留决策历史，不是待办清单；已落地决策不重复排期。后续决策明确取代早期方案时，以后续条目为准；实现与验证范围见[实现状态](06-implementation-audit.md)。

| # | 决策 | 理由 | 否决的备选 | 影响 |
|---|---|---|---|---|
| D-001 | **单进程本地架构**：一个 Python 进程承载 API、后台任务与 SQLite；无队列、无外部数据库 | 单机开源工具；复杂度与首次运行门槛成反比（PRD 待决 #14）| 独立 worker 进程 + Redis；Postgres | `04-architecture.md` |
| D-002 | **按限界上下文拆包**（当前 `backend/libs/` 有 23 包，含后续增加的 `ioc`、`agents`、`theme`、`authoring`；清单见后端 monorepo 文档），持久化实现集中于 `store` | 领域包保持纯净、易测；单一 schema 与迁移；跨上下文查询（血统 × 设定）在一处实现 | 每包自带 adapters（schema 分散、迁移排序难）；单一大包（边界靠自觉）| A1–A4 |
| D-003 | **`timeline` 只存结构**（树、ref、正传）；方向 / 席位快照 / 总结 / 用量归 `rehearsal.ActRecord` | 保持 timeline 依赖为零（只依赖 kernel），符合 ADR-0001 "跨域引用一律用 id" | Act 大对象含一切（timeline 反向依赖 rehearsal 概念）| INV-6 |
| D-004 | **世界层 fact 全局生效；channel 层按血统生效；终止按血统（`act_id=null` 全局）** | PRD §10 "上提后所有平行线生效"；世界 = 所有演出共享的真值 | 世界层也按出生幕血统生效（会让"收进世界"在其他线上不可见）| `03-domain-model.md §11.2` |
| D-005 | **模组取出生值**：忽略 `event` / `resolution` 终止，尊重 `revision` / `retract` | PRD §7.4.2 与待决 #12 | 取最新生效值（守卫会死在模组里）| EXP |
| D-006 | **受众在事件写入时快照**（`audience_seat_ids`）| 成员资格事后可变；"当时在场的人"才是可见性的真相 | 读时按成员表计算（后加入者会"回忆"起没听过的话）| INV-1 |
| D-007 | **幕内单一 seq 计数器 + 子 channel 串行** | 解决 PRD 待决 #10；hydration 排序确定 | 每子 channel 独立 seq + 时间戳合并（并发时不确定）| CHN |
| D-008 | **归属层为纯函数**；知晓者缺省由证据事件受众推导 | INV-5；零 LLM；错误方向保守 | 模型判定归属；知晓者靠模型判断 | CUR |
| D-009 | **每分支一个活动 run，同 channel 跨分支可并发** | "并行推进两条线"是产品核心；分支间草稿幕互不相干 | 每 channel 一个 run（无法真正并行）；无限并发（seq 与成本失控）| REH |
| D-010 | **方向不直接进 Agent 上下文**：编剧写法由导演职能转成每席位幕前指令；TRPG 写法转成公开旁白（障碍）| PRD §8.1 导演在幕前、Agent 看不见；原型"席位上的角色看不见方向"；TRPG 反转（§8.2 规则二）| 方向作为 system prompt 直接给所有 Agent（破坏信息差、无法区分导演与旁白）| INV-1, INV-3 |
| D-011 | **秘密建模为 `Fact.knowledge`**，档案不存"什么为真" | 单一真相来源（fact）；hydration 按 knowledge 过滤 | 档案 `secrets[]` 字段（双真相来源）| WLD, MEM |
| D-012 | **线头 / 提醒处置为 `Annotation` 元数据** | INV-4 只允许 fact / event 两类资产；批注不进真值与 hydration | 第三类资产 "thread"（PRD §14.1 已否决类似方案）| INV-4 |
| D-013 | **降级摘要 = 模板 × 受控词表 × 枚举内分类** | PRD §6.4 ⚠️ 受限生成；待决 #7 缺省最小 | 便宜模型自由摘要 | INV-1 |
| D-014 | **无草稿时 cherry-pick 自动开"整理草稿"** | 定稿幕不可变，新 fact 必须有出生幕；对用户表现为"一步可撤销" | 禁止无草稿 pick（对照页操作会失败）；直接挂到 tip（破坏不可变）| CUR, TLN |
| D-015 | **角色视图由服务端裁决**（`as_seat`），前端只负责隐藏能力 | 同一个 `visible_events()` 服务 hydration 与 UI，可验证 | 前端过滤（不可验证、客人场景失效）| A9, INV-1 |
| D-016 | **契约先行**：OpenAPI 生成类型与类型化客户端，提交前本地校验漂移（`pnpm check:api`）；生成与漂移检查已实施（远端 CI 已按 D-058 移除） | 前后端并行实施；类型安全 | 手写客户端 | A8 |
| D-017 | **蒸馏按段共享、独白按角色**；缓存键含 `act_id` | PRD §7.3 O(channel) 而非 O(角色 × 幕)；ADR 缓存跨分支共享 | 按角色蒸馏 | INV-7, INV-10 |
| D-018 | **结构冲突零 LLM（单值谓词区间重叠）；语义冲突可选** | PRD §7.2 免费一致性检查；成本旋钮 | 一律模型判定 | CUR |
| D-019 | **驱动席建模为 `Seat(role=driver)`**，可由 Agent 占据 | P3 席位等价对驱动席同样成立；"把这条也推到第 N 幕"需要 Agent 驱动席 | 驱动席为 channel 的隐含角色 | CHN, REH |
| D-020 | **前端分层 + TanStack Query（服务端状态）**；原计划的 Zustand 当前由 React 状态与 useSyncExternalStore 外部 store 替代，sessionStorage 保存标签页身份/视角；完整 FSD lint 待补 | 单向依赖可用 eslint 校验；服务端状态与 SSE 补丁天然配合 | Redux 全局；无分层 | FE |
| D-021 | **SQLite + FTS5 + sqlite-vec；触发器守护不可变** | 本地单文件；不变式下沉到数据库层可被直接测试 | 应用层检查（可绕过）| INV-6 |
| D-022 | **成本以 USD 微单位整数记账，展示货币前端换算** | 避免浮点；提供方定价均为 USD | 直接存人民币浮点 | INV-9 |
| D-023 | **PDF 缺省走浏览器打印，服务端 PDF 渲染可选** | 少一个重依赖；原型验收说明同此路径 | 强制 weasyprint | EXP |
| D-024 | **官方发行版 PDF 导入策略关闭** | PRD §12.4 | 开放任意 PDF | IMP |
| D-025 | **`facts_invoked` 由总结产出** | 死设定检测需要"本幕用到了哪些设定"，总结已在读全部事件，边际成本零 | 独立抽取步骤 | REH, INS |
| D-026 | **DirectionAssistant 必须沿声明轴取值** | PRD §8.3 递归风险 | 自由生成 N 个 | REH |
| D-027 | **世界层 fact 的 `born_act_id` 仅作出处** | 与 D-004 一致 | — | WLD |
| D-028 | **受控谓词 13 个，不含 `caused`** | PRD §7.2 因果不进图 | 开放谓词 | WLD |
| D-029 | **Agent 一回合输出为结构化 `TurnOutput`（受限输出）** | 事件类型、子 channel 申请、裁定请求都需机器可读 | 自由文本再解析 | REH, LLM |
| D-030 | **人类回合默认无超时**，驱动席可 skip / let_agent | 单人本地使用无需超时；客人场景 P2 再加 | 固定超时自动跳过 | REH |
| D-031 | **示例世界以交换文档形式随包分发** | 同一份数据既是首跑内容又是导入 / 导出的测试夹具 | 代码内硬编码种子 | CLI, IMP |
| D-032 | **前端在角色视图下不缓存作者视图数据于同一查询键** | 避免切换瞬间闪现不该看的内容 | 共用缓存再过滤 | FE-VIEW |
| D-033 | **总结阶段失败不回滚演出事件**；`Run.error.stage` 区分 `perform` / `summary` | 演出已完整，重跑要再付一遍；总结可单独重生成 | 一律回滚 | REH |
| D-034 | **整理草稿是一种 ActRecord.kind**（`tidy`）：无方向、无运行，定稿免总结 | 让 cherry-pick 在无草稿时仍能有出生幕且一步可撤（D-014 的落地形式） | 允许 fact 直接挂到不可变 tip | REH, CUR, TLN |
| D-035 | **语义冲突可裁决为 `both_hold`** | 语义判定有误报，需要"两者都成立"的出口；结构冲突不允许 | 让用户 keep_existing 后手写 | CUR |
| D-036 | **谓词注册表留在 `world`**；`channel` 只校验三元组形状 | 保持 channel 只依赖 kernel；谓词校验由写入前的 rehearsal / curation 完成 | 下沉到 kernel | WLD, CHN |
| D-037 | **幕结构是森林**：`redraft` 首幕产生第二个根；`Timeline.root_act_id` 记首根，`TimelineView.roots[]` 列全部 | P5 要求任何幕都能"回到这里换一条路"，首幕不能例外 | 禁止对首幕 redraft | TLN, INS |
| D-038 | **`ActCastProvider` 依赖倒置**：channel 声明、rehearsal 实现 | 主公屏受众需要在场席位，而在场归 ActRecord；不让 channel 依赖 rehearsal | 把在场席位搬进 channel | CHN, REH |
| D-039 | **通用任务资源** `GET /tasks/{id}` + `stream.resync` 事件 | 长任务需要 SSE 之外的回退；环形缓冲淘汰需显式信号 | 只靠 SSE | SRV, FE |
| D-040 | **对照页"以 X 为正传" = `PUT canon` + 另一条 `PATCH abandoned`** | 原型"定谁为正传，另一条自动留作番外"；线型派生依赖 `status` | SetCanon 自动改动另一分支状态（隐式副作用） | FE-COMPARE, TLN |
| D-041 | **报价是零成本纯计算**（历史均值 × 单价），可随方向 / 计划变化防抖重算 | 用户改一字就想看代价变化 | 报价调模型估算 | LLM, FE-STAGE |
| D-042 | **素材是附件，不是资产**：新增 `media`（素材库）与 `mediagen`（生成媒体网关）两个上下文；`media_*` 表归 V-4a 的第四类；素材不进 hydration、不进 fact / event、不影响导出内容层 | 用户要"按世界观管理图片 / 音乐生成"，但 PRD 的护城河全在文字不变式上；把素材做成装饰层既满足需求又不让 INV-1/2/4 多一个例外 | 把图片挂在 `Entity.attributes` 里（无出处、无可见性、无去重）；把素材当第三类资产（INV-4 破防，PRD §14.1 同类否决）| INV-1/2/4, MED |
| D-043 | **二进制内容寻址落文件、元数据落库**：`kernel.BlobStore`（sha256）+ `store.LocalFsBlobStore`；`media_assets` 只存 `blob_ref` | 去重、完整性可校验、导出 / 导入靠哈希判重、备份策略清楚；SQLite 里塞几十 MB 音频会让 WAL 与 `VACUUM INTO` 备份膨胀 | SQLite BLOB 列（单文件优雅但备份与 WAL 代价高）；按 id 命名文件（无去重、无法校验）| STO, MED, EXP |
| D-044 | **取图走 `fetch` + object URL，不发签名 URL** | 与 D-020 / SSE 不用 `EventSource` 同一理由：`<img src>` 带不了 `Authorization`；单机场景 blob 在内存里毫无压力；签名 URL 需要密钥轮换与过期语义，多一套东西 | 短期签名 URL；cookie 会话 | FE, SRV |
| D-045 | **生成媒体网关独立成包但复用 `llm` 的账本与密钥**（`mediagen → llm`）| 一张账本一处"本月已花"（INV-9）；密钥 / 重试 / 限流不重写；但图像 / 音频的计价、参数、异步轮询与文本完全不同，塞进 `llm` 会让"模型网关"失去单一职责 | 全部塞进 `fireside_llm`；两张账本 | LLM, MGN, INV-9 |
| D-046 | **出处不可变且随文件走；可跑层缺省不带生成素材** | PRD §12.2 的社区语境：AI 美术在 TTRPG 社区比 AI 文本更敏感；诚实标注比技术限制有效（§12.4）；Foundry 包"高调"（§12.3）| 出处可编辑；导出一律带全部素材 | MED, EXP, IMP |
| D-047 | **画像是 `Entity.avatar_ref` 单值字段，其余素材走 `MediaBinding` 槽位** | 画像已被术语表、角色视图规则（`13-access §4.2`）与原型引用，是实体的"脸"；场景 / 配乐 / 图集是可多可少的装饰，用统一绑定表避免给每个实体加一堆 `*_ref` | 全部走绑定（画像要多一次 join，且 `as_seat` 的 Entity 裁剪规则要改）；全部加字段（每种素材改一次 schema）| WLD, MED |
| D-048 | **描述组装零模型调用，润色可选且缺省关** | 与 D-018（结构冲突零 LLM，语义可选）同一成本哲学；从档案与公共知识 fact 拼描述是纯函数，可测、可断言不泄密 | 一律让模型写描述 | MED, INV-9 |
| D-049 | **绑定到已定稿的幕是允许的元数据操作** | 与 D-012（批注是元数据）一致：绑定表无外键到 `acts`，不触发 INV-6 触发器；作者事后给旧幕配图是常见需求 | 定稿后禁止配图 | MED, INV-6 |
| D-050 | **素材上传 mime 按魔数判定、白名单、SVG 不收、图像去 EXIF** | 本机服务也可能被 `bind=0.0.0.0` 暴露；SVG 是脚本载体；EXIF 含 GPS | 信任上传声明；收 SVG | MED, SRV |
| D-051 | **素材可见性用 fact 的知晓语义**：`MediaBinding.knowledge` 与 `Fact.knowledge` 同形同义，插图（`fact` 目标）直接继承；不按槽位硬编码可见规则 | "图片是对角色 / 设定的描述"，描述的可见性就该和被描述之物一致；一条谓词 `known()` 服务 fact、素材、关系图三处，属性测试共用生成器 | 按槽位与在场硬编码（第二套规则，作者无法覆盖）；素材一律公开 | INV-1, MED, WLD |
| D-052 | **角色视图的关系图是换输入重构，不是全知图的裁剪**：`GraphQuery(as_entity)` 以 `facts_known(entity)` 构图，`believes` 边在两种图都画并标 `modality` | 个人视角必须由构造保证（A9、INV-1）；信念边是"这个人以为的世界"的一部分，藏起来反而不是他的视角 | 前端过滤全知图；个人图去掉信念边 | INV-1, WLD, FE-WORLD |
| D-053 | **文本补全经 pydantic-ai-slim 发出，网关保留模型解析 / 账本 / 限流 / 重试 / 密钥**：`Gateway.model()` 返回包了计量的 pydantic-ai `Model`，`Gateway.call()` 内部用一次性 `Agent`。原按用途/档位路由的配置方案已由 D-057 取代，SDK 与统一计量的职责不变 | 工具调用循环、结构化输出的多模式降级（tool / native / prompted）、消息历史序列化由 SDK 承担；账本及业务调用归因仍属本产品（INV-9） | 继续手写 httpx 适配器并自己实现工具循环；完全交给 pydantic-ai（失去统一账本与 run 归因） | LLM, AGT, INV-9 |
| D-054 | **Agent 是实例：持久化档案 + 每回合现场组装**；运行时对象不跨回合存活 | 不同角色要有各自的世界观 / 口吻 / 工具（作者可调）；状态放在档案表与事件日志里，回滚与分支仍然天然正确（INV-2 不变） | 进程内常驻的 Agent 对象（回滚后记忆污染）；把配置写死在提示词里 | AGT, RHS, INV-2 |
| D-055 | **内心独白是工具，不用模型 thinking；独白是受众仅本席位的事件** | thinking 是模型的真实推理，可能带作者视角与元认知，不能当作角色的念头；独白另起一次只吃角色可见上下文的调用，口吻与 thinking 无关。做成事件就自动获得分支 / 回滚 / 可见性 / 作者视图，不用第二套存储 | 开 thinking 并把 thinking 当独白；独白另建表（要重做回滚与可见性）；独白进段蒸馏（会打破 D-017 的按段共享） | AGT, CHN, MEM, INV-1 |
| D-056 | **持久化用 SQLAlchemy 2 异步 ORM，写法照 puzle-apps**：`MappedAsDataclass` 实体 + `BaseEntityRepository[T]` + contextvar 会话 + `@transaction` 装饰器 + Alembic；全部代码 `async` | 表结构写在 Python 里可读可查（作者要能维护）；类型化实体与 JSON 列（`JsonOf(T)`）把字典挡在数据库那一侧；与 pydantic-ai 的原生异步一致，不再在线程与事件循环之间来回跳 | 继续手写 SQL + 同步 UoW（字典横飞、难以阅读）；同步 ORM（与 pydantic-ai 异步栈割裂） | STO, 全部包 |
| D-057 | **llm 层只管提供方与密钥；模型、提示词、harness 能力在 Agent 上配置**：全局角色模板（模型 / 命门幕模型 / 系统提示词 / 缺省工具 / harness 开关）+ 每部剧本的 Agent 档案覆盖；没有 Agent 的系统任务用设置页的三个缺省模型槽位（default / cheap / embed）。最终系统提示词 = 角色基础指令 → 模板的系统提示词 → 档案的世界观 / 口吻 / 额外要求。Agent 默认挂 pydantic-ai-harness 的技能、工具结果外溢、自动压缩 | 选模型是创作决定，应该在作者看得见的地方（Agent 页面）做，而不是藏在 YAML 的档位表里；模型可以自由切换（任意 `provider:model`），档位路由只是多一层间接 | 保留按用途的档位路由 + 席位 / 剧本覆盖；每个系统任务也做成可配置的 Agent（配置项过多） | LLM, AGT, FE-SETTINGS |
| D-058 | **移除远端 CI，门禁 = prek 钩子 + 本地验证顺序**：静态检查（ruff / pyrefly / eslint / tsc）走提交钩子；pytest、前端测试、契约漂移、原型回归、Playwright、发行冒烟按仓库根 `AGENTS.md` 的顺序本地自查 | 单人本地项目，CI（verify.yml）自加入起因 job 级 env 误用 `runner` 上下文从未运行过；本地环境补齐可选依赖（`uv sync --extra pdf-import`）后全部门禁可复现 | 修复并保留远端 CI（维护两套环境）；把重测试也塞进提交钩子（提交体验差） | 全部 |
| D-059 | **Agent 入口全局化：右下角悬浮球替代剧本顶栏的 Agent 菜单**。悬浮球只在作者视角出现，弹出菜单：创作助手（打开全局 Drawer）、阵容与 Agent 档案（D-062 前叫角色配置）、演出记录（后两项进入当前剧本；剧本之外只显示创作助手）。剧本顶栏「更多工具」不再收录 agent 入口，侧栏「创作助手」链接保留为次要入口 | Agent 能力（创作助手、角色配置、演出诊断）不隶属某个页面，埋进顶栏下拉里不可发现；悬浮球在任何页面（含世界页、书房）一键可达 | 每页重复放置入口；把全部 agent 功能塞进一个大而全的全局面板 | FE, AGT |
| D-060 | **演出过程透明化：trace 保留思考片段并记录上下文构建**。`agents.keep_thinking`（缺省开）控制 trace 消息里保留模型返回的 `ThinkingPart`；`agent_traces.context_json` 保存 `TraceContext`（区块、token 分布、检索与缓存统计，由 rehearsal 从 `HydratedContext` 转换）。两者都是作者可见的调试数据（缓存类），**无论开关如何不进事件、不进上下文、不当独白**（D-055 不变） | 作者需要看到"这个角色这一回合看到了什么、怎么拼出来的、想了什么、用了什么工具"才能诊断演出；trace 本来就是作者权限下的调试记录，保留 thinking 不泄露给角色或访客 | thinking 永久剔除（诊断信息缺失）；把 thinking 当独白展示（违反 D-055） | AGT, MEM, FE |
| D-061 | **agent loop 抽象：跑工具循环的 harness 是可替换的第二公民**。实例层只面对中立契约（`fireside_agents/loop.py`：`AgentLoop` / `LoopRequest` / `LoopResult` / `LoopCapture` / `LoopTool`，不 import pydantic-ai）；pydantic-ai（含 pydantic-ai-harness 能力）降级为缺省实现（`loops/pydantic_ai.py` 是该包里唯一 import 它们的文件，架构测试守护），`agents.loop` 配置选择、`AgentHost(loop=…)` 可整体注入。转录格式归 harness 所有（trace 只存不解析）；计量归 harness，但"一次 loop = 账本一条"的归因规则（INV-9）不变 | 工具循环的实现（pydantic-ai / Claude Agent SDK / Codex）是可替换的执行细节，不该长进实例与角色层；中立契约让换 harness 不动提示词、工具目录与 trace 写入；`LoopCapture` 保住失败路径的部分观察（trace 成败都写） | 继续让实例直接拼 pydantic-ai `Agent`（换 harness 要改全部角色与测试）；为中立层再造一套消息模型（多一层镜像，前端已按 pydantic-ai 消息 JSON 解析） | AGT, LLM |
| D-062 | **设置按「怎么用」重排并一律自动保存**。全局设置分「推演」（服务与钥匙 → 模型分配 → 模型目录 → Agent）与「我与数据」两组：文字与画与音的服务合成一张表，运行引擎改为单选，模型目录单独成页，内置引擎专属的上下文处理只在实际用内置引擎时出现。剧本设置为基本 / 写法 / 阵容 / 推演 / 外观：席位与 Agent 档案合并为「阵容」（台前 / 幕后），机关细项就地展开，导出分区取消。每个可覆盖的值标明跟随谁、现在是什么。设置一律自动保存（开关与选项立即，文字停顿或离开输入框时；越界不保存；失败退回服务端的值）；新增服务、测试连接、恢复默认、邀请与撤下席位这类动作仍是按钮，唯一不自动保存的设置是先预览再应用、带修订冲突检测的故事主题编辑器。Agent 职责名改为演员 / 幕前指令 / 旁白 / 幕总结 / 方向助手 / 驱动席，避免与驱动席称呼「导演」撞名 | 旧布局按实现分层（引擎、提供方、模板）而不是按作者的问题组织：同一把钥匙两处可改、模型在四处以四种叫法出现、「导演」既是席位又是 Agent、剧本里的 Agent 档案不在剧本导航里；保存方式也有三种 | 保留分区只改文案（结构问题不变）；统一成显式保存栏（与作者选择的自动保存相反） | FE-SETTINGS, AGT |
| D-063 | **功能模块按登记表组织，配置文案直白、一词一义**。所有导航入口、页面标题、设置分区与世界页分页登记在 `web/src/shared/modules.ts`，侧栏、剧本顶栏、Agent 悬浮球与页面 h1 都从这里取名（[11-information-architecture](../20-frontend/11-information-architecture.md)）。侧栏分「创作」（首页、世界、剧本、作品库）与「工具」（创作助手、导入资料），设置在底部；剧本顶栏直接列出全部子页，分「创作」（舞台、世界与设定、故事线、故事诊断）与「管理」（调用记录、导出与发布、剧本设置），取消「更多工具」下拉；对比故事线归入故事线；世界页加「概览」分页，导入、导出与发布、编辑世界放到抬头。配置语域只用通用说法（API 密钥、文本 / 图像与音频、默认、主模型 / 轻量模型 / 嵌入模型、模式、启用的功能、席位与 Agent、归档），一个概念一个名字（故事线、对比、冲突、伏笔、关键幕；调用记录与演出内容分开）。改名后的旧说法登记在 06-glossary §7.1，前后端扫描测试与 `navigation.spec.ts` 拦截 | 功能按实现顺手的位置散落：演出记录只能从悬浮球进、导出发布与世界操作藏在下拉或折叠里、同一概念两三种叫法（平行线 / 故事线、对照 / 对比、相抵 / 冲突、演出记录一词两义）；设置用比喻（钥匙、画与音、机关、轻活用、命门），作为配置项不够直白严谨；导航名、页面标题与正文提到它时的名字各写各的，改一处漏一处 | 只改文案不建登记表（下次新增页面还会各写各的）；继续用「更多工具」收纳管理页（不可发现）；保留戏剧化配置文案作为产品调性（配置项要能被准确理解与检索） | FE, FE-SETTINGS, 全部用户文案 |
| D-064 | **外部编码代理（Kimi Code / OpenCode）经 ACP 接入为运行引擎，角色工具经本机工具桥提供**。两者都驱动本机 2.x 命令行的 ACP 模式（stdio JSON-RPC），共用 `loops/_acp.py` 客户端与 `loops/_acp_loop.py` 骨架（提示 + 校验 + 一次修复的结构化输出、取消、隔离兜底、一条账本）；隔离各按其配置机制做（Kimi：临时 `KIMI_CODE_HOME` + `SYSTEM.md` + 工具白名单，凭据目录链接回用户目录；OpenCode：临时 `HOME` + 内存数据库 + 配置里全部拒绝只放行工具桥的自定义 agent，带入用户存的 API 密钥）；角色工具由 `loops/_mcp_bridge.py` 在本机回环端口上提供最小 MCP 服务（随机端口 + 令牌，回合结束即关），代理以 stdio 方式启动标准库中继 `_mcp_relay.py` 接入；自己解析模型名的引擎登记命名空间，网关目录据此放行 `kimi:…` / `opencode:…`（窗口取注册表，网关调用与报价照旧不可用） | 两个工具都把会话、用户配置、MCP 与技能当作上下文的一部分，只有它们自己的配置机制能可靠关掉；ACP 是两者都支持的稳定程序接口，且不需要在领域包里引入 HTTP 客户端；MCP 是两者都能接的工具扩展点，桥只暴露本回合的中立工具，INV-1 仍由中立工具保证 | 各自的打印模式（`kimi -p` 的 stream-json 不报用量、OpenCode 的 `run` 走用户后台服务）；OpenCode 的 HTTP API（要在领域包里放 HTTP 客户端，破架构守护）；照 Codex 那样不带角色工具（演员没有回想与独白）；用 `mcp` 包或 uvicorn 起 HTTP MCP（后者在服务进程里会抢信号处理） | AGT, LLM |
| D-065 | **Claude Code 与 Codex 保持经各自 SDK 直连的一等引擎；Codex 补齐角色工具与计量**。Codex 的角色工具复用工具桥：`thread_start(config=…)` 登记 thread 级 stdio MCP 服务器，`enabled_tools` 只列本回合工具、自动批准，通知流只放行桥上工具与只碰得到工具桥的 MCP 资源工具；用量取 thread 累计值（缓存命中与推理已含在输入 / 输出里，不重复计），累计值每涨一次计一次模型响应；账本记 Codex 实际用的模型（`thread/read`，跟随改道），按网关目录价格估算费用 | SDK 直连保留原生结构化输出（Claude `output_format`、Codex `output_schema`）与细粒度隔离（Claude `tools=[]` + `setting_sources=[]`；Codex 进程级覆盖、改写模型目录、临时 `CODEX_HOME`）；工具桥已在 Kimi Code / OpenCode 上验证，Codex 的 thread 级 MCP 配置经 JSON-RPC 传递，令牌不进命令行；真实运行核对过 `total_tokens = input + output`，旧算法把缓存与推理多计了一遍 | 经第三方 ACP 适配器（`@agentclientprotocol/claude-agent-acp`、`@agentclientprotocol/codex-acp`）统一成 ACP：多一个 Node ≥ 22 进程与一层翻译；Codex 适配器换不了基础指令、回合不带输出 schema；Claude 适配器缺省加载用户设置、校验过的结构化结果不回传；Codex 的 `-c` 进程级配置挂工具桥（令牌进命令行） | AGT |
| D-066 | **Antigravity 经 Google 的 Python SDK（`google-antigravity`）接入为运行引擎**。SDK 自带 `localharness` 运行时，角色工具以 `ToolWithSchema` 在本进程执行；隔离靠 SDK 配置：`CustomSystemInstructions` 整体替换系统指令、内置工具只留 `finish`、关子代理、策略全部拒绝后只放行本回合工具与 `finish`、运行时数据 / 存档 / 工作目录 / HOME 放回合即删的临时目录；结构化输出走 `finish`（`response_schema`），没调时回退解析文本并修复一次；用量按 Gemini 口径，网关目录为 `google:` 命名空间登记 models.dev 来源（快照收录 `google`）估算费用；密钥是 `SecretsStore` 的 `gemini`（`GEMINI_API_KEY`） | Antigravity 命令行（`agy`）没有 ACP，可编程的只有 headless stream-json，且它的记忆、插件与 Google 账号登录没有可靠的隔离开关；SDK 有完整的程序接口（系统指令、工具开关、策略、数据目录、结构化输出、用量、取消），与 Claude / Codex 的 SDK 直连同一层次；models.dev 有 Gemini 价格 | 驱动 `agy` 的 stream-json（自写协议客户端，隔离不可控）；把 Gemini 做成网关的完整模型服务（适配器、目录、设置页，范围大，留待以后）；SDK 用 Google 账号登录（SDK 不支持） | AGT, LLM |
| D-067 | **三条 SSE 并为一条 WebSocket：一个标签页一条实时连接（`/api/v1/ws`），多路复用剧本、世界与创作助手话题；助手回复改为后台任务，断线不打断，靠快照与重读恢复**。第一条消息认证（浏览器 WebSocket 带不了请求头，令牌也不进 URL）；浏览器页面须同源或在 `server.realtime.allowed_origins` 中（本机无口令时回环即拥有者，WebSocket 不受同源策略保护）；每个订阅各自裁决视角并带游标续传，补不齐回 `resync`；消息模型并入 OpenAPI 由 `check:api` 守护；配音状态改为推送（`voice.changed`）。助手回复用客户端生成的 `reply_id` 去重，同一对话同时只跑一条，状态在内存保留十分钟并经会话详情的 `latest_reply` 重读；进程重启后按中断处理并把草稿还回输入框 | 用户决定统一到 WebSocket；HTTP/1.1 下每条 SSE 长期占用浏览器每个来源约 6 条连接中的一条，多标签页会卡住普通请求；助手回复不应因一次网络抖动而作废 | 保留 SSE 并合并成每标签页一条多话题 SSE（改动更小，见评估）；助手回复继续随连接断开而取消 | SRV, ACC, AUT, FE |
