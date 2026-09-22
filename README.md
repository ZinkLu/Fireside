# Fireside

*Take your seat, let the story simmer.*

> 我们卖的不是"生成选项"，是替创作者承担分支的下游代价。

产品需求见 [docs/fireside_prd.md](docs/fireside_prd.md)，界面原型见 [docs/fireside-prototype-v3.html](docs/fireside-prototype-v3.html)。

## 仓库结构

Monorepo，前后端各自是一个独立 workspace：

按**业务域**拆包（对应 PRD 附录 C 的概念模型），每个域自己持有它的模型与 Protocol；
当前阶段只有设计（model + `typing.Protocol`），没有实现：

```
fireside-table/
├── backend/                  # Python (uv workspace)
│   └── packages/
│       ├── fireside-world      # 世界域：World / 角色档案 / Fact / Wikipedia（设定库）
│       ├── fireside-channel    # Channel 域：公屏 / 席位 / 子 channel / 权限矩阵 / Event / hydration
│       ├── fireside-rehearsal  # 推演域：幕 / 总结三项 / 角色与总结 agent 接口 / 推演循环
│       ├── fireside-timeline   # 版本线域：幕 = commit、分支 = ref（ADR-0001）
│       ├── fireside-export     # 导出域：模组（世界层 fact）与剧本（分支 lineage 上的 fact + event）
│       └── fireside-server     # FastAPI 入口骨架，路由按上述域划分
├── frontend/                 # TypeScript (pnpm workspace)
│   └── packages/
│       ├── ui                # 共享组件库
│       └── web               # Vite + React 主应用；src/domain/ 与后端各域一一对应
└── docs/                     # PRD 与原型
```

域间依赖是单向的：`world ← channel ← rehearsal`；`timeline` 只依赖 `world`
（跨域引用一律用 id）；`export` 依赖 `world` + `channel`；`server` 依赖全部。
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
uv run uvicorn fireside_server.app:app --reload   # 启动 API（:8000）
```

启动时自动植入示例世界「雾川镇」（三个角色 + 四条设定），打开界面即可推第一幕。
MVP 阶段数据在内存里，重启即失。

### 前端

```bash
cd frontend
pnpm install
pnpm dev                      # 启动 web（:5173，/api 代理到 :8000）
```

界面右上角可选模型（按已配置的 key 标注可用性，也可自填任意
`provider:model` 标识）与每幕轮数。

## 架构不变式（来自 PRD 附录 C）

1. **可见性由构造保证**，不由模型遵守指令保证 —— 不该知道的，不进 context
2. **实例无状态**，记忆归角色、可见性归 channel —— 回滚天然正确
3. **模式是配置，不是代码分叉** —— 一张 channel 拓扑 + 一张权限矩阵
4. **只有 fact 和 event 两类** —— 模组是 fact，剧本是 fact + event
5. **归属看出处，不看语义** —— 驱动席写下的是 fact，角色行动产生的是 event
