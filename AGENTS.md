# Fireside · AGENTS

本文件面向 AI 编码代理，假定读者对本项目一无所知。文档正文中文；代码标识符、包名、端点、字段名一律英文。修改代码前请先读本文件与 `backend/CONVENTIONS.md`（后端约定的事实来源）。

## 项目概述

Fireside 是**本地运行的叙事推演工作台**：世界设定、角色演出、平行线（时间线分支）、TRPG 游玩、素材管理与导入导出。单体部署：FastAPI 后端 + SQLite 持久化 + React 前端，发行版把前端嵌入 `fireside-server` wheel，`fireside serve --open` 单命令运行。

- 产品需求：`docs/fireside_prd.md`
- 模块设计（职责边界、契约、验收）：`design/`，索引见 `design/README.md`
- 当前实现差距与已知问题：`design/40-delivery/06-implementation-audit.md`——设计目标不等于已实现
- 架构原则（README §架构原则）：不可见信息不进角色上下文；记忆与事件持久化；编剧与 TRPG 共用权限矩阵；叙事资产为 fact/event；费用由统一网关记账

## 仓库结构

```text
backend/
  libs/               当前 Python uv workspace，23 个 fireside-* 包（见下）
  tests/              跨包集成、HTTP 路由、架构守护测试
  packages/           旧 MVP 代码，不是 workspace 成员，不要改、不要引用
  config.example/     配置示例
  CONVENTIONS.md      后端代码层面约定（必读）
frontend/
  packages/
    api-client/       @fireside/api-client：OpenAPI 生成类型、typed client、fetch、实时连接（WebSocket）
    domain/           @fireside/domain：术语、金额、血统、轨道图布局等纯函数（无 React/DOM/网络）
    theme/            @fireside/theme：主题规格与令牌
    ui/               @fireside/ui：交互控件与稿纸排版组件（不调业务 API）
    web/              React 应用（Vite，package 名 web）
  e2e/                Playwright 浏览器回归（桌面/移动 Chromium）
  openapi.json        后端契约快照（生成类型的输入）
design/               设计文档集（00 地基 / 10 后端 / 20 前端 / 30 契约 / 40 交付）
docs/                 PRD、ADR、原型、示例
scripts/              dev.sh / check_backend.sh / build_release.sh / smoke_release.sh（仓库级 bash 脚本，自动定位环境）
```

后端 23 个包及一句话职责见 `backend/README.md`。关键的几个：`fireside-kernel`（id/时钟/错误/事件/配置）、`fireside-store`（唯一的持久化层：ORM 实体、仓储、Alembic）、`fireside-server`（FastAPI、实时连接（WebSocket）、组合根）、`fireside-llm`/`fireside-mediagen`（模型与媒体网关、账本）、`fireside-ioc`（依赖装配机制）。

## 技术栈

- **后端**：Python ≥ 3.12，uv workspace；FastAPI、SQLAlchemy 2 异步 ORM、Alembic、dependency-injector 风格 IoC（`fireside_ioc`）、Dynaconf + YAML + Pydantic 配置、pydantic-ai（`fireside_llm` 与 `fireside_agents` 内使用；第三方 `pydantic-ai-harness` 只在 `fireside_agents`）、SQLite（WAL）
- **前端**：TypeScript strict、React 19、Vite、React Router、TanStack Query；pnpm workspace；状态用 React state/context/useSyncExternalStore + sessionStorage
- **工具链**：ruff（format+lint，line-length 120）、pyrefly（最严配置）、ESLint（strictTypeChecked）、prek 钩子、Playwright、Node 内置 `node:test`

## 常用命令

后端（在 `backend/` 下）：

```bash
uv sync --extra pdf-import               # 安装依赖；完整可选依赖再加 --extra pdf --extra vector（pdf 需系统 Pango 与中文字体）
FIRESIDE_MODEL=test uv run fireside serve --dev --port 8000   # 离线确定性模型跑开发服务
uv run pytest -q                               # 全部后端测试
uv run ruff check .                            # lint（prek 钩子另跑 ruff format）
uv run fireside doctor                         # 环境自检
```

类型检查**必须**在仓库根跑钩子：`prek run pyrefly-backend --all-files`。裸项目模式会把 uv editable 源码当 site-packages 排除，不能作为全量检查依据。等价的全量静态检查命令：仓库根 `scripts/check_backend.sh`（自动定位 backend/.venv；ruff format --check + ruff check + pyrefly 显式文件列表）。

前端（在 `frontend/` 下）：

```bash
pnpm install
pnpm dev            # Vite 开发服，/api 代理到 :8000
pnpm typecheck      # tsc -b 全部包
pnpm lint           # ESLint
pnpm build          # 产出 packages/web/dist/
pnpm test           # node:test 纯函数回归（*.test.mjs）
pnpm check:api      # 契约漂移检查：重新导出 OpenAPI 并比对生成文件
pnpm gen:api        # 后端 API 变更后重新生成 openapi.json 与 api-client/src/generated.ts
pnpm test:e2e       # Playwright（先 pnpm exec playwright install chromium）
```

