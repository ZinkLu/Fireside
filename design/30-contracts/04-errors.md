# 04 · 错误码

HTTP 响应体为 RFC 9457 problem+json，`code` 字段取下表；前端按 `code` 选择中文文案（术语包装）。

| code | HTTP | 含义 | 典型来源 |
|---|---|---|---|
| `E_VALIDATION` | 400 | 请求体不合法（附 `errors[]` 字段级信息）| 全部 |
| `E_NOT_FOUND` | 404 | 资源不存在或不可见 | 全部 |
| `E_VISIBILITY_DENIED` | 403 | `as_seat` 非该资源受众；客人越权 | channel / access |
| `E_AUTH_REQUIRED` | 401 | 非本机绑定且缺令牌 | server |
| `E_ACT_NOT_DRAFT` | 409 | 对已定稿 / 已弃稿的幕做草稿期操作（含同一草稿被重复提交时的落败方）| timeline / rehearsal |
| `E_ACT_NOT_COMMITTED` | 409 | 从草稿 / 弃稿幕开平行线或 redraft | timeline |
| `E_IMMUTABLE` | 409 | 试图改写不可变内容（fact 的语句 / 三元组、定稿幕的事件与记录、素材的出处与内容）| world / media / store |
| `E_TIP_MOVED` | 409 | 定稿时分支 tip 已不是本幕父幕 | timeline |
| `E_THEME_CONFLICT` | 409 | 主题已被更新，提交的版本号过期；保留预览草稿并提示载入最新主题 | theme |
| `E_AUTHORING_CONFLICT` | 409 | 世界观或提案已变更，需重新审阅；已处理的提案不能重复修改 | authoring |
| `E_DRAFT_EXISTS` | 409 | 分支已有草稿 | timeline |
| `E_RUN_ACTIVE` | 409 | 该分支已有活动 run，或定稿时仍有 run；素材生成作业达到每世界活动上限 | rehearsal / media |
| `E_RUN_NOT_AWAITING` | 409 | 人类出手但 run 不在等待该席位 | rehearsal |
| `E_SUMMARY_REQUIRED` | 409 | 定稿前必须有总结 | rehearsal |
| `E_PERMISSION_MATRIX` | 409 | 矩阵不允许该操作（TRPG 开幕前指令；编剧开裁定）或矩阵蕴含约束不满足 | channel |
| `E_PARALLEL_LIMIT` | 409 | 活动分支数达上限（可 `force`）| timeline |
| `E_SEAT_IN_USE` | 409 | 删除有作者事件或被受众快照引用的席位 | channel |
| `E_CANDIDATE_DECIDED` | 409 | 候选已终结（discarded 或已物化为 fact）；已采纳但未物化者可重新 adopt | curation |
| `E_CONFLICT_RESOLVED` | 409 | 冲突已裁决 | curation |
| `E_FACT_NOT_CHANNEL_LAYER` | 409 | 对世界层 fact 做 promote | curation |
| `E_PROVIDER_UNAVAILABLE` | 503 | 提供方不可达 / 无 key / 本地端点离线（附 `provider`，`modality?`）| llm / mediagen |
| `E_PROVIDER_REJECTED` | 502 | 提供方返回错误（限流、鉴权失败；`details.reason = content_policy` 时为内容策略拒绝）| llm / mediagen |
| `E_MODEL_OUTPUT_INVALID` | 502 | 受限输出校验失败且修复重试仍失败 | llm / rehearsal |
| `E_BUDGET_EXCEEDED` | 409 | 自动推进超出预算上限 | rehearsal |
| `E_INTERRUPTED` | 409（run.error）| 进程重启导致 run 中断并回滚 | rehearsal |
| `E_CANCELLED` | 409（run.error）| 用户取消 | rehearsal |
| `E_IMPORT_POLICY` | 403 | 导入源类型被策略关闭（PDF）| import |
| `E_IMPORT_INVALID` | 400 | 交换文档 schema 校验失败（附路径）| import |
| `E_EXPORT_ACTIVE` | 409 | 导出仍在排队或生成，暂不可删除 | export |
| `E_STORAGE_LOCKED` | 409 | 此数据库已有服务或恢复进程在使用 | store / cli |
| `E_PUBLICATION_DUPLICATE` | 409 | 相同内容已保存为这个作品的版本 | publications |
| `E_PUBLICATION_WITHDRAWN` | 409 | 版本已撤回，不再接受新取用；既有游戏保留 | publications |
| `E_EXPORT_FAILED` | 500 | 渲染失败（附 renderer）| export |
| `E_WORLD_IN_USE` | 409 | 删除仍有剧本的世界 | world |
| `E_PAYLOAD_TOO_LARGE` | 413 | 上传超过大小限制（导入 `max_upload_mb`；素材 `media.max_upload_mb`）| server / import / media |
| `E_MEDIA_UNSUPPORTED` | 415 | 素材类型不在白名单（按魔数判定；SVG 不收）或生成产物 mime 未知 | media / mediagen |
| `E_MEDIA_IN_USE` | 409 | 删除 / 清除被画像、头像、绑定或画风引用的素材（附 `references`）| media |
| `E_MEDIA_POLICY` | 403 | 安装级策略 `media.generation_enabled=false` 时发起生成 | media |
| `E_MEDIA_CONTENT_MISSING` | 404 | 素材记录存在但文件已丢失（`doctor` 可定位）| media / store |
| `E_INTERNAL` | 500 | 未分类 | 全部 |

**客户端本地错误**（不经网络，前端 `ApiError` 的补集，`C_` 前缀避免与服务端码混淆）：`C_NETWORK`（无法连接）、`C_TIMEOUT`、`C_PARSE`（响应不是合法 problem+json / JSON）、`C_DRAFT_OUTDATED`（本地编辑草稿的起点已过期：档案已在别处更新，前端不发写入请求）。它们同样要有中文文案。

规则：
- 同一错误码在所有端点含义一致；新增错误码必须登记于此并补前端文案。
- 前置条件类错误（409）同时出现在 `ActDetail.capabilities.blockers` 中，供前端预先灰置按钮并给出原因。
- 面向用户的文案不得包含技术词（`06-glossary.md §7`），例如 `E_TIP_MOVED` 显示为"这一幕所在的平行线已经往前走了，请回到最新一幕"。
