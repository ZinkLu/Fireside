# 01 · 里程碑

排序依据是 PRD §13.2 的开源逻辑：**什么最快能让人运行并完成一个创作流程**。每个里程碑是一个可演示、可验收的**竖切片**（前后端同时到位），不是按层推进。退出判据引用 `02-acceptance-criteria.md` 的编号。

```mermaid
gantt
  dateFormat  X
  axisFormat  %s
  section 地基
  M0 首次运行与骨架        :m0, 0, 1
  M1 一幕闭环              :m1, after m0, 2
  section 差异化
  M2 平行线与对照          :m2, after m1, 2
  M3 设定整理与提醒        :m3, after m2, 1
  M4 导出、导入与重开桌    :m4, after m3, 1
  M5 子 channel 与角色视图 :m5, after m4, 2
  M6 诊断                  :m6, after m5, 1
  section 后续
  M7 跑团写法              :m7, after m6, 2
  M8 游玩、分享与可跑层    :m8, after m7, 2
  M9 素材：画像、场景与配乐 :m9, after m6, 2
```

（横轴为相对工期单位，不是日历。）

## 当前交付状态

M0–M9 是产品范围与退出判据，不能从某个模块存在就推断该里程碑已验收。当前主要后端模块与页面均已存在；本文件保留尚未满足的目标，具体缺口见[实现状态](06-implementation-audit.md)。

- M0：源码开发需后端与 Vite 两个进程；可手工指定静态目录，前端自动嵌入发行包、客户端生成与完整 CI 仍待建设。现有前端为 api-client/domain/theme/ui/web 五包，`config`、`e2e` 是原规划的职责划分。
- M1–M6：主要业务流程已有实现；费用归因、自动推进与 hydration 预算、SSE 状态回滚和长篇界面仍有未完成项。
- M4：JSON/Markdown/HTML、bundle 与浏览器打印已有；服务端 PDF 可选依赖与解析装配尚未闭环。
- M7–M9：TRPG、邀请/剧场、Foundry、媒体网关已有实现；真实外部提供方、Foundry 客户端及规模性能未在本轮验收。
- 各里程碑下列出的 CI、E2E 和演示退出条件均需独立提供证据；当前通过测试的范围见[验证矩阵](03-verification-matrix.md)。

## M0 · 首次运行与骨架

**目标**：`fireside serve --open` 一条命令看见书房；示例世界可安装；无 key 也能用离线模型走通一幕的界面流程。

| 范围 | 内容 |
|---|---|
| 后端 | `kernel` `store`（schema v1、迁移、触发器）`llm`（网关 + test / anthropic / openai / openai_compatible 适配器 + 账本）`server`（骨架、OpenAPI、SSE 广播器、静态托管）`cli`（serve / doctor / demo）`samples`（示例世界交换文档）；`world` `channel` `timeline` 的实体与仓储 |
| 前端 | monorepo、`config` `api-client`（代码生成流水线）`ui`（令牌 + 基础组件）`web` 外壳（路由、视图状态、顶栏）、书房页（列表 + 示例开局）、`e2e` 骨架 |
| CI | 三道门禁全部建立（架构 / 单元 / 契约 + E2E），哪怕测试很少 |

**退出判据**：AC-CLI-01/02/03、AC-LLM-01/03/05/07、AC-STO-01/02/03/05、AC-SRV-01/04、AC-FE-SHELL-01/03、AC-FE-STUDY-01/02、AC-WLD-01、AC-CHN-01/09。

## M1 · 一幕闭环（编剧写法）

**目标**：给方向 → 三个 Agent 演出 → 总结三项 → 定稿；每幕花费可见；演出阶段失败回滚本 run，总结阶段失败保留演出并允许单独重生成（D-033）。

| 范围 | 内容 |
|---|---|
| 后端 | `rehearsal`（Direction、ActPlan、Run 状态机、Actor / Director / Narrator / Summary 端口与 LLM 实现、回滚、报价）`memory`（基础 hydrate：档案 + 已知设定 + 当前幕原文 + 上一幕蒸馏，纯函数）`channel`（append_event、受众快照、seq、visible_events）`timeline`（open_draft / commit / lineage）`llm`（路由基础、报价）`curation`（候选实体、default_layer）|
| 前端 | 舞台页：稿纸、席位托盘（换 Agent / 空席）、驱动席输入（两粒度、台词提示、报价按钮）、总结浮层（三栏 + 定稿）、顶栏累计花费；新故事向导 |

