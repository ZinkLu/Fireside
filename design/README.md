# Fireside · 前后端全量功能模块设计

| | |
|---|---|
| **版本** | 持续维护的设计与实现说明；未完成的验收目标单独标识 |
| **更新日期** | 2026-10-16 |
| **性质** | 系统设计与现行契约基于 v1.3 逐步演进；v2.0 当前先评审创作端及必要后端调整，消费需求分开保留并后置，计划见 40/07。既有 P0 / P1 / P2 与 M0–M9 不等于新 R0–R5 |
| **输入** | [主 PRD v2.0](../docs/fireside_prd.md)（新目标）、[PRD v1.3 历史版](../docs/fireside-prd-v1.3.md)（旧章节依据）、`docs/adr/0001-分支模型.md`、`docs/fireside-prototype-v3.html`、`docs/prototypes/coverage.html` |
| **当前依据** | 初版从产品需求推导；现已结合当前 `backend/libs/`、`frontend/` 和后续设计决策同步。设计目标不等于实现完成，状态见 `40-delivery/06-implementation-audit.md` |

> 本目录与 `docs/`（PRD、ADR、原型）以及 `backend/`、`frontend/`（代码）**互不混放**。
> `docs/` 回答"要做什么、为什么"；`design/` 回答"拆成哪些模块、每个模块的边界与契约是什么、怎么验收"。

---

## 阅读顺序

评审本轮产品重构时，先读[主 PRD v2.0](../docs/fireside_prd.md)、[产品体验总纲](../docs/fireside-product-experience.md)与[重构评审方案](40-delivery/07-product-refactor-plan.md)。下面是理解现有系统的顺序：

1. **先读地基**：`00-foundation/01-scope.md` → `02-principles-and-invariants.md` → `03-domain-model.md` → `04-architecture.md`
2. **再读契约**：`30-contracts/`——前后端的接缝，任何一方实施前都要对齐
3. **按需读模块**：`10-backend/` 与 `20-frontend/` 各模块文档相互独立，可按实施顺序挑读
4. **实施与验收看**：`40-delivery/`——里程碑、验收标准、验证矩阵、决策记录

## 当前状态与阅读约定

当前后端以 `backend/CONVENTIONS.md` 的异步 ORM/IoC/YAML 约定为准；D-053、D-056、D-057 已取代相关早期技术方案。前端主题以 `08-story-themes.md` 为准。标为“目标”“待实现”“待建设”的条目保留验收要求，不表示已经提供；示意端口不应直接当作当前包 API 调用。可运行的检查见[验证矩阵](40-delivery/03-verification-matrix.md)，已知差距见[实现状态](40-delivery/06-implementation-audit.md)。

本地作品的 REST/DTO、权限与固定快照语义见[作品契约](30-contracts/05-publications.md)。

[PRD v2.0](../docs/fireside_prd.md)记录当前创作端范围与后置保留的消费需求；[体验总纲](../docs/fireside-product-experience.md)说明创作台、编辑与试演任务及后续消费界面分工；[40/07](40-delivery/07-product-refactor-plan.md)给出源码差距、契约演进、迁移与调整后的 R0–R5 顺序。R1–R2 验收作者闭环，R3 分批改善创作工具与作者交付，R4／R5 后置。本轮仅更新评审文档，现行 API、权限和数据库在对应批次中变更。

版本约定：本目录既有模块中未标版本的 `PRD §x.y`、附录和旧优先级均引用 [v1.3 历史版](../docs/fireside-prd-v1.3.md)。v2.0 使用新的章节与 AC-P2 编号，引用时显式标版本。旧需求未完成项不因归档自动删除，也不以此声称 v2.0 目标已经实现。

[创作流程与 Agent 交互](../docs/fireside-workflow-redesign.md)细化种子、模组开局、人物演绎配置、独立试演、暂停与调用记录。

配套的[Wiki 与创作助手](../docs/fireside-wiki-workspace-redesign.md)补充基础、模组、本局的编辑范围，原位写作、上下文助手与跨世界搜索关联，同样处于待评审状态。

## 文档地图

