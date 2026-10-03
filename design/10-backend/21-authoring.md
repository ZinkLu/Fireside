# Authoring：世界观构建

## 分层

`fireside-authoring` 持有创作会话、消息、提案与应用用例；依赖世界服务和 LLM 网关。`fireside-store` 持有 ORM、仓储和迁移；`fireside-server` 持有 REST 路由、权限、事务边界和 HTTP 搜索适配器。

模型调用复用现有网关的配置、结构化输出、重试与用量账本。调用期间不持有数据库写事务。返回内容经过领域校验后，以短事务保存为待审阅提案。

## API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/authoring/capabilities` | 联网检索服务及可用状态 |
| GET/POST | `/worlds/{world_id}/authoring/sessions` | 世界会话列表/创建 |
| GET | `/authoring/sessions/{session_id}` | 会话、消息及提案 |
| POST | `/authoring/sessions/{session_id}/messages` | 查询或生成修改提案 |
| POST | `/worlds/{world_id}/authoring/generate` | 从想法、选中文字或现有词条生成 |
| GET | `/worlds/{world_id}/authoring/proposals` | 恢复世界下的近期提案 |
| GET/PATCH | `/authoring/proposals/{proposal_id}` | 查看/修改待审阅提案 |
| POST | `/authoring/proposals/{proposal_id}/apply` | 原子采纳所选变更 |
| POST | `/authoring/proposals/{proposal_id}/reject` | 拒绝提案 |
| POST | `/imports/novel` | 分块抽取小说/世界资料 |

消息支持 `mode=ask|edit`、`content`、`selected_text`、`entity_id`（修改目标）和 `context_entity_id`（仅作为选词来源上下文）；生成支持 `prompt`、`kind`、`selected_text`、`entity_id`。两者支持显式 `web_search` 和 `search_query`。联网开启时必须提供独立搜索词（1–300 字符）。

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