**退出判据**：AC-REH-01–04/06–09/12/13、AC-MEM-01/04/07、AC-CHN-02/03/04/07/08、AC-TLN-01/02、AC-CUR-01、AC-LLM-02/04/06、AC-FE-STAGE-01/02/03/06/08、AC-FE-STUDY-03、AC-FE-SHELL-02。
**演示脚本**：安装示例 → 开局 → 输入方向 → 看三个 Agent 轮流 → 总结 → 定稿 → 顶栏花费增加。

## M2 · 平行线与对照

**目标**：从任意幕开平行线；两条线各推几幕后横着比；差异逐幕清点；捡回设定；定正传；Agent 驱动席自动推进。

| 范围 | 内容 |
|---|---|
| 后端 | `timeline`（branch_from / redraft / set_canon / parallel_limit）`insight`（compare、decay）`curation`（pick、整理草稿）`rehearsal`（advance、DirectionAssistant、is_key_act 分层模型）`llm`（tier 路由完整）`cli bench` |
| 前端 | 平行线页（轨道图、折叠、命门印、节点弹层）、对照页、按钮报价 ×2、并行上限确认 |

**退出判据**：AC-TLN-03–07、AC-INS-03/04、AC-CUR-06、AC-REH-10/11、AC-CLI-05、AC-FE-LINES-01–03、AC-FE-COMPARE-01–04。

## M3 · 设定整理与提醒

**目标**：候选采纳 / 丢弃 / 上提；冲突"哪个作数"；世界页；事前事后提醒。

| 范围 | 内容 |
|---|---|
| 后端 | `curation`（adopt / discard / resolve / promote / revise / retract、结构冲突、可选语义冲突、Annotation）`insight`（pre / post 提醒）`world`（手写、修订链、knowledge）|
| 前端 | 总结浮层的候选与冲突小决策、世界页（列表、层标记、谁知道、上提 / 修订）、舞台事前提醒卡、线头 |

**退出判据**：AC-CUR-02–05/07/08、AC-INS-01/02、AC-WLD-02/03/05/06、AC-FE-STAGE-04、AC-FE-WORLD-01/02。

## M4 · 导出、导入与重开桌

**目标**：剧本与模组两种导出（JSON / Markdown / 打印 PDF）；加载模组为新世界并开桌；规则书导入；个人偏好。

| 范围 | 内容 |
|---|---|
| 后端 | `export`（两种投影、交换 schema、Markdown / HTML 渲染器）`import`（模组装载、规则书导入器、策略开关）`server`（preferences）`store`（`BlobStore` 本地实现、`media_*` 表、探测器）`media`（**只到上传、绑定、画像、可见性**；不含生成）`mediagen`（仅 `test` 适配器与目录骨架，让契约稳定）|
| 前端 | 导出页与预览 / 打印样式、导入页（模组 / 规则书审阅）、全局设置（主题、**头像上传**、货币）、刷新恢复、世界页"素材"页签（上传 / 挂载 / 设为画像；无"生成"按钮）、舞台 `ScenePlate` |

**退出判据**：AC-EXP-01–05、AC-IMP-01–05、AC-MED-01–05/09、AC-FE-EXPORT-01–03、AC-FE-IMPORT-01/02、AC-FE-SHELL-04、AC-FE-SETTINGS-03/04、AC-FE-MEDIA-01/03。
**为什么素材的存储层放这么早**：原型验收的"头像上传"本就在 M4，而它需要 `BlobStore`；同一套东西顺手覆盖画像与场景图。生成留到 M9。

## M5 · 子 channel 与角色视图

**目标**：私聊与幕前指令子 channel；降级摘要；按成员资格 hydration（完整蒸馏 / 独白 / 缓存）；作者 / 角色视图切换；人类席位出手。

| 范围 | 内容 |
|---|---|
| 后端 | `channel`（SubChannel 生命周期、降级摘要）`memory`（分段蒸馏、独白、预算装填、缓存）`rehearsal`（子 channel 串行阶段、人类回合、request 事件）`access`（as_seat 全面过滤）|
| 前端 | 舞台私下内嵌与舞台提示样式、开辟 / 关闭私聊、幕前指令、角色视图横幅与信息收窄、出手托盘 |

**退出判据**：AC-CHN-05/06、AC-MEM-02/03/05/06、AC-REH-03/05、AC-ACC-01/02、AC-FE-STAGE-05/07、AC-FE-VIEW-01–03、AC-FE-SETTINGS-02。
**这是 INV-1 / INV-2 / INV-10 的验证里程碑**：属性测试 V-1a、V-2a/b、V-10a 必须全绿。

