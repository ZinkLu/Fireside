# Fireside 后端

按 `design/` 设计文档实现的 19 个包（Python ≥ 3.12，uv workspace，`libs/`）。旧 MVP 代码在 `packages/`，已不是 workspace 成员。

```
libs/
  fireside-kernel        共享内核：id / 时钟 / 错误 / 领域事件 / 文本工具 / 金额 / 配置加载（Dynaconf + YAML + Pydantic）
  fireside-llm           模型网关：适配器（anthropic / openai / openai 兼容 / 离线 test）、路由、受限输出、重试、账本、报价
  fireside-mediagen      生成媒体网关：图像 / 音频提供方、路由、报价；写同一张账本
  fireside-world         世界、实体、档案、设定 fact、终止、生效查询、关系图
  fireside-timeline      幕树、平行线、正传（幕 = commit，分支 = ref）
  fireside-channel       剧本、权限矩阵、席位、子 channel、事件、受众快照、降级摘要
  fireside-memory        hydration：分段蒸馏、独白、预算装填（无状态纯函数）
  fireside-rehearsal     方向、推演运行（后台执行器）、Agent、总结、报价、定稿编排、自动推进
  fireside-curation      候选采纳 / 冲突裁决 / 捡回 / 收进世界 / 批注
  fireside-insight       提醒、对照（0 次模型调用）、诊断、死设定、桌外信号、折叠
  fireside-export        模组 / 剧本投影、交换 schema、渲染器（json / bundle / markdown / html / pdf / foundry）
  fireside-import        模组装载、规则书导入（可续跑）、剧本导入
  fireside-media         素材库：上传、绑定槽位、可见性、画风、描述组装、生成作业
  fireside-adjudication  裁定：规则引擎端口与系统中立 d20
  fireside-access        主体、视角（as_seat）、能力表、邀请与客人会话
  fireside-store         SQLite schema / 迁移 / 不可变触发器 / 仓储 / UoW / 文件适配器
  fireside-server        FastAPI（/api/v1）、SSE、任务执行器、组合根
  fireside-cli           fireside 命令
  fireside-samples       示例世界「灰港」
```

实现约定见 [`CONVENTIONS.md`](CONVENTIONS.md)。

## 运行

```bash
uv sync
FIRESIDE_MODEL=test uv run fireside demo          # 无钥匙：离线模型走通一幕
uv run fireside serve --port 8000                  # 前端开发：cd ../frontend && pnpm dev（/api 代理到 :8000）
uv run fireside doctor
uv run pytest -q
```

其他命令：`fireside config show|init`、`fireside db migrate|backup|restore`、`fireside export module|script`、
`fireside import module|rulebook`、`fireside media gc|check`、`fireside openapi export`、`fireside bench foundation`。

## 日志

所有模块只用标准库 `logging.getLogger(__name__)`，**不配置**任何 handler / level（`fireside serve` 也不配置；
uvicorn 以 `log_config=None` 启动）。请在入口自行配置，例如：

```python
import logging
from fireside_kernel.redaction import RedactingFilter   # 可选：把已登记的密钥字面值替换成 ••••

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
for h in logging.getLogger().handlers:
    h.addFilter(RedactingFilter())
```

日志级别约定：用例入口与结果 `info`（带 id）、降级 / 回退 `warning`、细节 `debug`、异常 `exception`。

## 配置（Dynaconf + 多个 YAML + Pydantic）

- **全部配置都是 Pydantic 模型**：每个包在自己的 `config.py` 定义配置段（字段都有缺省值），
  根模型 `fireside_server.config.FiresideConfig` 汇总：`server` `storage` `policy` `preferences` `debug`
  `llm` `mediagen` `media` `memory` `insight` `rehearsal` `channel` `world` `export` `import` `access` `adjudication`。
- **加载器**：`fireside_kernel.config.load_config(Model, paths)`（参考 puzle-apps 的 `load_config_sync`）：
  `Dynaconf(envvar_prefix="FIRESIDE", settings_files=[...], merge_enabled=True)` → `to_dict()` → `Model.model_validate`。
- **多个 YAML 覆盖**（后者覆盖前者，嵌套字典按键合并）：
  1. 显式 `fireside -c a.yaml -c dir/ …`（可重复）或环境变量 `FIRESIDE_CONFIG=a.yaml,dir/`；
  2. 否则依次：`$FIRESIDE_HOME/config.yaml` → `$FIRESIDE_HOME/config.d/*.yaml` → `./config/*.yaml`；
  3. 目录内的 `*.yaml` / `*.yml` 按文件名排序（`00-base.yaml` < `10-local.yaml`）。
- **环境变量最后覆盖**：`FIRESIDE_<SECTION>__<KEY>`，双下划线表示嵌套，如 `FIRESIDE_SERVER__PORT=9000`、
  `FIRESIDE_LLM__ROUTING__PREFER_LOCAL=true`；`FIRESIDE_MODEL=test` 切到离线测试模型。
- 示例见 [`config.example/`](config.example/)；`fireside config show` 打印合并结果，`fireside config init` 写出模板。
- 密钥不进配置：`$FIRESIDE_HOME/secrets.yaml`（0600）或 `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `FIRESIDE_PROVIDER_<NAME>_KEY`。
