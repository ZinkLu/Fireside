# Fireside

Fireside 是本地运行的跑团工具。作者准备规则、世界和模组，真人与 AI 可以担任 GM、玩家或独立 NPC。玩家可邀请朋友入座，中途换手、分队、暂停和导出回放。

## 快速开始

开发环境需要 Python 3.12 或更高版本、uv、Node 与 pnpm。在仓库根目录启动离线服务与前端：

```bash
FIRESIDE_MODEL=test scripts/dev.sh
```

打开终端显示的前端地址，在大厅的「全部冒险」中安装示例模组并安排座位。再次进入大厅时，可从主卡继续最近更新的进行中对局。其他对局可在左侧「最近对局」菜单中继续或回看，悬停标题可预览场景、进度和人物。菜单滚到底部会自动载入更早的对局，失败时可重试，窄屏时点开同名菜单即可。鼠标进入可滚动区域时显示滚动条，键盘聚焦时也会提示。

真实试玩可在设置中配置模型服务，也可用 `FIRESIDE_MODEL=提供方:模型` 强制指定整桌模型。未设置覆盖时，各 AI 座位可独立选择模型。默认工作区为 `~/.fireside`，开发时可将 `FIRESIDE_HOME` 指向已创建的独立目录。密钥放在环境变量或本机权限为 0600 的 `secrets.yaml`。

## 内容与创作

安装任一随包冒险会同时安装 D&D SRD 5.2.1 的结算规则和可独立编辑的公共资料世界。《沉钟礼拜堂》引用其中的法术和装备，《春风亭·雪夜刀》采用同一套规则，人物绝技与兵器由模组定义。[规则 Markdown](backend/libs/fireside-samples/src/fireside_samples/rules/dnd5e-srd/) · [公共资料世界](backend/libs/fireside-samples/src/fireside_samples/worlds/dnd5e-srd/) · [两部冒险](backend/libs/fireside-samples/src/fireside_samples/play/)

已有的随包冒险在服务启动时升级。保持出厂内容的模组沿用原 ID 并新增版本，改编过的草稿单独保留。公共资料世界按条目升级出厂属性，作者编辑过的条目保留。旧牌桌继续使用开局时的版本。

5e 规则首页按桌上情境链接到检定、战斗、施法、交涉等裁定过程。公共资料条目的属性来自原文的数值栏、表格与效果描述。在仓库根目录运行 `backend/.venv/bin/python backend/scripts/prepare_srd_catalog.py` 可校验属性及模组引用，加上 `--write` 可在修改 SRD 素材后重新生成。

