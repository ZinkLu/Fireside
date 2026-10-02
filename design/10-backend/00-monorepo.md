# 00 · 后端 monorepo

## 1. 布局

```
backend/
├── pyproject.toml            # uv workspace 根：members、共享 dev 依赖、ruff / mypy / pytest 配置
├── uv.lock
├── packages/
│   ├── fireside-kernel/      # 共享内核（id、clock、errors、events、Result）
│   ├── fireside-llm/         # 模型网关：适配器、注册表、路由、账本、报价、受限输出
│   ├── fireside-mediagen/    # 生成媒体网关：图像 / 音频提供方适配、目录、路由、报价；写同一张账本
│   ├── fireside-world/       # 世界、实体、角色档案、fact、终止、图派生
│   ├── fireside-timeline/    # 幕树、分支、正传
│   ├── fireside-channel/     # channel、权限矩阵、席位、子 channel、事件、受众、降级摘要
│   ├── fireside-memory/      # hydration、分段蒸馏、独白、预算装填
│   ├── fireside-agents/      # Agent 实例：档案、pydantic-ai 组装、工具、内心独白、调用记录
│   ├── fireside-rehearsal/   # 方向、计划、run、Agent 端口、总结、候选、报价、自动推进
│   ├── fireside-curation/    # 候选决策、冲突、pick / promote / revise / retract、批注
│   ├── fireside-insight/     # 提醒、对照、衰减、悬置、死设定、桌外信号、折叠
│   ├── fireside-export/      # 投影、交换 schema、渲染器
│   ├── fireside-import/      # 模组装载、规则书导入、剧本导入
│   ├── fireside-media/       # 素材库：图片 / 音频资产、绑定槽位、画风、生成作业、描述组装
│   ├── fireside-adjudication/# 规则引擎端口与缺省 d20
│   ├── fireside-access/      # 主体、邀请、视角裁决
│   ├── fireside-store/       # SQLite schema、迁移、仓储实现（异步 ORM）、会话与事务（`@transaction`）、缓存表、恢复
│   ├── fireside-server/      # FastAPI、DTO、SSE、任务执行器、静态托管、设置
│   ├── fireside-cli/         # serve / doctor / demo / export / import / db / bench
│   └── fireside-samples/     # 示例世界交换文档与首幕脚本（数据包）
└── tests/
    ├── arch/                 # import-linter 合同、AST 扫描（模式枚举白名单、模块级状态）
    └── integration/          # 跨包用例（金路径、并发 commit、恢复）
```

每个包统一 src 布局：

```
fireside-<ctx>/
├── pyproject.toml            # name = "fireside-<ctx>"，dependencies 只列允许的 fireside-* 与第三方
├── src/fireside_<ctx>/
│   ├── __init__.py           # 公开 API（显式 __all__）
│   ├── domain/               # 实体、值对象、领域服务、端口、领域事件
│   ├── application/          # 用例；每个用例一个类或函数；声明事务边界
│   └── py.typed
└── tests/
    ├── unit/  property/  (integration/ 仅 store / server)
```

## 2. 依赖规则（写进 `import-linter`）

```ini
[importlinter]
root_packages = fireside_kernel, fireside_llm, fireside_mediagen, fireside_world, fireside_timeline, fireside_channel,
                fireside_memory, fireside_rehearsal, fireside_curation, fireside_insight, fireside_export,
                fireside_import, fireside_media, fireside_adjudication, fireside_access, fireside_store, fireside_server, fireside_cli,
                fireside_samples

[importlinter:contract:layers]
name = 领域分层
type = layers
layers =
    fireside_cli
    fireside_server
    fireside_store
    fireside_rehearsal | fireside_export | fireside_import | fireside_media
    fireside_memory | fireside_agents | fireside_curation | fireside_insight | fireside_adjudication | fireside_access | fireside_mediagen
    fireside_world | fireside_timeline | fireside_channel | fireside_llm | fireside_samples
    fireside_kernel

[importlinter:contract:no-io-in-domain]
name = 领域包不做 IO
type = forbidden
source_modules = fireside_world, fireside_timeline, fireside_channel, fireside_memory, fireside_rehearsal,
                 fireside_curation, fireside_insight, fireside_export, fireside_import, fireside_media, fireside_adjudication, fireside_access
forbidden_modules = sqlite3, sqlalchemy, httpx, aiohttp, requests, anthropic, openai, fastapi, PIL, fireside_store, fireside_server

[importlinter:contract:only-gateways-talk-to-providers]
name = 只有两个网关能碰提供方 SDK（llm 管文本与嵌入，mediagen 管图像与音频）
type = forbidden
source_modules = fireside_kernel, fireside_world, fireside_timeline, fireside_channel, fireside_memory, fireside_rehearsal,
                 fireside_curation, fireside_insight, fireside_export, fireside_import, fireside_media, fireside_adjudication, fireside_access,
                 fireside_store, fireside_server, fireside_cli
forbidden_modules = anthropic, openai, replicate, elevenlabs, stability_sdk, pydantic_ai.models.anthropic,
                    pydantic_ai.models.openai, pydantic_ai.providers
```

层内 `|` 表示同层互不依赖。细化的允许边（如 `rehearsal → curation`、`mediagen → llm`、`media → mediagen`）以 `04-architecture.md §3` 为准，layers 合同保证不出现反向边。`mediagen` 在 `llm` 之上一层，因为它复用 `llm` 的账本、密钥与重试原语；`media` 与 `export` 同层互不 import，导出取素材走 `AssetQuery` 端口（`store` 实现）。

## 3. 工具链

| 工具 | 用途 | 配置要点 |
|---|---|---|
| `uv` | workspace、锁、运行 | `uv sync` 装全部包（editable）|
| `ruff` | lint + format | 开 `B` `UP` `I` `N` `ANN`；自定义规则脚本禁止 `memory` / `rehearsal` 的模块级可变全局 |
| `mypy --strict` | 类型 | `NewType` id；端口用 `Protocol` |
| `pytest` + `hypothesis` | 单元 / 属性 | `-p no:cacheprovider` 在 CI |
| `import-linter` | 依赖合同 | 门禁 1 |
| `schemathesis` | 契约 | 门禁 3 |
| `pydantic` v2 | DTO 与结构化输出 schema | 只在 `server`（DTO）与 `llm`（受限输出）使用；领域实体用 `dataclass(frozen=True)` |

## 4. 版本与发布

- 全部包同版本号（monorepo 单版本），由根 `pyproject` 的 `version` 驱动；发布产物是 `fireside`（元包，依赖全部子包并内嵌前端构建）。
- 前端构建产物在发布流水线中复制到 `fireside-server/src/fireside_server/static/`（`.gitignore`）。

## 5. 每个包的 README 模板

```
# fireside-<ctx>
职责：一句话
依赖：允许 import 的 fireside 包
提供：application 用例清单
端口：需要注入的 Protocol 清单
不变式：守护的 INV 编号
设计文档：design/10-backend/NN-<ctx>.md
```
