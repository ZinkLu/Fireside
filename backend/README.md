# Fireside 后端

按 `design/` 设计文档实现的 23 个包（Python ≥ 3.12，uv workspace，`libs/`）。旧 MVP 代码在 `packages/`，已不是 workspace 成员。

```
libs/
  fireside-kernel        共享内核：id / 时钟 / 错误 / 领域事件 / 文本工具 / 金额 / 配置加载（Dynaconf + YAML + Pydantic）
  fireside-ioc           依赖装配：ApplicationContainer / BaseService 字段注入
  fireside-theme         主题与视觉风格配置
  fireside-agents        Agent 档案、角色模板、工具、可替换的 agent loop（缺省 pydantic-ai）、内心独白与调用记录
  fireside-authoring     创作助手：世界提案、问答、小说导入与联网检索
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
  fireside-store         SQLite schema / 迁移 / 不可变触发器 / 异步 ORM 仓储 / 上下文会话与事务 / 文件适配器
  fireside-server        FastAPI（/api/v1）、实时连接（WebSocket）、任务执行器、组合根
  fireside-cli           fireside 命令
  fireside-samples       示例世界「灰港」等三个样例（以 `fireside_samples/data/` 为准）
```

实现约定见 [`CONVENTIONS.md`](CONVENTIONS.md)。

## 运行

在仓库根目录分别打开两个终端。后端：

```bash
cd backend
uv sync
FIRESIDE_MODEL=test uv run fireside serve --dev --port 8000
```

前端：

```bash
cd frontend
pnpm install
pnpm dev
```

打开 Vite 输出的地址，`/api` 代理到后端 `:8000`。`FIRESIDE_MODEL=test` 同时启用离线文本与媒体提供方；需要真实模型时移除此变量并配置提供方。`--dev` 仅关闭静态托管，不开启后端热重载。

也可以先在 `frontend/` 运行 `pnpm build`，再在 `backend/` 指定构建目录：

```bash
FIRESIDE_SERVER__STATIC_DIR=/absolute/path/to/Fireside/frontend/packages/web/dist uv run fireside serve --open
```

请把示例绝对路径替换成本机路径。发行构建使用根目录 `scripts/build_release.sh --out /tmp/fireside-wheels`，将前端嵌入 server wheel；安装发行包后无需指定静态目录，`serve --open` 单命令运行。`scripts/smoke_release.sh --wheels /tmp/fireside-wheels` 会在独立环境验证安装产物、示例安装和子路由刷新。源码开发仍需 Vite 或显式静态目录。

在 `backend/` 运行检查：

```bash
uv run fireside doctor
uv run pytest -q
uv run ruff check .
```

其他命令：`fireside config show|init`、`fireside db migrate|backup|restore`、`fireside export module|script`、
`fireside import module|rulebook`、`fireside media gc|check`、`fireside agents list|invoke|traces|prune`、`fireside openapi export`、`fireside bench foundation`。

类型检查在仓库根运行 `prek run pyrefly-backend --all-files`（安装 prek 见 `CONVENTIONS.md §8`）；钩子显式传入文件，避免 uv editable 路径被 Pyrefly 项目模式跳过。

## 日志

所有模块只用标准库 `logging.getLogger(__name__)`，**不配置**任何 handler / level（`fireside serve` 也不配置；
uvicorn 以 `log_config=None` 启动）。请在入口自行配置，例如：

```python
import logging
from fireside_kernel.redaction import RedactingFilter  # 可选：把已登记的密钥字面值替换成 ••••

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
for h in logging.getLogger().handlers:
    h.addFilter(RedactingFilter())
```

日志级别约定：用例入口与结果 `info`（带 id）、降级 / 回退 `warning`、细节 `debug`、异常 `exception`。

## 配置（Dynaconf + 多个 YAML + Pydantic）

- **全部配置都是 Pydantic 模型**：每个包在自己的 `config.py` 定义配置段（字段都有缺省值），
  根模型 `fireside_server.config.FiresideConfig` 汇总：`server` `storage` `policy` `preferences` `theme` `debug`
  `llm` `mediagen` `media` `memory` `agents` `authoring` `insight` `rehearsal` `channel` `world` `export` `import` `access` `adjudication`。
