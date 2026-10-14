# 00 · 后端 monorepo

## 1. 当前布局

当前 uv workspace 有 23 个 Python 包，成员为 `libs/*`；`packages/` 是旧 MVP，已排除于 workspace、Ruff 与测试收集。

```text
backend/
├── pyproject.toml            # workspace、共享 dev 依赖、Ruff / Pyrefly / pytest 配置
├── uv.lock
├── libs/
│   ├── fireside-kernel/      # id、clock、errors、events、金额、配置
│   ├── fireside-ioc/         # ApplicationContainer、BaseService 字段注入
│   ├── fireside-llm/         # 文本与嵌入网关、目录、重试、账本、报价
│   ├── fireside-mediagen/    # 图像 / 音频网关；写同一张账本
│   ├── fireside-world/       # 世界、实体、角色档案、fact、终止、图派生
│   ├── fireside-timeline/    # 幕树、分支、正传
│   ├── fireside-channel/     # 权限矩阵、席位、子 channel、事件、受众
│   ├── fireside-memory/      # hydration、分段蒸馏、独白、预算装填
│   ├── fireside-agents/      # 档案、角色模板、工具、harness、调用记录
│   ├── fireside-rehearsal/   # 方向、run、总结、报价、自动推进
│   ├── fireside-curation/    # 候选决策、冲突、pick / promote、批注
│   ├── fireside-insight/     # 提醒、对照、诊断、折叠
│   ├── fireside-authoring/   # 创作提案、问答、小说导入与联网检索
│   ├── fireside-export/      # 投影、交换 schema、渲染器
│   ├── fireside-import/      # 模组装载、规则书导入、剧本导入
│   ├── fireside-media/       # 素材库、绑定槽位、画风、生成作业
│   ├── fireside-adjudication/# 规则引擎端口与缺省 d20
│   ├── fireside-access/      # 主体、邀请、视角裁决
│   ├── fireside-theme/       # 主题与视觉风格配置
│   ├── fireside-store/       # 异步 ORM、上下文会话、事务、Alembic、文件适配器
│   ├── fireside-server/      # FastAPI、实时连接（WebSocket）、任务、静态托管、组合根
│   ├── fireside-cli/         # serve / doctor / demo / agents / export / import / db / bench
│   └── fireside-samples/     # 示例交换文档与首幕数据
└── tests/                   # 跨包集成、架构、配置、金路径等 test_*.py
    └── test_architecture.py # AST 分层、IO / SDK 边界、模式白名单、schema 扫描
```

所有包使用 `src/fireside_<ctx>/` 布局，测试通常是 `tests/test_*.py`，未统一拆成 unit / property 子目录。领域包一般包含 `domain/`、`application/`、`config.py`；kernel、agents 等按职责组织，不强求相同目录层级。

用例为异步 `BaseService` 方法，依赖由字段注入；事务由 server 路由、后台步骤、CLI 等组合层声明。仓储用 SQLAlchemy 2 异步 ORM，Alembic 管迁移。具体开发约定见 `backend/CONVENTIONS.md`，不要照旧版同步 UoW 伪码调用。

## 2. 依赖规则与当前检查

`backend/tests/test_architecture.py` 用 AST 实现检查；不使用 import-linter 配置。当前业务层从上到下为：

```text
cli
server
store
rehearsal | export | import | media | authoring
memory | agents | curation | insight | adjudication | access | mediagen
world | timeline | channel | llm | samples | theme
kernel
```

默认只能向下依赖，同层禁止互相依赖；特例集中在测试的 `ALLOWED_EXTRA`。`ioc` 是横切装配机制，当前不在该业务层级扫描中。依赖图见 `00-foundation/04-architecture.md §3`；图中的更细语义约束仍需评审，不能把分层通过当作所有架构要求都已验证。

当前检查还包括领域包禁止 IO 库、仅两个网关可 import 提供方 SDK、pydantic-ai 提供方构造仅在 llm、模式字面量白名单、表分类及无评分字段。运行（在 `backend/`）：

```bash
uv run pytest tests/test_architecture.py -q
```

## 3. 工具链

| 工具 | 当前用途 | 配置 / 运行 |
|---|---|---|
| `uv` | workspace、锁、运行 | `uv sync`；成员 `libs/*` |
| `Ruff` | lint + format | `uv run ruff check .`、`uv run ruff format --check .` |
| `Pyrefly` | 严格类型检查 | 仓库根 `prek run pyrefly-backend --all-files`；钩子传具体文件，配置在 `pyproject.toml [tool.pyrefly]` |
| `pytest` + `pytest-asyncio` | 单元、集成、固定种子随机属性测试 | `uv run pytest -q`；`asyncio_mode=auto`，默认禁用 cacheprovider |
| AST 架构测试 | 分层与横切规则 | `tests/test_architecture.py` |
| Pydantic v2 | DTO、配置、结构化输出 | 领域实体通常用 frozen dataclass；有类型的边界模型按包职责使用 |
| prek | 本地提交钩子 | 根 `.pre-commit-config.yaml`；Ruff、Pyrefly、前端 ESLint / 类型检查 |

仓库不设远端 CI（2026-10-10 移除）：门禁由 prek 钩子 + 本地验证顺序承担（后端静态与 pytest、前端类型／lint／Node、契约漂移、原型回归、Playwright 与发行安装冒烟，见仓库根 `AGENTS.md`）。Hypothesis、schemathesis、覆盖率阈值与多 Python 版本矩阵仍未配置；现有固定种子随机测试不能写成“没有属性测试”。完整目标与缺口见 `17-testing.md`。

## 4. 版本与发布

- 根与子包当前均声明 `0.2.0`，各自维护 `pyproject.toml` 的版本字段；尚无根版本自动传播机制。
- `scripts/build_release.sh --out <目录>` 在系统临时 staging 构建前端并复制到 `fireside-server/static/`，生成根 `fireside` 元包及 23 个成员 wheel；`scripts/smoke_release.sh` 在独立环境安装并验证单命令启动、静态资源和子路由刷新。安装产物已在本地验证；远端发布另行执行。
- 现行开发采用后端 + Vite 双进程。构建后可用 `server.static_dir` / `FIRESIDE_SERVER__STATIC_DIR` 指向 `frontend/packages/web/dist`，由后端托管；具体命令见 `backend/README.md`。

## 5. 包 README 建议模板

```text
# fireside-<ctx>
职责：一句话
依赖：允许 import 的 fireside 包
提供：application Service 清单
端口：需要注入的 Protocol 清单
不变式：守护的 INV 编号
设计文档：design/10-backend/NN-<ctx>.md
```
