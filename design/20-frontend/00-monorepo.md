# 00 · 前端 monorepo

## 1. 当前布局

```text
frontend/
├── package.json              # dev / build / typecheck / preview / lint / lint:fix
├── eslint.config.js          # TypeScript、React、统一控件约束
├── openapi.json              # 手动维护的契约快照，不是当前类型生成输入
├── pnpm-workspace.yaml       # packages/*
├── pnpm-lock.yaml
└── packages/
    ├── api-client/           # @fireside/api-client：手写契约类型、fetch、SSE、错误、任务轮询
    ├── domain/               # @fireside/domain：术语、金额、血统、事件合并、轨道布局、能力表
    ├── theme/                # @fireside/theme：ThemeSpec、主题渲染器、生成的 CSS 回退令牌
    ├── ui/                   # @fireside/ui：展示组件、自绘控件与样式
    └── web/                  # package 名为 web：Vite + React 应用
```

当前没有 `config`、`e2e` 或 `desktop` 包。桌面壳仍是后续范围；共享配置和端到端测试包属于工程欠账，不能按原目录草图视为已经实现。

## 2. 包职责与边界

| 包 | 当前职责 | 边界 |
|---|---|---|
| `api-client` | `createClient`、`subscribe`、`subscribeWorld`、`pollTask`、`ApiError`、手写 DTO | 无 React；HTTP 类型安全尚未由 OpenAPI 保证 |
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

## 4. 契约类型与生成欠账

当前 `packages/api-client/src/types.ts` 手写 DTO；`client.ts` 接受 `GET<T>(path: string)` 等调用，不校验路径与请求体是否匹配 OpenAPI。`frontend/openapi.json` 是快照，不能证明运行中的服务与 TS 类型一致。

保留的工程目标（A8 / D-016）：从后端当前 OpenAPI 生成类型，保留 `types.ts` 的短名入口；加入重新生成后的漂移检查。当前没有 `pnpm gen:api`、`src/generated/schema.d.ts` 或对应 CI，执行命令前必须先落实生成脚本。契约路径存在与字段、枚举一致是两种检查，不能互相替代。

## 5. 当前工具链与命令

| 当前使用 | 用途 |
|---|---|
| pnpm workspace、Vite、React、TypeScript strict | 开发、构建和类型检查 |
| ESLint + typescript-eslint + React hooks/refresh | 类型感知检查；限制 web 裸交互控件和浏览器 alert/confirm/prompt |
| React Router、TanStack Query | 路由与服务端状态 |
| React state / context / useSyncExternalStore | 界面状态、身份、视图与主题 |
| Node 内置 `node:test` | 现有纯函数回归，运行方法见 [07-testing.md](07-testing.md) |

在 `frontend/` 执行 `pnpm dev`、`pnpm typecheck`、`pnpm lint`、`pnpm build`。主题默认值调整后执行 `pnpm --filter @fireside/theme tokens`。当前没有根级 `pnpm test`、`pnpm e2e`，也没有 Vitest、Testing Library、msw、fast-check、Storybook、i18next 或自动化浏览器门禁。

## 6. 构建与分发

`pnpm build` 产出 `packages/web/dist/`。开发时 Vite 将 `/api` 代理到本机后端；`VITE_API_BASE` 可覆盖 API 基址。后端可托管构建产物，发布/打包接线以现有服务器与打包实现为准，不把计划中的发布 CI 当作已存在。

## 7. 尚需补齐的门禁

保留术语扫描、禁止作品评分组件、视角缓存隔离、API 漂移、SSE 与权限回归、长列表性能目标。当前无 `packages/config/forbidden-terms.json`、禁用词同步脚本或 `single-stamp-usage` 规则。实施优先级与现有测试清单见 [07-testing.md](07-testing.md)。新增产品文案只表达功能、操作、状态和必要说明，不添加宣传标题或装饰性语句。
