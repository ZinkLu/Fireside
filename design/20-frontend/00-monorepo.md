# 00 · 前端 monorepo

## 1. 当前布局

```text
frontend/
├── package.json              # dev / build / typecheck / lint / test / test:e2e / gen:api / check:api
├── eslint.config.js          # TypeScript、React、统一控件约束
├── openapi.json              # 后端运行时 OpenAPI 导出；生成 TS 类型的输入
├── scripts/generate-api.mjs  # 生成与核对 api-client/src/generated.ts
├── playwright.config.ts     # 桌面/移动 Chromium 回归，产物放系统临时目录
├── e2e/                     # 公开 API 夹具与四个浏览器 spec
├── pnpm-workspace.yaml       # packages/*
├── pnpm-lock.yaml
└── packages/
    ├── api-client/           # @fireside/api-client：生成类型/typed client、兼容 DTO、fetch、实时连接
    ├── domain/               # @fireside/domain：术语、金额、血统、事件合并、轨道布局、能力表
    ├── theme/                # @fireside/theme：ThemeSpec、主题渲染器、生成的 CSS 回退令牌
    ├── ui/                   # @fireside/ui：展示组件、自绘控件与样式
    └── web/                  # package 名为 web：Vite + React 应用
```

端到端测试直接位于 `frontend/e2e/`，不要求独立 workspace 包。当前没有 `config` 或 `desktop` 包；共享配置仍在根目录，桌面壳属于后续产品范围，旧目录草图不作为必须补建的包清单。

## 2. 包职责与边界

| 包 | 当前职责 | 边界 |
|---|---|---|
| `api-client` | `createClient`、生成类型与 `typed` 客户端、兼容 DTO、实时连接（WebSocket）、错误、任务轮询 | 无 React；生成客户端按路径约束类型，旧泛型调用仍由调用方指定 DTO |
| `domain` | 类型再导出、`terms`、`canSee`、`layoutTrackGraph`、lineage、screen、money、text 纯函数 | 无 React、DOM、网络 IO |
| `theme` | 校验主题规格、计算语义变量、应用/恢复局部主题、生成回退 CSS | 无 React、路由、Query 或 API-client 依赖；模板目录只在后端 |
| `ui` | 基础交互控件、稿纸排版组件、主题样式 | 不请求业务 API，不依赖 web；主题变量来自 theme |
| `web` | 路由、页面、交互、查询、写操作、身份与主题生命周期 | 使用上述包；服务端负责可见性裁决 |

这些职责目前主要由代码结构与评审维护。ESLint 尚未安装 `eslint-plugin-boundaries`，不能声称包间或层间依赖已由门禁强制校验。

## 3. `web` 的当前结构

```text
web/src/
├── app/            # App、AppShell、ChannelLayout、RoleGuard、Theme、RouteError
├── pages/          # 路由页面
├── widgets/        # 稿纸、驱动席、Wiki、事件图、素材、主题等组合界面
├── features/       # useAction 写操作、视角切换、主题编辑、创作助手等
├── entities/       # 查询钩子与舞台等派生模型
├── shared/         # api、view、ui、中文错误映射
└── domain/         # 早期页面领域模块；公共纯函数以 @fireside/domain 为准
```

期望的依赖方向仍是 `app → pages → widgets → features → entities → shared`。当前页面中仍有直接 API 调用和业务状态，entities 存在同层组合；不是已经严格实施的 FSD。后续提取时以减少重复和稳定边界为目的，不为满足目录名称重做界面。

## 4. 契约类型与生成

`pnpm gen:api` 先从后端当前 OpenAPI 导出 `frontend/openapi.json`，再用 openapi-typescript 生成 `packages/api-client/src/generated.ts`。`FiresideClient.typed` 使用 openapi-fetch 按路径推导请求和响应；设置查询已接入。`types.ts` 与旧 `GET<T>(path: string)` 调用仍保留，尚未全部迁移。

类型生成与漂移检查（A8 / D-016）已落地：`pnpm check:api` 比对后端契约和生成文件，负类型断言随 typecheck 运行；`.github/workflows/verify.yml` 已接入。剩余工作是旧手写 DTO/调用迁移、错误码与实时事件载荷的完整覆盖；生成类型不代替运行时载荷验证。详见 [02](02-api-client-and-realtime.md) 和 [07](07-testing.md)。

## 5. 当前工具链与命令

| 当前使用 | 用途 |
|---|---|
| pnpm workspace、Vite、React、TypeScript strict | 开发、构建和类型检查 |
| ESLint + typescript-eslint + React hooks/refresh | 类型感知检查；限制 web 裸交互控件和浏览器 alert/confirm/prompt |
| React Router、TanStack Query | 路由与服务端状态 |
| React state / context / useSyncExternalStore | 界面状态、身份、视图与主题 |
| Node 内置 `node:test` | 现有纯函数回归，运行方法见 [07-testing.md](07-testing.md) |
| Playwright | 桌面/移动 Chromium 的创作、恢复、权限规模与发布回归 |

在 `frontend/` 执行 `pnpm dev`、`pnpm typecheck`、`pnpm lint`、`pnpm test`、`pnpm check:api`、`pnpm test:e2e`、`pnpm build`。主题默认值调整后执行 `pnpm --filter @fireside/theme tokens`。尚无 Vitest、Testing Library、msw、fast-check、Storybook 或 i18next；已有 Node 与 Playwright 套件可运行，完整组件/属性/辅助技术覆盖仍见 07。

## 6. 构建与分发

`pnpm build` 产出 `packages/web/dist/`。开发时 Vite 将 `/api` 代理到本机后端；`VITE_API_BASE` 可覆盖 API 基址。`scripts/build_release.sh --out <目录>` 在临时目录构建前端并嵌入 fireside-server wheel；`scripts/smoke_release.sh` 检查安装后的 API 与前端。交付前在本地执行构建与安装冒烟（见仓库根 `AGENTS.md` 的本地验证顺序）；当前交付状态见 [实施审计](../40-delivery/06-implementation-audit.md)。

## 7. 尚需补齐的门禁

API 漂移、实时推送回滚、视角/席位恢复、长稿纸规模、发布回归与界面文案禁用词扫描（`web/src/glossaryScan.test.mjs`，词表直接解析 `00-foundation/06-glossary.md` §7）已有门禁。剩余目标包括评分组件扫描、完整边界检查、随机属性与组件测试、全站辅助技术和视觉/包体预算。现有测试与覆盖边界见 [07-testing.md](07-testing.md)。新增产品文案只表达功能、操作、状态和必要说明，不添加宣传标题或装饰性语句。