一键起前后端开发环境（缺依赖自动补齐）：仓库根 `scripts/dev.sh`。数据目录读 `FIRESIDE_HOME`（`FIRESIDE_HOME=<已有数据目录> scripts/dev.sh` 加载演示数据，目录须已存在）；不设或为空则用 `~/.fireside`，不存在时新建空库。后端在调用处启动，`FIRESIDE_HOME`、`FIRESIDE_CONFIG`、`FIRESIDE_STORAGE__*` 等相对路径都按调用处解析。默认沿用已有服务与模型配置；离线验证需显式设置 `FIRESIDE_MODEL=test`，调用处自带的非空 `FIRESIDE_MODEL` 会沿用。`--dev` 只关闭静态资源托管，修改 Python 后端代码后需要重启服务。

提交钩子：仓库根 `prek install` 后自动跑 ruff / pyrefly / eslint --fix / tsc。钩子自动改文件会让本次提交失败——重新 `git add` 再提交。

本地验证顺序（仓库无 CI，prek 只覆盖提交时的静态检查，完整验证自己跑）：后端 `uv run pytest -q` + 仓库根 `prek run pyrefly-backend --all-files` → 前端 `pnpm typecheck && pnpm lint && pnpm test && pnpm check:api` → `node --test docs/prototypes/engine.test.mjs`（原型回归）→ 动了界面文案或交互时 `pnpm test:e2e`（先 `pnpm exec playwright install chromium`）→ 发版前跑 `scripts/build_release.sh` + `scripts/smoke_release.sh`。

## 后端约定（详见 `backend/CONVENTIONS.md`，以下为要点）

- **全异步**：仓储、用例、网关、路由一律 `async def`；阻塞操作（Pillow、文件 IO、zipfile、同步 httpx）用 `await asyncio.to_thread(...)`；禁止事件循环里 `time.sleep`。注意优先级陷阱：`(await f(x)).attr`。
- **分层**：领域包 = `domain/`（frozen dataclass 领域模型 + `ports.py` Protocol）+ `application/`（用例 = `BaseService` 子类，`application/__init__.py` 导出全部 Service）+ `config.py`。**领域包不得 import SQLAlchemy**；实体只存在于 `fireside_store`，经 `to_domain()/from_domain()` 转换，仓储只返回领域对象。
- **事务**：会话在上下文变量里；事务边界只在组合层（路由/后台任务/CLI，用 `@transaction` 或 `transaction_scope()`）；**用例从不开事务**。只读路径不加装饰器。**任何模型调用（LLM/图像/音频）不得发生在写事务内**——网关会直接抛 `RuntimeError`；流程必须是「读 → 调模型 → 开事务写」。
- **IoC**：Service 依赖写成字段；Service 间依赖用字符串字面量类型 + 仅 `TYPE_CHECKING` import（类名须全局唯一）；具体实现只在组合根/绑定工厂内局部 import；新增仓储要同时在 `SqlRepositories` 和所属包的聚合 Protocol 加同名属性。
- **数据建模**：领域模型 `@dataclass(frozen=True, kw_only=True)`（列表用 `tuple`，修改用 `dataclasses.replace`）；对外载荷/配置用 Pydantic；**尽量不用 `dict`**（`dict[str, Any]` 仅限真正开放的形状并注释原因）。id 用 `fireside_kernel.ids.new_<x>_id()`（带前缀 ULID）；时间是 aware UTC（`self.clock.now()`）。
- **schema 变更**：改 `fireside_store` 实体后写 Alembic 修订（`uv run alembic -c alembic.ini revision --autogenerate -m "..."`），触发器/视图写 `op.execute` 原样 SQL；实体与 `schema/baseline/schema.sql` 的一一对应由测试守护。
- **日志**：`logger = logging.getLogger(__name__)`，**不得**配置 handler/level/basicConfig。用户可见文案中文，避开 `design/00-foundation/06-glossary.md §7` 禁用词。
- **lint/类型**：ruff 严格规则集 + pyrefly 最严（禁隐式 Any、必写注解、覆写加 `@override`）；裸 `Any` 参数/返回值需 `# noqa: ANN401 - <原因>`。

## 前端约定