```
design/
├── README.md                          ← 本文件：索引、约定
├── 00-foundation/                     ← 地基（所有模块文档共同遵守）
│   ├── 01-scope.md                    范围、目标、非目标、PRD 功能 → 模块 → 里程碑 全景映射
│   ├── 02-principles-and-invariants.md 模块拆分原则；10 条系统不变式及其执行与验证方式
│   ├── 03-domain-model.md             限界上下文、实体与字段、状态机、关键算法（生效设定 / 可见事件 / 血统）
│   ├── 04-architecture.md             总体架构、分层、包依赖图、运行时视图、关键流程序列图、扩展点
│   ├── 05-cross-cutting.md            ID / 时间 / 金额 / 错误 / 领域事件 / 配置与密钥 / 并发 / 缓存 / 日志
│   ├── 06-glossary.md                 术语三栏表：用户可见词 ↔ 内部术语 ↔ 代码标识符；界面禁用词
│   └── 07-overview-diagrams.md        总览图：实体关系（资产与结构 / 支撑）、功能关系、全知与个人视角
├── 10-backend/                        ← 后端（Python uv workspace，23 个包）
│   ├── 00-monorepo.md                 workspace 布局、包模板、依赖规则的机械校验、工具链
│   ├── 01-kernel.md   02-llm.md   03-world.md   04-timeline.md   05-channel.md
│   ├── 06-memory.md   07-rehearsal.md   08-curation.md   09-insight.md
│   ├── 10-export.md   11-import.md   12-adjudication.md   13-access.md
│   ├── 14-store.md    15-server.md  16-cli-and-samples.md
│   ├── 17-testing.md                  后端测试策略与地基验证台（bench）
│   ├── 18-mediagen.md                 生成媒体网关：图像 / 音频提供方适配、路由、账本、报价
│   ├── 19-media.md                    素材库：存储、绑定、画风与生成作业
│   ├── 20-agents.md                   Agent 模板、档案、工具与调用记录
│   ├── 21-authoring.md                世界创作会话、提案与联网检索
│   └── 22-tool-layer.md               统一工具层：工具宿主、两种传输与引擎适配器（D-069）
├── 20-frontend/                       ← 前端（TypeScript pnpm workspace）
│   ├── 00-monorepo.md                 workspace 布局、包清单、分层与边界校验、代码生成流水线
│   ├── 01-architecture.md             应用分层（FSD）、状态与数据流、路由
│   ├── 02-api-client-and-realtime.md  当前客户端、实时连接与待补的契约生成
│   ├── 03-domain-and-terminology.md   前端领域类型、术语包装、纯函数（轨道图布局等）
│   ├── 04-ui-design-system.md         设计系统包：令牌、组件清单、主题、排版
│   ├── 05-screens.md                  全部界面对象的模块设计（首页 / 舞台 / 故事线 / 对比 / 世界 / 故事诊断 / 导出与发布 / 设置 / 导入 / 剧场）
│   ├── 06-view-mode.md                作者视图 / 角色视图：前端如何配合服务端保证可见性
│   ├── 07-testing.md                  前端测试策略（含禁用词校验）
│   ├── 08-story-themes.md             独立主题系统、故事配色生成、数据库模板与微调流程
│   ├── 08-wiki-and-events.md          Wiki 与事件阅读的数据边界
│   ├── 09-ui-audit.md                 可重复执行的界面检查与验收边界
│   ├── 10-event-graph.md              事件图谱 Schema、探索算法、主题颜色与动效
│   ├── 10-world-authoring.md          世界构建、小说导入、提案审阅与创作助手
│   ├── 11-information-architecture.md 信息架构：功能模块的位置、分组与命名规则（模块登记表）
│   ├── 12-story-shell-and-stage.md     剧本侧栏、故事主题过渡与舞台重设计（D-068）
│   └── 13-frontend-audit.md            前端设计与交互审计、问题优先级与修复验收（2026-10-15）
├── 30-contracts/                      ← 前后端契约（契约先行）
│   ├── 01-rest-api.md                 REST 资源与端点全表
│   ├── 02-realtime.md                 实时连接（WebSocket）契约
│   ├── 03-exchange-schema.md          可交换层 JSON（模组 / 剧本）schema 与往返规则
│   ├── 04-errors.md                   错误码
│   └── 05-publications.md             本地作品、固定公开阅读、版本撤回与独立取用
└── 40-delivery/                       ← 交付
    ├── 01-milestones.md               M0–M9 里程碑：范围、退出判据、验证方式
    ├── 02-acceptance-criteria.md      按模块编号的验收标准（Given / When / Then）
    ├── 03-verification-matrix.md      不变式 × 验证手段；验收项 × 测试类型；本地门禁
    ├── 04-decisions.md                本设计的决策记录（D-xxx），含被否决的备选
    ├── 05-open-questions.md           待决问题、缺省假设与当前状态
    ├── 06-implementation-audit.md     当前实现差距与已知问题
    └── 07-product-refactor-plan.md    PRD v2.0 重构评审：前后端差距、契约、迁移与阶段
```

