# Fireside

*Take your seat, let the story simmer.*

> 我们卖的不是"生成选项"，是替创作者承担分支的下游代价。

产品需求见 [docs/fireside_prd.md](docs/fireside_prd.md)，最新模块化产品原型见 [docs/prototypes/index.html](docs/prototypes/index.html)，页面与流程说明见 [docs/prototypes/README.md](docs/prototypes/README.md)。原型 v3 保留在 [docs/fireside-prototype-v3.html](docs/fireside-prototype-v3.html)。

## 按设计文档的完整实现

`design/`（v1.0 设计文档集）的完整实现：后端 19 个包在 [`backend/libs/`](backend/README.md)
（运行方式、日志与配置约定见 [backend/README.md](backend/README.md)，实现约定见 [backend/CONVENTIONS.md](backend/CONVENTIONS.md)）；
前端 `frontend/packages/{api-client,domain,ui,web}`（无样式的基础功能模块）。下文"仓库结构"描述的是旧 MVP（`backend/packages/`，已不在 workspace 中）。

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

## 快速开始

需要至少一个模型的 API key（成本落在你自己的 key 上，PRD §13.3）：

```bash
export ANTHROPIC_API_KEY=sk-ant-...   # 或 OPENAI_API_KEY
```

### 后端

```bash
cd backend
uv sync                       # 安装全部 workspace 包（editable）
uv run pytest                 # 跑测试（离线，走 pydantic-ai 的 test 模型）
uv run ruff check             # lint
uv run uvicorn fireside_server.app:create_app --factory --reload   # 启动 API（:8000）
```

启动时若库为空则植入示例世界「雾川镇」：三个人物、六条设定（其中一条仅作者可见），
一部编剧模式的剧本和一部跑团模式的牌局，打开界面即可推第一幕。

数据存在 `backend/.data/fireside.db`（SQLite，重启不丢）；`FIRESIDE_DB` 可改路径，
设为 `:memory:` 则只在内存里。

没有 key 也能把界面流程走一遍：`FIRESIDE_MODEL=test uv run uvicorn ...`，
或在界面的模型选择里自填 `test`（pydantic-ai 的离线测试模型，输出是占位文本）。

> 如果 `uv run pytest` 报 `Failed to spawn: pytest`，是 `.venv` 在目录改名前建的、
> 脚本 shebang 指向旧路径：`rm -rf .venv && uv sync` 即可。

### 前端

```bash
cd frontend
pnpm install
pnpm dev                      # 启动 web（:5173，/api 代理到 :8000）
```

界面右上角可选剧本、视角（作者 / 某个角色）、模型（按已配置的 key 标注可用性，也可自填任意
`provider:model` 标识）与每幕轮数；"世界与剧本"里可以新建世界、编辑人物、开新剧本。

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
