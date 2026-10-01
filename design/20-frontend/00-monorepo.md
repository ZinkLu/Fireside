# 00 · 前端 monorepo

## 1. 布局

```
frontend/
├── package.json              # 根脚本：dev / build / test / lint / typecheck / gen:api / e2e
├── pnpm-workspace.yaml       # packages/*
├── pnpm-lock.yaml
└── packages/
    ├── config/               # @fireside/config：tsconfig 基底、eslint（boundaries、禁用词插件）、prettier、vitest 预设
    ├── api-client/           # @fireside/api-client：由 OpenAPI 生成的类型与 fetch 客户端 + SSE 订阅器 + 错误类型
    ├── domain/               # @fireside/domain：视图模型类型、术语表（i18n 键）、纯函数（轨道图布局、lineage 工具、货币格式）
    ├── ui/                   # @fireside/ui：设计令牌、基础组件、稿纸排版、主题；无业务
    ├── web/                  # @fireside/web：Vite + React 应用（FSD 分层）
    ├── e2e/                  # @fireside/e2e：Playwright 用例与夹具（启动后端 test 模型）
    └── desktop/              # @fireside/desktop（P2）：Tauri 壳，加载 web 构建
```

## 2. 包职责与依赖

| 包 | 职责 | 可依赖 | 禁止 |
|---|---|---|---|
| `config` | 共享工具配置 | — | — |
| `api-client` | 契约的 TS 形态；`createClient({baseUrl, token?, asSeat?})`；`subscribe(channelId, {asSeat}, handlers)`；`upload(path, file, fields)`；`blob(path)`（带鉴权取二进制，供 object URL）；`ApiError` | `config` | 任何 React |
| `domain` | 与后端字段一致的视图类型再导出；`terms` 术语键；`layoutTrackGraph(timeline)`；`formatMoney(usdMicros, prefs)`；`canSee(viewMode, capability)` | `api-client` | React、DOM |
| `ui` | 令牌（颜色 / 字体 / 间距 / 纸与桌两层材质）、组件（Button、Toggle、Dialog、Drawer、Toast、Tabs、Field、Textarea、Badge、Popover、Banner、Table、Skeleton）、稿纸排版组件（Narration、Speech、StageCue、Annotation）、图标 | `config` | `api-client`、业务类型 |
| `web` | 页面、特性、状态、路由、i18n 资源 | `domain` `ui` `api-client` | — |
| `e2e` | 端到端 | `web`（仅启动） | — |

依赖方向用 `eslint-plugin-boundaries` 校验（包级 + `web` 内 FSD 层级）。

## 3. `web` 内部分层（FSD）

```
web/src/
├── app/            # 入口、Providers（Query、Router、Theme、ViewMode）、全局布局外壳、i18n 初始化
├── pages/          # 路由级组合：study, stage, lines, compare, world, insights, export, settings, import, theatre, global-settings
├── widgets/        # 跨特性组合块：TopBar（累计花费 / 视图状态）、SeatTray、DriverTray、ScriptPaper、TrackGraph、SummaryOverlay、MediaLibrary、ScenePlate、SoundBar
├── features/       # 单一用户意图：run-act, commit-act, take-seat, decide-candidate, resolve-conflict, pick-fact, promote-fact,
│                   #   create-branch, redraft, set-canon, compare-branches, open-private, close-private, human-turn,
│                   #   export-projection, load-module, import-rulebook, switch-view, manage-keys,
│                   #   upload-media, generate-media, bind-media, set-portrait, manage-style-presets, ...
├── entities/       # 领域实体的 UI 表示与查询钩子：act, branch, channel, seat, event, fact, candidate, conflict, reminder, usage, world, entity, media, generation, stylePreset
└── shared/         # api（客户端实例、查询键工厂）、lib（hooks、formatters）、i18n（资源与禁用词例外注释）、config
```

规则：`app → pages → widgets → features → entities → shared`，只能向下 import；同层禁止互相 import（features 之间通过 entities 的查询或 URL 协作）。

## 4. 代码生成流水线

```
backend: uv run fireside openapi export > openapi.json
frontend: pnpm gen:api   →  openapi-typescript → packages/api-client/src/generated/schema.d.ts
                         →  自写薄封装 client.ts（fetch + problem+json → ApiError）
CI: 重新生成后 git diff --exit-code packages/api-client/src/generated  （漂移即失败）
```

## 5. 工具链

| 工具 | 用途 |
|---|---|
| Vite | 开发服务器（`/api` 代理到 `:8000`）与构建 |
| TypeScript strict | |
| ESLint（boundaries、react-hooks、自写 `no-forbidden-terms`） | 门禁 1 |
| Vitest + Testing Library | 单元 / 组件 |
| fast-check | 属性测试（轨道图布局、lineage 工具）|
| Playwright | 端到端 |
| Storybook（可选） | `ui` 组件目录与视觉方向比对 |
| i18next | 文案资源（zh-CN 首发）|

## 6. 构建与分发

`pnpm build` 产出 `packages/web/dist/`；发布流水线复制进后端 `fireside-server` 静态目录。开发时前后端分开跑，`VITE_API_BASE` 指向本机后端。

## 7. 禁用词校验

`@fireside/config` 提供 eslint 规则 `no-forbidden-terms`：扫描 `web/src/shared/i18n/**/*.json` 与 JSX 字面量，词表来自 `design/00-foundation/06-glossary.md §7` 的同步副本 `packages/config/forbidden-terms.json`；例外以 `// glossary-exception: <理由>` 标注并在评审中确认（AC-FE-SHELL-03）。