## 约定

| 约定 | 说明 |
|---|---|
| **语言** | 文档正文中文；代码标识符、包名、端点、字段名用英文 |
| **编号** | 不变式 `INV-n`；设计决策 `D-nnn`；验收标准 `AC-<模块>-nn`；待决 `Q-nnn`；既有里程碑 `M0`–`M9`；v2.0 重构阶段 `R0`–`R5` 与产品验收 `AC-P2-nn` |
| **图** | Mermaid（GitHub 可直接渲染） |
| **接口写法** | 后端端口用 Python `Protocol` 片段，前端用 TypeScript 类型片段。它们是**签名约定**，不是可直接粘贴的实现 |
| **必须 / 应当 / 可以** | RFC 2119 语义。"必须"违反即不通过验收 |
| **模块文档结构** | 每篇模块文档固定七节：职责与边界 → 领域模型 → 端口（依赖什么 / 提供什么）→ 内部结构与算法 → 关键流程 → 失败与边界情况 → 验收与测试。便于评审时横向比对 |
| **PRD 引用** | 新引用写明 `PRD v2.0 §x.y`；旧的裸 `PRD §x.y` 指向归档 v1.3；ADR 引用写作 `ADR-0001` |

## 本设计要回答的三个问题

1. **可实施**：每个模块有清楚的职责边界、领域模型、对外端口与内部算法；包依赖是单向且可被工具机械校验的；接口契约在实施前已定。
2. **可验收**：每个模块、每个里程碑都有编号的验收标准，用 Given / When / Then 写成可判定的语句。
3. **可验证**：PRD v1.3 附录 C 的不变式映射见 `40-delivery/03-verification-matrix.md`；v2.0 新产品边界的验证建议见 `40-delivery/07-product-refactor-plan.md`，实施时纳入正式验证矩阵。

- [世界观构建与创作助手](20-frontend/10-world-authoring.md)：空白世界、小说导入、词条 AI 编辑与全局对话。
- [信息架构](20-frontend/11-information-architecture.md)：书房与剧本侧栏、世界页与设置的模块地图，配置文案的命名规则与守护测试（D-063）。
- [剧本外壳与舞台](20-frontend/12-story-shell-and-stage.md)：剧本侧栏与品牌位变形、故事主题的全局渐变、舞台的幕栏 / 单幕稿纸 / 创作坞 / 人物面板、浮层提示规则（D-068）。
- [前端设计与交互审计](20-frontend/13-frontend-audit.md)：基于 Anthropic frontend-design 的当前代码与浏览器审查，包含草稿保护、响应布局、表单语义及后续验收；五项均已实施（FE-A01–A05）。
- [Authoring 后端](10-backend/21-authoring.md)：提案审阅、持久会话、权限与联网检索。
- [统一工具层](10-backend/22-tool-layer.md)：工具只定义一次、只经一个工具宿主执行，五个运行引擎以同一机制接入；跨引擎一致性验收（D-069）。

## 当前状态与历史边界

[40/06](40-delivery/06-implementation-audit.md)维护已实现能力，[40/03](40-delivery/03-verification-matrix.md)维护可运行检查，[40/07](40-delivery/07-product-refactor-plan.md)维护本轮重构差距与建议。已完成要求保留为回归标准。逐批实验和本机会话材料不属于设计文档；可复用结论整理为边界、测试或待办。
