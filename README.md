# Fireside

*Take your seat, let the story simmer.*

本地运行的叙事推演工作台，支持世界设定、角色演出、平行线、TRPG 游玩、素材和导入导出。

## 文档与实现状态

- [产品需求 v2.0](docs/fireside_prd.md)与[重构评审方案](design/40-delivery/07-product-refactor-plan.md)说明创作端优先、后端按需调整的目标与顺序，消费需求分开保留并后置，当前仅为评审文档；[v1.3 历史版](docs/fireside-prd-v1.3.md)和[原型与流程](docs/prototypes/README.md)保留原设计背景。已有本地作品、固定版本与独立取用的边界见[发布契约](design/30-contracts/05-publications.md)。
- [模块设计](design/README.md)说明领域边界、契约与验收目标。
- [实现状态与待办](design/40-delivery/06-implementation-audit.md)区分已落地能力、未完成项和已知问题。主要模块已存在，不等于全部设计验收完成。
- [后端运行说明](backend/README.md)和[实现约定](backend/CONVENTIONS.md)说明当前配置、日志、存储与开发方式。

## 当前功能

- **书房与世界**：世界/剧本书架、搜索、示例安装、新故事向导；空白世界起草、人物和事物档案、设定、关系图、事件图和素材管理。
- **创作与游玩**：席位与稿纸、推演/总结/定稿、历史幕、平行线、故事对照、诊断、角色视图、邀请与剧场。
- **创作助手**：`/assistant` 独立对话页，`Cmd/Ctrl + Shift + K` 打开；按世界保存会话。查询模式只读，修改通过可编辑、逐项采纳的提案写入 Base Wiki；采纳时校验世界与提案版本。词条编辑保留就地辅助。
- **导入与导出**：模组/规则书/小说资料导入与审阅；剧本与模组导出、素材 bundle、Markdown/HTML 和浏览器打印。PDF解析与导出可选依赖已接通，需相应原生库与字体。
- **作品交付**：本地作品目录、固定公开阅读版本、发布／撤回与独立取用；原世界后续变化不改写已发布快照。
- **模型与主题**：服务、模型、Agent 模板与角色配置、用量、图声生成；浅色/深色/跟随系统，数据库中的故事主题快照、模板与微调。

世界页空白时默认进入「起草与提案」，已有实体时默认进入档案。小说导入保存章节与原文出处，支持失败块续跑。联网补充默认使用 Wikipedia；配置 `authoring.web_search.provider=brave` 和 `FIRESIDE_PROVIDER_BRAVE_KEY` 可启用 Brave，联网请求仅发送单独填写的搜索词。

相关设计：[世界观构建](design/20-frontend/10-world-authoring.md)、[Authoring 后端](design/10-backend/21-authoring.md)、[故事主题](design/20-frontend/08-story-themes.md)、[事件图谱](design/20-frontend/10-event-graph.md)。

## 仓库结构

```text
backend/
  libs/          当前 Python uv workspace，23 个包
  tests/         跨包、HTTP、架构与流程测试
  packages/      旧 MVP，不参与当前 workspace、检查或测试
frontend/
  packages/
    api-client/  HTTP/WebSocket、OpenAPI 生成类型及兼容封装
    domain/      术语、领域纯函数与图布局
    theme/       主题规格与令牌
    ui/          共享组件
    web/         React 应用
  openapi.json   当前服务端契约快照
design/         模块设计、契约、验收目标与实现状态
docs/           产品需求、决策、原型与故事示例
```

后端采用异步 SQLAlchemy、Alembic、IoC 服务注入；配置为 Dynaconf + YAML + Pydantic。前端采用 React Router、TanStack Query，视图与会话状态由 React 外部 store 和 sessionStorage 管理。OpenAPI 生成类型与类型化客户端、契约漂移检查和 Playwright 浏览器回归已接入 CI。

## 快速开始

在两个终端分别运行：

```bash
cd backend
uv sync
FIRESIDE_MODEL=test uv run fireside serve --port 8000
```

```bash
cd frontend
pnpm install
pnpm dev
```

打开 `http://localhost:5173`，从书房安装示例世界「灰港」，或新建世界和故事。`test` 模型返回确定性占位内容，用于体验和检查流程；正式创作在设置中配置文字模型。

OpenRouter 可共用一把密钥生成图片和中文人声；模型选择、语音输入及费用估算规则见[后端接入说明](backend/README.md#openrouter-中文语音)。当前已验证功能与未完成的长程质量项见[当前状态与剩余待办](design/40-delivery/06-implementation-audit.md)。

源码开发使用上述两个进程。发行构建会将前端嵌入 `fireside-server` wheel，安装后用 `fireside serve --open` 即可运行完整界面，支持子路由刷新。在仓库根执行：

```bash
scripts/build_release.sh --out /tmp/fireside-wheels
scripts/smoke_release.sh --wheels /tmp/fireside-wheels
uv pip install --find-links /tmp/fireside-wheels fireside==0.2.0
fireside serve --open
```

构建要求已安装 uv、pnpm 和前端依赖。构建与安装冒烟使用隔离临时目录；`--out` 指定保留的发行产物。也可用 `FIRESIDE_SERVER__STATIC_DIR` 指定自有静态目录。

可选安装 `fireside[pdf-import]` 并设置 `policy.import_allow_pdf: true` 后导入含文字的 PDF；扫描件需要先提取文字。`fireside[pdf]` 为 WeasyPrint 导出依赖，还需原生 Pango 与可显示中文的字体，见[官方安装说明](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html)。macOS 已有 Homebrew 原生库时可用 `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib` 指定实际库目录。

`fireside db backup --with-blobs --out /tmp/fireside-workspace.zip` 备份数据库、原素材、导入/导出产物与固定作品版本；`fireside db restore /tmp/fireside-workspace.zip --yes` 先验证完整性并备份当前数据后恢复。恢复保留目标安装的配置和密钥。同一数据库的第二个服务或恢复进程会被拒绝。

数据和配置位置由 `FIRESIDE_HOME` 控制。邀请入口为 `/join/:token`，访客身份按标签页保存并锁定受邀席位。

## 检查

```bash
cd backend
uv run pytest -q
uv run ruff check libs
```

```bash
cd frontend
pnpm typecheck
pnpm lint
pnpm build
```

后端类型检查在仓库根目录运行 `prek run pyrefly-backend --all-files`，由钩子向 Pyrefly 传入具体源文件；裸项目模式可能把 uv editable 源码排除，不能作为全量检查依据。

前端已有回归测试在仓库根目录运行：

```bash
node --test $(rg --files frontend/packages -g '*.test.mjs')
```

`.github/workflows/verify.yml` 在 push / PR 执行后端测试、显式源文件类型检查、前端检查、生成契约漂移、桌面与移动浏览器流程以及发行包安装验证。运行浏览器检查前执行 `pnpm exec playwright install chromium`，之后 `pnpm test:e2e`；全部临时产物写入系统临时目录，可用 `FIRESIDE_TEST_ROOT` 指定仓库外路径。覆盖范围与外部环境验收见[验证矩阵](design/40-delivery/03-verification-matrix.md)。

## 架构原则

1. 不可见的信息不进入角色上下文。
2. 角色记忆与事件持久化，运行时 Agent 每回合构造。
3. 编剧与 TRPG 通过权限矩阵配置，不分成两套业务实现。
4. 叙事资产为 fact 与 event，素材是附件。
5. 设定归属按出处决定，费用由统一网关记账。
