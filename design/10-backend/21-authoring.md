# Authoring：世界观构建

## 分层

`fireside-authoring` 持有创作会话、消息、提案与应用用例；依赖世界、剧本服务与中立 AgentLoop 接口。`fireside-store` 持有 ORM、仓储和迁移；`fireside-server` 持有 REST 路由、权限、事务边界和 HTTP 搜索适配器。

模型调用经 `AgentHost.loop_for` 选择 harness；Pydantic AI 使用文本服务配置，Claude / Codex 沿用各自本机登录。各引擎统一记入用量账本。调用期间不持有数据库写事务。返回内容经过领域校验后，以短事务保存为待审阅提案。

## 引擎与工具

会话创建可传 `loop`，缺省取创作助手模板，再取全局 `agents.loop`。会话持久化 `loop` 和模板的 `model`，后续设置更改不切换已有会话的引擎。选择不同于模板的引擎时，使用该引擎自身的缺省型号。旧会话经 `0009_authoring_engine` 迁移为 `pydantic_ai`。会话存的引擎已被移除（如 D-069 移除的 antigravity）时，列表、详情与续聊改用新会话的默认引擎与模板型号，库里旧值不改写。

`application/tools.py` 只维护一份工具函数，`define_tool` 从函数签名生成 `LoopTool`；调用开始时给界面的状态文字（如「正在查找世界资料…」）声明在工具定义上，由工具宿主经 `LoopRequest.on_tool_status` 发出。所有引擎经同一个工具宿主执行（[22-tool-layer.md](22-tool-layer.md)，D-069）：每回合上限、取消、参数校验与调用记录只在宿主里实现，工具函数只做业务；外部引擎（Claude Code / Codex / Kimi Code / OpenCode）经工具桥的 stdio 中继连到宿主，Pydantic AI 同进程直连。系统提示词里的工具名按所用引擎上模型看到的名字渲染；工具名在导入时自检（合规、不与角色工具重名）。工具抛 `E_VALIDATION`（资料不在当前世界中、读取位置为负）时错误文字交回模型、回复继续；取消与其余失败中止本次回复。创作用例不依赖任何一家 SDK。

- `search_wiki(query, offset)`：按名称、别名和内容检索当前世界，每页 20 项。
- `read_wiki(id, offset)`：分段读取完整角色档案和设定。
- `list_stories()`：列出当前世界的剧本与分支。
- `read_story(channel_id, branch_id, offset)`：按分支血统读取幕、席位、事件和生效事实，包含作者有权查看的秘密与私聊。

路由仍要求作者身份；工具校验世界与分支归属。工具只读取，资料修改通过既有提案采纳流程，不提供应用配置工具。历史对话与提案状态随每次调用传入，Fireside 会话不依赖 SDK 临时会话 id。工具读取的服务端引文加入可引用集合，模型生成的未知来源被丢弃。

## Wiki 编辑与链接

原版前端的阅读文章直接切换为原位表单，保存或取消后恢复阅读。外部更新出现时保留草稿并阻止覆盖。选中文字后在选区端点附近显示创建入口，向屏幕内侧放置；滚动、缩放与 Escape 收起。

支持 `[[词条名]]`、`[[词条名|显示文字]]`、`[显示文字](wiki:词条ID)` 与同世界的档案 URL。名称与别名只在当前视角可见的同世界活跃词条中解析，重名不猜测，缺失目标显示文字。链接随简介、人物设定、认知、备注和事实正文一起渲染；普通关键词不自动关联。

## API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/authoring/capabilities` | 联网检索服务及可用状态 |
| GET/POST | `/worlds/{world_id}/authoring/sessions` | 世界会话列表/创建 |
| GET | `/authoring/sessions/{session_id}` | 会话、消息、提案及最近一次后台回复的状态（`latest_reply`） |
| POST | `/authoring/sessions/{session_id}/messages` | 查询或生成修改提案 |
| WS | `/ws` 的 `authoring.send` / `authoring.cancel` | 同一消息请求的后台流式回复（`30-contracts/02-realtime.md` §创作助手回复） |
| POST | `/worlds/{world_id}/authoring/generate` | 从想法、选中文字或现有词条生成 |
| GET | `/worlds/{world_id}/authoring/proposals` | 恢复世界下的近期提案 |
| GET/PATCH | `/authoring/proposals/{proposal_id}` | 查看/修改待审阅提案 |
| POST | `/authoring/proposals/{proposal_id}/apply` | 原子采纳所选变更 |
| POST | `/authoring/proposals/{proposal_id}/reject` | 拒绝提案 |
| POST | `/imports/novel` | 分块抽取小说/世界资料 |