- 分层方向 `app → pages → widgets → features → entities → shared`（`web/src/` 结构；当前未严格 FSD，提取以减少重复为目的）。
- **页面交互控件必须用 `@fireside/ui` 组件**：ESLint 禁止 web 里直接写 `button/input/textarea/select/dialog/audio` 等原生标签，禁止 `window.alert/confirm/prompt`。
- 纯函数/领域逻辑放 `@fireside/domain`（无 React、DOM、网络）；主题逻辑在 `@fireside/theme`。
- **功能模块与命名**：导航入口、页面标题、设置分区、世界页分页统一登记在 `web/src/shared/modules.ts`，按 `design/20-frontend/11-information-architecture.md` 放位置、起名字；页面与链接从登记表取名，设置深链用 `globalSettingsPath` / `storySettingsPath`。配置类文案（设置、表单、导航、错误）只用直白通用的说法，不用比喻；一个概念一个名字。改名时把旧说法登记进 `design/00-foundation/06-glossary.md` §7.1，`pnpm test` 与后端 `pytest` 会拦截残留。
- ESLint 是 strictTypeChecked 级别：`eqeqeq`、类型导入必须 inline type-import、`@ts-ignore`/`@ts-expect-error` 必须带 ≥10 字符理由。
- API 调用经 `@fireside/api-client`；后端接口变更后跑 `pnpm gen:api` 并提交 `openapi.json` 与 `generated.ts`，提交前用 `check:api` 校验漂移。
- 主题默认值调整后执行 `pnpm --filter @fireside/theme tokens`。

## 测试策略

- 后端：pytest + pytest-asyncio（`asyncio_mode = "auto"`，测试直接写 `async def`）。夹具在 `fireside_store.testing`：`await make_env(tmp_path)`、`await seed(env, preset=...)`、`env.load(XService)`；写操作用 `async with transaction_scope():`。模型一律用离线确定性的 `test` 提供方。每个包覆盖其设计文档 §7 的验收项（AC-xxx），集成测试为主；`backend/tests/test_architecture.py` 等守护包依赖方向。
- 前端：`node --test` 跑 `packages/**/*.test.mjs` 纯函数回归；Playwright 覆盖创作、恢复、权限规模、发布等浏览器流程（桌面+移动）。
- 验证手段与不变式的映射见 `design/40-delivery/03-verification-matrix.md`。

## 配置、密钥与安全

- 配置：Dynaconf 多 YAML 合并 + 环境变量最后覆盖（`FIRESIDE_<SECTION>__<KEY>` 双下划线嵌套）；`FIRESIDE_MODEL=test` 切离线模型。数据与配置根目录由 `FIRESIDE_HOME` 控制。
- **密钥不进普通配置/不提交**：用 `$FIRESIDE_HOME/secrets.yaml`（0600）或环境变量（`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `OPENROUTER_API_KEY` / `GEMINI_API_KEY` / `FIRESIDE_PROVIDER_<NAME>_KEY`）。日志可用 `fireside_kernel.redaction.RedactingFilter` 脱敏。
- 联网搜索默认 Wikipedia，仅发送单独填写的搜索词；Brave 需显式配置启用。
- 服务可设访问 token（`FIRESIDE_SERVER__TOKEN`）；邀请访客按标签页隔离身份。同一数据库只允许一个服务/恢复进程。

## 构建与发布

```bash
scripts/build_release.sh --out /tmp/fireside-wheels   # 前端嵌入 fireside-server wheel
scripts/smoke_release.sh --wheels /tmp/fireside-wheels # 隔离环境验证安装、示例、子路由刷新
```

安装发行包后 `fireside serve --open` 即可运行完整界面。数据备份/恢复：`fireside db backup --with-blobs --out <zip>` / `fireside db restore <zip> --yes`。可选依赖：`fireside[pdf-import]`（PDF 导入）、`fireside[pdf]`（WeasyPrint 导出，需原生 Pango 与中文字体）、`fireside[vector]`。

## 给 AI 代理的注意事项

- 不要改动 `backend/packages/`（旧 MVP，已冻结）。
- 设计文档中标注「目标 / 待实现」的条目不代表已提供；以 `design/40-delivery/06-implementation-audit.md` 为准判断现状。
- 交付前按上面命令跑齐：后端 `pytest` + `ruff` + 根目录 `prek run pyrefly-backend --all-files`；前端 `typecheck` + `lint` + `test` +（动了 API 时）`check:api`。

## 硬性约束（用户指定）

1. **调试产物不进仓库**：所有 debug 用的脚本、日志、临时文件一律放到机器临时目录（如 `mktemp -d` 创建的目录），不得创建在仓库目录下，更不得提交。
2. **环境类信息进 memory**：与代码或产品本身无关、而是与本机环境/工作方式相关的内容（路径、密钥位置、工具版本、个人偏好等），不要写进仓库文档，必须用系统的 memory 体系（nowledge-mem 工具）记录。
3. **写完/提交前必跑检查**：每次写完代码、运行验证或提交之前，都要执行对应的代码检查（后端 `pytest` + `ruff` + `prek run pyrefly-backend --all-files`；前端 `typecheck` + `lint` + `test`），而不是只在最终交付时跑一次。
