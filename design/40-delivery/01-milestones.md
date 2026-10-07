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

M0–M9 是产品范围与退出判据，不是待办清单；下文保留已完成能力的原始切片与验收要求，不能从某个模块存在就推断整项已验收。当前主要后端模块与页面均已存在，具体实现及证据见[实现状态](06-implementation-audit.md)。

**2026-10-07 收尾口径**：本轮实现和实验已收束，不再自动追加模型调用。尚未验收的是动作/道具连续性与长程角色表现、总结/召回/独白的内容保真、中文配音人工听感；工程回归通过不替代这些质量结论。公开发行、远端 CI 和 Foundry 的范围分别保留，不据下列原始里程碑恢复为本轮任务。

- M0：前端已嵌入 wheel，独立安装后的 CLI 单命令启动与子路由刷新通过；API 类型/类型化客户端生成、契约漂移门禁、CI 工作流与浏览器脚本已建立，远端 CI 未运行、发行包未发布。源码开发仍使用后端与 Vite 两个进程；现有前端为 api-client/domain/theme/ui/web 五包，`config`、`e2e` 是原规划的职责划分。
- M1–M6：费用归因、自动推进与 hydration 预算、SSE 回滚/终态和长篇界面已实现并有本地回归；5000 事件、5000 事实完整 hydrate 与 200 幕 5 分支规模已有实测，限制见[实现状态](06-implementation-audit.md)。
- M4：JSON/Markdown/HTML、bundle 与浏览器打印已有；PDF 可选依赖、解析与条件装配已完成，真实 pypdf 提取和 WeasyPrint 导出后再次解析通过；WeasyPrint 仍需本机 Pango 与字体。
- M7–M9：TRPG、邀请/剧场与媒体网关已有实现；本地权限、剧场记忆分页及角色可见性已有验证，OpenRouter 指定模型的真实文生图与费用链路通过。OpenRouter Kokoro中文语音的真实生成、存储、费用估算与浏览器完整播放已通过；账单补查暂不可用，听感未作人工验收；Foundry 集成与客户端验收不纳入本轮目标。
- 真实文本：最新无费用上限批次已完成foundation两线各12幕和hydration A/B各12幕，共45个独立幕、360回合、2469次HTTP；1503条账本与报告/终态库一致，4次输出修复成功、无失败，本批峰值费率估算¥18.816075。分线到终幕仍有实质差异，但A/B均出现动作重演与口吻趋同；A另定位一条自述在蒸馏缓存阶段缺失。完整原文B不能消除连续性问题，最高输入加输出额度已占测试窗口92.02%。这次是完整流程与原文评估完成，不是长程质量全部通过；以前12/10、12/2和用户中止的12/3样本继续独立保留。
- 追加修复：已落地演员台词中动作参数串漏的窄范围校验，沿用一次输出修复，保留正常代码/引文和人类输入；最新45幕中已有实际输出修复成功，不能据此认定所有异常都可自动修好。总结双字段占位及非空文本明确截断的后续修复与证据见[实施记录](06-implementation-audit.md)。
- 音频元数据：生成音频缺少时长时已接入本地探测并持久化，同时修复MP3可变码率/拼接流的时长估算；216项定向回归及旧真实MP3离线回放通过，重启后时长保持。结果为编码帧时长，探测失败可保持空值，不新增生成费用；中文听感仍待人工验收。
- 连续性输入：演员上下文已保留事件类型与公开/私下场合，记忆提示与缓存版本同步；两批去重195项回归及agents/memory独立安装验证通过。A12导演实际输入已证实含完整前幕动作仍发生回退，因此模型连续性问题继续保留，不能用输入契约修复替代真实效果复测。
- 长程对照输入：B组原文按幕分块，保留场合与导演署名，独白标为本人私下；最终文本与token观测一致。19项回归及CLI独立安装验证通过；最新真实B组晚期16个首次演员请求均保留抽核的7项早期事件，但仍出现重复离场。原文可用性与输出忠实性分别记录。
- 总结来源：逐事件补齐作者身份、场合与受众，修正仅抽取当众言行的提示限制；同名/离场人物及私聊来源经HTTP总结到事实物化验证。149项严格回归零警告，agents/rehearsal独立安装通过；旧16条歧义候选经两份独立机器审阅，建议10条修正、1条可原样收录、5条仍交作者判断，原始标签未改，真实抽取准确率未验收。
- 后续防护：总结精确双字段占位触发一次输出修复；纯文本明确`finish_reason=length`在原输出上限内修复一次，失败不污染派生缓存，缓存版本追加`complete-text-v1`。324项受影响严格回归、类型/lint/格式和agents/llm/memory更新后的24包524文件独立安装验证通过。随后修正固定参与名单的“在场”误标及蒸馏篇幅提示，最新340项严格回归与更新后的24包524文件独立安装通过。上述45幕使用修复前的冻结包，真实定点结果另记于实施记录，不混作修复后长程通过。
- 受限真实复测（历史）：foundation完成3幕，第4幕第173次请求因用量回执校验停止；新增估算¥0.897058、未知预留¥2.101952与104条账本已核对。用户随后取消费用/usage限制，现已完成上述新独立45幕批次；bench的None预算支持经10项回归与独立安装验证。旧限额和异常回执不作为当前授权或欠费结论。
- 正式长程回归补强：修正旧`memory_*`用途导致的空断言，增加A组实际派生调用正控，检查foundation调用归因及B组零派生调用；8项离线回归通过，无新增真实调用。压缩与蒸馏共用`distill`的统计口径已澄清。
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
| 后端 | `timeline`（branch_from / redraft / set_canon / parallel_limit）`insight`（compare、decay）`curation`（pick、整理草稿）`rehearsal`（advance、DirectionAssistant、命门幕模型覆盖）`llm`（按 D-057 使用 Agent 模板/档案及三个缺省模型槽位；原 tier 路由方案已被取代）`cli bench` |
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

这是原始产品范围。邀请、剧场等已有实现；Foundry 集成及客户端验收已移出本轮范围，不作为本轮未完成项。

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