## M6 · 诊断

**目标**：伏笔悬置、死设定、分歧衰减（多分岔点）、冲突汇总；关系图。

| 范围 | 内容 |
|---|---|
| 后端 | `insight`（suspension、dead facts、diagnostics 聚合）`world`（graph 派生 + 区间重叠）|
| 前端 | 诊断页（观测句 + 定位到来源幕）、世界页关系图与内嵌观测 |

**退出判据**：AC-INS-05/06/08、AC-WLD-04、AC-FE-INSIGHT-01/02、AC-FE-WORLD-03/04。

## M7 · 跑团写法（TRPG）

**目标**：矩阵切到 TRPG 即成立：幕前指令关死、旁白必开、裁定与桌外可用；玩家人格；桌外诊断。

| 范围 | 内容 |
|---|---|
| 后端 | `adjudication`（端口 + d20 缺省引擎）`rehearsal`（check_request、障碍式方向 → 旁白）`channel`（ooc / adjudication 子 channel）`insight`（OOC signals）|
| 前端 | 设置页跑团卡解灰、裁定结果呈现、桌外面板、玩家人格配置 |

**退出判据**：AC-ADJ-01–03、AC-REH-14、AC-INS-07、AC-CHN-01（TRPG 约束）、AC-FE-SETTINGS-01、INV-3 测试 V-3a/b。

## M8 · 游玩、分享与可跑层

**目标**：真人受邀入座、剧场界面、存档续玩；世界 fork；Foundry 导出；剧本导入；折叠。

| 范围 | 内容 |
|---|---|
| 后端 | `access`（Invite / guest session）`world`（fork）`export`（Foundry 渲染器）`import`（剧本导入器）`insight`（fold）|
| 前端 | 剧场页、空席邀请、书房分享入口、桌面壳（可选）|

**退出判据**：AC-ACC-03/04、AC-EXP-06、AC-IMP-06、AC-INS-09、AC-FE-THEATRE-01–04。

## M9 · 素材：画像、场景与配乐（生成）

**目标**：按世界画风从设定生成人物画像与场景图；给幕配乐 / 环境音；文生图 / 文生音提供方可配置、可实测、有报价、进同一本账；素材随模组导出 / 导入且出处随文件走。**可与 M6–M8 并行**：它不触及叙事不变式，只依赖 M4 的素材存储层。

| 范围 | 内容 |
|---|---|
| 后端 | `mediagen`（OpenAI Images / Stability / Replicate / ComfyUI / ElevenLabs 适配器、目录、路由、报价、账本）`media`（`StylePreset`、`PromptComposer`、`GenerationJob`、gc）`llm`（`media_prompt` 用途）`export` / `import`（`bundle` 格式、`include_media`、素材还原）`server`（生成任务、`/settings/media-routing`、提供方视图合并）`cli`（`media gc / check`、doctor 检查项）|
| 前端 | 素材页签的"生成…"与画风管理、人物抽屉"生成画像"、舞台"给这一幕配一张图 / 一段配乐"与 `SoundBar`、全局设置"用哪些模型"表二与媒体提供方、导出页 `include_media` 选项、"数据在哪"的清理按钮 |

**退出判据**：AC-MGN-01–06、AC-MED-06/07/08、AC-EXP-07、AC-IMP-07、AC-FE-MEDIA-02/04、AC-FE-SETTINGS-05；V-1e、V-4c、V-9c 在 CI。
**演示脚本**：世界页 → 素材 → 新建画风"水墨" → 人物抽屉"生成画像" → 从设定生成描述（0 次调用）→ 画 2 张 · 约 ¥ → 选一张设为画像 → 舞台席位卡出现 → 给当前幕配一张场景图 → 导出模组 bundle → 导入为新世界 → 画像与场景图都在、出处仍是"生成"。

## 里程碑之间的硬规则

1. 每个里程碑结束时 `03-verification-matrix.md` 的 CI 门禁全绿，且**演示脚本能被非作者按文档跑通**（PRD §13.4"可用"判据的预演）。
2. 任何里程碑都不允许引入违反 INV-1–INV-10 的临时实现"以后再改"——不变式测试从 M1 起就在 CI 里。
3. TRPG 侧的端口（`adjudication`、矩阵字段、`ooc` 种类、`player_persona`）在 M1 就要存在（哪怕实现是 stub），保证 INV-3 不被后补破坏。
