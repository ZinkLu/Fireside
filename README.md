# Fireside

*Take your seat, let the story simmer.*

> 我们卖的不是"生成选项"，是替创作者承担分支的下游代价。

产品需求见 [docs/fireside_prd.md](docs/fireside_prd.md)，最新模块化产品原型见 [docs/prototypes/index.html](docs/prototypes/index.html)，页面与流程说明见 [docs/prototypes/README.md](docs/prototypes/README.md)。原型 v3 保留在 [docs/fireside-prototype-v3.html](docs/fireside-prototype-v3.html)。

## 按设计文档的完整实现

`design/`（v1.0 设计文档集）的完整实现：后端 19 个包在 [`backend/libs/`](backend/README.md)
（运行方式、日志与配置约定见 [backend/README.md](backend/README.md)，实现约定见 [backend/CONVENTIONS.md](backend/CONVENTIONS.md)）；
前端 `frontend/packages/{api-client,domain,theme,ui,web}` 已实现对应的中文创作工作空间：

- **书房**：世界与剧本书架、搜索、最近创作、示例安装，以及选世界 → 选写法 → 邀请角色的新故事向导。
- **创作**：席位与稿纸舞台、推演/总结/定稿、历史幕回看、可视平行线、故事对照、诊断与角色剧场。
- **世界**：人物和事物档案、常识与秘密设定、关系图谱、事件图谱与列表阅读、素材预览和绑定、画风与图声生成。
- **管理**：创作助手、剧本设置、服务与模型配置、用量、导入审阅、导出预览与下载。
- **界面**：暖白纸面与苔绿强调；浅色/深色/跟随系统、响应式导航、键盘页签、模态焦点管理、加载与失败反馈。页面按路由加载。
- **故事主题**：新故事自动生成配色与背景；在剧本设置中预览和微调浅/深色主题、背景、字体、密度与圆角，并保存为工作空间共享模板。主题规格与快照保存在数据库，设计与接口见 [故事主题系统](design/20-frontend/08-story-themes.md)。

前端运行 `cd frontend && pnpm dev`，检查 `pnpm typecheck && pnpm lint && pnpm build`。
事件图谱设计与接口见 [事件图谱](design/20-frontend/10-event-graph.md)。图谱按故事线与角色权限派生，支持逐层探索、场次筛选和主题配色。

舞台选择的回归测试：`node --test frontend/packages/web/src/widgets/stage/stageSelection.test.mjs`（仓库根目录运行）。

## 世界观构建与创作助手

书房可直接新建空白世界；世界页的「构建」支持 AI 起草、小说/世界资料导入、资料查询与关系补全。词条编辑器与基础 Wiki 支持选中文字生成关联词条。

全局「创作助手」（`/assistant`，`Cmd/Ctrl + Shift + K`）直接打开独立对话页，按世界保存会话；词条编辑中的就地辅助保留侧边对话。剧本内「角色配置」单独管理主持与玩家角色。查询模式只读；修改先生成可审阅提案，支持修改内容、逐项采纳、拒绝、继续调整和刷新恢复。采纳时校验世界与提案版本。所有变更写入 Base Wiki。

小说导入复用分块任务，保存章节/原文出处，可重试中断或失败段落。联网补充默认使用 Wikipedia 百科检索；`authoring.web_search.provider=brave` 与 `FIRESIDE_PROVIDER_BRAVE_KEY` 可启用全网检索。联网开关开启后只发送单独填写的搜索词。图像和声音继续使用现有素材生成服务。

产品流程见 [世界观构建设计](design/20-frontend/10-world-authoring.md)，接口和配置见 [Authoring 后端](design/10-backend/21-authoring.md)。`FIRESIDE_MODEL=test` 可离线检查完整交互，但生成内容为测试示例；正式创作需在设置中配置文字模型。

下文"仓库结构"描述的是旧 MVP（`backend/packages/`，已不在 workspace 中）。

## 仓库结构（旧 MVP）

Monorepo，前后端各自是一个独立 workspace：

按**业务域**拆包（对应 PRD 附录 C 的概念模型），每个域自己持有它的模型与 Protocol，
MVP 实现（建在 `fireside-store` 上的仓储 + pydantic-ai agent）与协议放在同一个包里：