- **加载器**：`fireside_kernel.config.load_config(Model, paths)`（参考 puzle-apps 的 `load_config_sync`）：
  `Dynaconf(envvar_prefix="FIRESIDE", settings_files=[...], merge_enabled=True)` → `to_dict()` → `Model.model_validate`。
- **多个 YAML 覆盖**（后者覆盖前者，嵌套字典按键合并）：
  1. 显式 `fireside -c a.yaml -c dir/ …`（可重复）或环境变量 `FIRESIDE_CONFIG=a.yaml,dir/`；
  2. 否则依次：`$FIRESIDE_HOME/config.yaml` → `$FIRESIDE_HOME/config.d/*.yaml` → `./config/*.yaml`；
  3. 目录内的 `*.yaml` / `*.yml` 按文件名排序（`00-base.yaml` < `10-local.yaml`）。
- **环境变量最后覆盖**：`FIRESIDE_<SECTION>__<KEY>`，双下划线表示嵌套，如 `FIRESIDE_SERVER__PORT=9000`、
  `FIRESIDE_SERVER__TOKEN=<token>`；`FIRESIDE_MODEL=test` 切到离线测试模型。
- 示例见 [`config.example/`](config.example/)；`fireside config show` 打印合并结果，`fireside config init` 写出模板。
- 模型选择：缺省模型和 Agent 角色模板由设置页保存到数据库；YAML 中的 `llm.models` 仅覆盖模型目录属性。
- 密钥不进普通配置：`$FIRESIDE_HOME/secrets.yaml`（0600）或 `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `OPENROUTER_API_KEY` / `GEMINI_API_KEY` / `FIRESIDE_PROVIDER_<NAME>_KEY`。

### OpenRouter 图片生成

在设置页的 OpenRouter 提供方填入密钥，再把封面、场景或头像的模型设为
`openrouter:recraft/recraft-v4.1-flash`。也可通过 `OPENROUTER_API_KEY` 提供密钥，并配置：

```yaml
mediagen:
  routing:
    purpose_model:
      cover: openrouter:recraft/recraft-v4.1-flash
      scene: openrouter:recraft/recraft-v4.1-flash
      portrait: openrouter:recraft/recraft-v4.1-flash
```

适配器使用 OpenRouter 的 `POST /api/v1/images`。目录中的 Recraft 模型仅支持文生图，
可选宽高比；报价来自内置目录，实际账本优先采用响应的 `usage.cost`，缺失时按目录估算。
内置条目固定使用 Recraft 端点；其他 OpenRouter 图片模型可通过 `mediagen.models` 增加，
选项与能力应依据[官方图片模型目录](https://openrouter.ai/docs/guides/overview/multimodal/image-generation)填写。
连接测试只做只读认证检查，不生成图片。

### OpenRouter 中文语音

复用同一把 `OPENROUTER_API_KEY`，在“画与音”的人物语音中选择
`openrouter:hexgrad/kokoro-82m`，或配置：

```yaml
mediagen:
  routing:
    purpose_model:
      voice: openrouter:hexgrad/kokoro-82m
```

素材生成选择“人声”，输入要直接朗读的台词或旁白。默认中文声音为 `zf_xiaobei`，
一次生成一段 MP3；人声不会自动继承世界默认画风。HTTP 调用可用 `options.voice`
选择目录列出的声音。Kokoro 用于语音，不能作为背景音乐或音效模型。

适配器使用 `POST /api/v1/audio/speech`，报价按实际输入字数和目录保守费率估算。
返回 `X-Generation-Id` 时只查询一次生成账单，有效的 `total_cost` 优先写入费用记录；
账单暂不可用时保留估算，不重新生成音频。OpenRouter 的语音接口不应用
`provider.only/order/ignore`，因此这里没有固定上游供应商。
接口与可用模型以 [OpenRouter 官方语音文档](https://openrouter.ai/docs/guides/overview/multimodal/tts) 为准。