消息支持 `mode=ask|edit`、`content`、`selected_text`、`entity_id`（修改目标）和 `context_entity_id`（仅作为选词来源上下文）；生成支持 `prompt`、`kind`、`selected_text`、`entity_id`。两者支持显式 `web_search` 和 `search_query`。联网开启时必须提供独立搜索词（1–300 字符）。

流式回复经实时连接发起（D-067）：`authoring.send{reply_id, session_id, message}` 的 `message` 与非流式接口的请求体相同（`AuthoringMessageIn`）。回复在服务端后台任务里生成，**连接断开不会取消**，只有 `authoring.cancel` 或进程退出才会停。进度帧发到这段对话的 authoring 话题：`reply.status`（`{message}`，读取资料、检索、生成和保存进度）、`reply.answer`（`{content}`，当前累计正文，客户端替换已有预览）、`reply.complete`（已保存的 `MessageResult`）和 `reply.error`（`{code, detail}`；显式停止为 `E_CANCELLED`）。增量来自引擎原生输出，经 `LoopRequest.on_output` 传递；只解析结构化结果的 `answer`（`fireside_agents.outputs.parse_partial`，与稿纸的块草稿共用），不输出原始 JSON、工具参数或思考片段。界面按稿纸同一节奏逐字铺开收到的正文（`useStreamingReveal`），正文最后一两行向下渐隐（D-070）。

生成阶段不持写锁。整份结果验证通过后，在同一短事务中保存用户消息、助手消息和待审提案，再发出 `reply.complete`；失败、超时或停止都不保存半轮消息。同一个 `reply_id` 只生成一次（客户端断线后重发安全），同一段对话同时只跑一条回复（另一条以 `E_AUTHORING_CONFLICT` 拒绝）。回复状态在服务端内存保留约十分钟：订阅时的 `reply.snapshot` 与会话详情的 `latest_reply` 让断线、刷新或换标签页后接上同一条回复；进程重启后状态丢失，客户端重读时既不在生成也没有保存，即按中断处理并把草稿还回输入框。既有非流式消息接口保持兼容。

提案包含世界 id、原始版本、来源、操作数组、状态和采纳结果。支持 `create_entity`、`update_entity`、`create_fact`、`revise_fact`、`update_world`。采纳可传 `operation_indexes`；未选变更不写入。

## 数据一致性

- 使用整个 Base Wiki 的快照摘要作为保守的乐观并发校验。
- 模型不能生成目标世界 id；目标来自已授权路由和服务端会话。
- 实体/事实/关系引用必须属于当前世界；已终止事实、已归档实体与无效关系不得被静默使用。
- 修改提案或采纳时传 `expected_revision`，避免其他页面改动提案后旧审阅界面采纳新内容。
- 同一提案的一组写入在同一事务中完成；失败时不保留部分变更。
- 查询模式强制移除模型输出中的写操作。
- 会话追加检查最后消息，避免并行响应覆盖同一段历史。

## 小说导入

复用 `RulebookImportService`、`RulebookImporter` 和现有导入审阅/恢复 API。持久 job 的 `kind` 保持 `rulebook`，`policy_snapshot.source_kind=novel` 选择专用小说抽取提示，旧作业默认仍用规则书提示。无需迁移历史导入任务。

Markdown 标题、中文章节与 Chapter/Part 标题用于章节定位；正文逐块处理，未截取长篇小说的开头充当全文。实体和事实均保存原文摘录。上传按上限读取，避免先无界读入内存。

## 搜索配置

```yaml
authoring:
  web_search:
    provider: wikipedia  # wikipedia | brave | disabled
    language: zh
    max_results: 5
    timeout_s: 15
```

Brave 密钥由 `SecretsStore` 读取 `FIRESIDE_PROVIDER_BRAVE_KEY` 或 `secrets.yaml` 的 `providers.brave`，不进入提案或日志。

HTTP 端点固定，不允许用户传任意抓取地址；禁跟随重定向，限制响应大小，过滤非 HTTP(S) 来源和含凭据的 URL。外部资料保留真实 URL、标题和摘要；服务失败或无结果时不伪造引文，也不静默以模型常识冒充联网结果。

接口依据：[MediaWiki Search API](https://www.mediawiki.org/wiki/API:Search/en)、[Brave Web Search API](https://api-dashboard.search.brave.com/api-reference/web/search/get)。