```
Fireside/
├── backend/                  # Python (uv workspace)
│   └── packages/
│       ├── fireside-store      # 存储底座：按 id 存取模型的集合；内存 / SQLite（ADR-0003）
│       ├── fireside-world      # 世界域：World / 角色档案 / Fact / Wikipedia（设定库）
│       ├── fireside-channel    # Channel 域：公屏 / 席位 / 子 channel / 权限矩阵 / Event / hydration
│       ├── fireside-rehearsal  # 推演域：幕内分段的推演循环 / 角色、导演、旁白、裁定、总结 agent（ADR-0002）
│       ├── fireside-timeline   # 版本线域：幕 = commit、分支 = ref（ADR-0001）
│       ├── fireside-export     # 导出域：模组与剧本；JSON / Markdown / 打印版 HTML
│       ├── fireside-diagnosis  # 诊断域：死设定 / 伏笔悬置 / 事前提醒 / 桌外 / 两条线的对照
│       └── fireside-server     # FastAPI 入口，路由按上述域划分；示例世界
├── frontend/                 # TypeScript (pnpm workspace)
│   └── packages/
│       ├── ui                # 共享组件库
│       └── web               # Vite + React 主应用；src/domain/ 与后端各域一一对应
└── docs/                     # PRD 与原型
```

域间依赖是单向的：`store ← world ← channel ← rehearsal`；`timeline` 只依赖 `world`
（跨域引用一律用 id）；`export` 与 `diagnosis` 读 `world` / `channel` / `timeline` / `rehearsal`；`server` 依赖全部。
架构决策记录在 [docs/adr/](docs/adr/)。

## 快速开始（当前实现）

分别启动后端与前端：

```bash
cd backend
uv sync
FIRESIDE_MODEL=test uv run fireside serve --port 8000
```

```bash
cd frontend
pnpm install
pnpm dev                       # :5173，/api 代理到 :8000
```

在书房点击示例世界「灰港」即可开始，或通过新故事向导建立自己的世界。离线 `test` 模型用于体验完整流程，输出为占位文本；连接真实服务后可生成正式内容。服务、模型和个人偏好可在界面中配置。

数据与配置位置由 `FIRESIDE_HOME` 控制，完整约定见 [后端运行说明](backend/README.md)。邀请入口为 `/join/:token`，访客身份按标签页保存，并锁定受邀席位。

检查：

```bash
cd frontend
pnpm typecheck && pnpm lint && pnpm build
```

旧 MVP 的历史实现说明如下。

## MVP 已有的链路

- **推演（幕内分段，ADR-0002）**：给方向 → 导演助手给每个角色下私下提示（也可亲笔写）→ 旁白开场 →
  角色轮流演出 → 总结。草稿里可以再推一段公屏、开一段私下场景（结束时公屏只留一句降级摘要）、
  亲笔插一句旁白。一段中途失败只回滚这一段；每幕显示模型用量（§13.3）。
- **可见性由构造保证**：每个角色的 context 只有档案、众所周知的世界设定和它亲历的经过；
  私下场景只有成员看得见，导演提示只有收令者看得见。界面的角色视图用的是同一个投影。
- **人与 Agent 席位等价**：席位可随时切成"人"，轮到时推演停下来等人写这一轮。
- **总结的裁决**：设定候选（收 / 不收）、与既有设定的矛盾（新的作数 / 旧的作数）、
  "不再成立"的设定（终止只在这条线上生效）。
- **平行线**：从任意已定稿的幕开线、设为正传；每条线有自己的草稿；
  把别的线上的设定带过来，或"收进世界"（上提后所有线生效）。
- **诊断与对照**：从未产生后果的世界设定、埋下之后再没被用到的设定、同场提醒、桌外记录；
  两条线分岔后每一幕的差异项、最新一幕的设定差异、人物的不同结局。
- **跑团模式**：驱动席给障碍，经旁白交给玩家；玩家人格可选；尝试由系统掷骰判定（过程不公开、结果公开）；
  桌外发言单独记录。
- **导出**：剧本（这条线）与模组（这个世界），JSON / Markdown / 打印版（浏览器存成 PDF）；
  仅作者可见的设定在模组里落在 GM notes。

尚未实现：记忆蒸馏（长线的 context 压缩）、属性图（Graph）可视化与区间重叠校验、平行线树的可视化、
并行推进两条线、导入器、折叠、Foundry VTT 导出、本地模型的一键接入。

## 架构不变式（来自 PRD 附录 C）

1. **可见性由构造保证**，不由模型遵守指令保证 —— 不该知道的，不进 context
2. **实例无状态**，记忆归角色、可见性归 channel —— 回滚天然正确
3. **模式是配置，不是代码分叉** —— 一张 channel 拓扑 + 一张权限矩阵
4. **只有 fact 和 event 两类** —— 模组是 fact，剧本是 fact + event
5. **归属看出处，不看语义** —— 驱动席写下的是 fact，角色行动产生的是 event