SRD 原著由 Wizards of the Coast LLC 以 CC BY 4.0 授权。随包资料采用 your5e 整理的英文 Markdown，保留详细条目与表格。[社区 Markdown 固定版本](https://github.com/your5e/5e-srd-markdown/tree/f1f5060fd975aa2ffc3e4b336560ded479934d80/dnd/521/markdown) · [来源与改编说明](backend/libs/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md) · [官方 SRD](https://www.dndbeyond.com/srd)

| 对象 | 编辑及发布方式 |
|---|---|
| 文档 | 同一容器内名称唯一。类型、别名、公开简介、头像与结构化属性独立于正文。人物的公开简介用于选座，人物正文交给其扮演者。 |
| 正文 | 编辑器通过 WebSocket 交换 Loro 更新。创作助手采纳、Markdown 导入与改名换链也经同一个正文服务更新 Loro 文档，生成 Markdown 投影并通知在线编辑器。链接可写成 `[[名称]]` 或 `[[名称\|显示文字]]`。 |
| 规则 | `rule.md` 声明标识、类型和属性 Schema。核心总纲进入 GM 指令，完整篇章按需通过全文检索与路径读取。保存时生成或复用对应的内容快照，并更新活跃指针。 |
| 世界 | 保存公共文档与可复用实体，可绑定一套规则以采用其文档类型。世界的每个固定版本保留当时的正文、属性、目录和署名。 |
| 模组 | 可绑定故事世界与多个公共资料世界，默认继承故事世界的规则。作者可以从世界资料、正文链接、人物的装备和法术栏引用条目，或直接新建本场文档。每个引用记录来源版本和文档 ID，改写落在模组内，可查看原文及恢复。 |
| 创作助手 | 阅读当前目录、文档属性、简介及正文，提出创建或修改文档、组织目录等改动。作者可修改提案、选择部分操作并采纳。并发编辑产生冲突时保留作者的现有内容。 |

创作助手的 `authoring.context_strategy` 默认为 `progressive`：助手先接收固定大小的工作区概览，再按需分页读取资料，并在 `edit` 模式下通过暂存区（基于文档基准版本的 Loro fork）上的交互式写工具逐步编辑，结束后编译为可审阅提案（`ask` 模式仅暴露只读工具；无会话的 `generate` 同样按当前工作区作用域读取近期提案摘要）。不支持工具的模型会自动回退到静态上下文（trace 记为 `static(fallback)`）；如需显式切回静态上下文，可在 `config.yaml` 的 `authoring` 节将 `context_strategy` 设为 `static`，或启动时设置 `FIRESIDE_AUTHORING__CONTEXT_STRATEGY=static`（`authoring.max_context_chars` 仅作用于静态上下文与兜底路径，不限制 `progressive`）。提案采纳策略 `authoring.apply_strategy` 默认为 `strict`（按整个工作区 revision 严格校验）；设为 `merge`（或 `FIRESIDE_AUTHORING__APPLY_STRATEGY=merge`）时，采纳会按文档与容器级别合并 Loro 增量与目录意图操作，同一容器、字段或目录节点双方均有改动时标为 `needs_review` 并展示三方对照供逐项裁决。

[内容模型与包格式](backend/libs/fireside-world/src/fireside_world/domain/) · [创作助手](backend/libs/fireside-authoring/src/fireside_authoring/) · [Markdown 往返验证](backend/libs/fireside-world/tests/test_module_markdown.py)

## 牌桌与回放

- **发布与携带。** 导出的模组 ZIP 含模组 Markdown、引用、改写、头像和固定的规则与世界资料，可在空白工作区导入开局。
- **开局。** 游戏绑定冻结的模组版本与规则快照。开局目录只列入模组文档与已引用条目。真人和 AI GM 可按需检索绑定的世界，读取时优先使用本模组的改写。入座人物的属性复制为本局初始状态。AI GM 读取开场等文档并写下本局计划，每个座位保有可编辑的私人笔记。
- **推进。** 默认手动继续。GM 可以一次点名多位 AI，按序收齐发言。真人请掷时等待点击，AI 请掷由程序当场代掷。桌上成员可启用自动推进，服务重启后回到手动模式。
- **裁定。** 真人与 AI GM 共享同一组领域动作。独立工具负责查文档、查规则、掷骰、请掷、确定性计算、状态更新、透露线索、私信、路人发言与转场。骰式可写为 `2d20kh1+3`，比较符与目标值分开填写。暗骰只向场景公告掷骰动作，真实结果留给 GM。
- **视角。** 每条事件带序号与受众。场景事件按发生时的组员确定可见范围，换组后仍保留原有知识边界。私信仅对收件座位与 GM 可见。场外讨论有独立区域，暂停时也能聊天。
- **接管。** 一个座位同时只有一个控制者。房主可以旁观和继续，接管 GM 后获得主持操作权。AI 续场从自己的持久化原生消息和可见事件游标恢复，模型上下文接近上限时按角色压缩。
- **成本。** 模型网关记录请求及输入、输出、缓存读取量与估算费用。核算缓存时把缓存读取的输入量除以总输入量。首次请求、备团与各座位的后续轮次可分别检查。

回放可导出公开、单座位或房主视角。以下命令可在运行着服务的工作区执行：

```bash
fireside --home /path/to/workspace game export GAME_ID --view public --out public.json
fireside --home /path/to/workspace module export VERSION_ID --out module.zip
fireside --home /path/to/workspace media check
fireside --home /path/to/workspace doctor
```

[运行状态机与工具](backend/libs/fireside-play/src/fireside_play/) · [模型网关](backend/libs/fireside-llm/src/fireside_llm/) · [前端牌桌](frontend/packages/web/src/features/table/)

## 界面术语

前端展示层统一使用以下术语，避免混用旧称或工程内部名词（后端键名与 API 契约保持不变，例如 `Sample`）：

| 概念 | 前端统一用词 | 停用旧词 |
|---|---|---|
| 品牌名 | 炉边（顶栏字标 Fireside） | — |
| 主入口与对局主页 | 大厅、返回大厅、最近对局 | 炉边（作首页入口或返回操作时）、我的牌桌、我的局、书房 |
| 创作工作区 | 工坊（含模组、世界、规则） | 剧本、Wiki |
| 主持方式 | AI 主持 / 真人主持 | AI 当 GM / 人当 GM、主持人 |
| 随包内置模组 | 示例模组 | 随包样例、随包示例、内置样例 |
| 牌桌与座位 | 牌桌、一局、座位、GM、玩家、NPC | 舞台、牌局、席位、演员 |
| 玩家面板 | 我所知、自由笔记本、场外讨论、私信 | 主持笔记（玩家侧） |
| 空态措辞 | 叙事化引导语 + 单一主操作 | 暂无 X、还没有 + 数据名词 |

界面词表与回归扫描由 [glossary.json](frontend/packages/web/src/shared/i18n/glossary.json) 和 [glossaryScan.test.mjs](frontend/packages/web/src/glossaryScan.test.mjs) 维护。

## 开发约定与检查

后端是 uv workspace。领域包通过 Protocol 访问存储，`store` 提供仓储与 SQLite 版本迁移，`server` 组合依赖并提供 FastAPI 和 WebSocket。模型调用在写事务外执行。前端采用 pnpm workspace 与 `app → pages → widgets → features → entities → shared` 分层。产品、组件画廊、基础组件与文档编辑套件分别位于 `web`、`design`、`ui` 与 `editor`。开发用标识、提示词、错误文字和常量使用英文，中文界面文案及其映射属于前端，作者的作品保留原文。

| 范围 | 命令 |
|---|---|
| 后端 | 根目录运行 `scripts/check_backend.sh`，在 `backend/` 运行 `.venv/bin/pytest -q` |
| 前端 | 在 `frontend/` 运行 `pnpm typecheck`、`pnpm lint`、`pnpm lint:ox`、`pnpm test`、`pnpm build` |
| API | 在 `frontend/` 运行 `pnpm gen:api`，提交生成契约并运行 `pnpm check:api` |
| 浏览器 | 在 `frontend/` 运行 `pnpm test:e2e` |
| 测试分层 | `scripts/test.sh fast`（单元 + `@smoke` 浏览器回归，pre-commit 运行，约 1–1.5 分钟）；`scripts/test.sh integration [BASE]`（按改动路径选择后端 HTTP/WebSocket 与浏览器 spec，pre-push 运行，规则见脚本 `RULES`）；`scripts/test.sh full`（全量，CI/按需）。`prek install` 同时安装 pre-commit 与 pre-push |
| 发行 | `scripts/build_release.sh --out DIRECTORY`，再运行 `scripts/smoke_release.sh --wheels DIRECTORY` |

`pnpm lint:ox` 运行 vendored anti-slop 规则集（Oxlint JS 插件，[溯源与配置偏差](frontend/scripts/oxlint/anti-slop/UPSTREAM.md)）：开放 JSON 契约用 `@fireside/domain` 的 `JsonValue`/`JsonObject` 与边界守卫，类型断言须附 `SAFETY:` 注释。事件权限、局内状态、版本不可变、网关记账、幂等提交、界面词表和包内隐私分别由相应测试维护。日常开发从本页、源码与随包样例进入。指定的本机截图、回放和实验记录可保存在 Git 忽略的 `.data/`。

[架构门禁](backend/tests/test_architecture.py) · [前端词表](frontend/packages/web/src/shared/i18n/glossary.json) · [数据库迁移](backend/libs/fireside-store/src/fireside_store/schema/versions/)
