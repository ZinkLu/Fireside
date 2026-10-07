# 05 · 横切关注点

所有包共同遵守的技术约定。它们大多落在 `fireside-kernel`（后端）与 `@fireside/domain` / `@fireside/api-client`（前端）。

## 1. 标识符与时间

| 项 | 约定 |
|---|---|
| id | 带前缀 ULID（`03-domain-model.md §2`）。`kernel.ids.new_id(prefix)`；类型别名 `ActId = NewType("ActId", str)` 等，避免把 `seat_id` 传进 `act_id` 参数 |
| 时间 | 全部 UTC，ISO-8601 带 `Z`；数据库存 ISO 字符串（SQLite 无原生类型）；`kernel.clock.Clock` 端口便于测试冻结时间 |
| 幕号 | `Act.depth` 只用于展示；程序逻辑一律用 `act_id` 与 lineage |

## 2. 金额与用量

- 账本以 **USD 微单位（整数）** 记 `cost_usd_micros`，避免浮点；`tokens_in / tokens_out` 整数。
- 展示货币由偏好决定（`preferences.currency`，缺省 `CNY`；`preferences.fx_rate` 手工设定，缺省值随发行版更新）。前端负责换算与格式化（"¥0.11"），后端只给 USD 微单位。
- 报价（Quote）与实际用量用同一单位，界面可并列显示"约 / 实际"。

## 3. 错误模型

- HTTP 层使用 RFC 9457 `application/problem+json`：`{type, title, status, detail, code, errors?[]}`；`code` 取 `30-contracts/04-errors.md` 的枚举。
- 领域层抛 `kernel.errors.DomainError(code, message, details)` 子类；错误码枚举 `ErrorCode` 与 `HTTP_STATUS_BY_CODE` 映射表作为**纯数据放在 `kernel`**（便于 AC-KER-03 在一处比对登记表），`server` 只消费该表。
- 前端 `api-client` 把 problem 转成类型化 `ApiError`，UI 按 `code` 给中文提示（术语包装表）。

## 4. 领域事件（进程内）

`kernel.events.EventBus`：同步、进程内、按类型订阅。用途：
- `store` 事务提交后发布（outbox 模式简化版：事务内收集，提交后 dispatch）；
- `server` 的 SSE 广播器订阅并转成 `30-contracts/02-sse-events.md` 的线格式；
- `insight` 订阅 `ActCommitted` 预热派生缓存（可选）。

事件清单（领域事件名 = SSE 事件名的服务端源头）：`ChannelCreated` `ActOpened` `ActCommitted` `ActDiscarded` `RunStarted` `RunProgressed` `RunAwaitingHuman` `RunSucceeded` `RunFailed` `RunCancelled` `EventAppended` `SubChannelOpened` `SubChannelClosed` `SummaryReady` `CandidateDecided` `ConflictResolved` `FactCreated` `FactTerminated` `BranchCreated` `BranchUpdated` `CanonChanged` `ReminderRaised` `UsageRecorded` `ExportReady` `ImportProgressed` `SeatChanged` `MediaAssetCreated` `MediaAssetArchived` `MediaBindingChanged` `GenerationProgressed` `GenerationSucceeded` `GenerationFailed`（后六个是世界级事件，走 `GET /worlds/{id}/stream`）。

## 5. 配置与密钥

| 内容 | 位置 | 说明 |
|---|---|---|
| 数据目录 | `$FIRESIDE_HOME`，缺省 `~/.fireside/` | 含 `fireside.db`、`blobs/`（素材，内容寻址：`sha256/<ab>/<cd>/<hex>`、`derived/`、`tmp/`）、`exports/`、`imports/`、`comfyui/`（本地生成工作流模板）、`logs/`。另含 `publications/` 固定作品快照。完整工作空间备份同时收集数据库、blobs、imports、exports、publications 并校验引用与哈希；单独 DB 备份不包含这些文件 |
| 配置 | `$FIRESIDE_HOME/config.yaml`、`config.d/*.yaml`、`./config/*.yaml`（或 `-c` / `FIRESIDE_CONFIG` 指定） | Dynaconf 按顺序合并，Pydantic 校验；含端点与策略。模型缺省、Agent 模板等界面设置存 SQLite；设置页保存的文本/媒体端点分别原子写入 `$FIRESIDE_HOME/provider-settings.yaml` 并在重启后加载，环境/显式覆盖仍优先 |
| 密钥 | `$FIRESIDE_HOME/secrets.yaml`（权限 0600）；OS keychain 后端尚未实现 | API 永不回传明文，只回传掩码与"实测可用"状态 |
| 环境变量 | `FIRESIDE_<SECTION>__<KEY>` 覆盖配置（如 `FIRESIDE_SERVER__PORT`）；`ANTHROPIC_API_KEY` 等被识别为提供方密钥 | 便于容器 / CI |
| 策略开关 | `policy.import_allow_pdf = false`（官方发行版缺省关，PRD §12.4）；`policy.parallel_limit = 2`；`policy.quote_before_run = true`；`policy.trpg_enabled`（里程碑门）；`policy.media_generation_enabled = true`（安装级：关掉即整套安装不含任何 AI 生成图像 / 音频入口，上传与绑定不受影响；给"零 AI 美术"立场的用户一个开关）；`media.max_upload_mb = 50`；`media.max_active_generations = 2` | 前端读 `GET /settings/policy` 决定入口是否显示。**优先级**：`ChannelSettings` 中同名字段若被显式设置则覆盖 `policy` 的缺省值；`allow_pdf` 与 `trpg_enabled` 是安装级开关，channel 不可覆盖 |

配置文件使用扁平策略字段 `policy.import_allow_pdf` / `policy.media_generation_enabled`；`GET /settings/policy` 的响应仍使用 `import.allow_pdf` / `media.generation_enabled` 嵌套形状，前端按响应读取。

## 6. 并发与事务

- 事务边界在组合层（`@transaction` / `transaction_scope()`，会话在 contextvar 里，D-056）；用例不开 / 不提交事务。写事务 `BEGIN IMMEDIATE` 避免 SQLite 写锁升级死锁；模型调用不得发生在写事务内。
- 后台任务在自己的事务边界内分步提交（每回合一事务），失败回滚按 run 的 seq 区间删除（草稿幕事件可删；定稿幕触发器禁止）。
- 每 branch 一个活动 run（`04-architecture.md §5.2`）；`DatabaseProcessLock` 按规范化数据库路径阻止同库的第二个服务/恢复进程。通用 `TaskRunner` 句柄仍在内存，持久状态由 run / import / export / generation 等资源各自恢复。

## 7. 缓存

| 缓存 | 键 | 失效 |
|---|---|---|
| 段蒸馏 | `(act_id, sub_channel_id \| main, model, prompt_version, content_hash)` | 草稿/定稿签名分离；内容、事件语义或提示版本变化时换键 |
| 独白 | `(蒸馏键, entity_id, model, prompt_version)` | 版本还含输出额度；同输入复用，额度或语义变化时重算 |
| 嵌入 | `(text_hash, model)` | 永不 |
| 图 / 对照 / 诊断 | `(branch_tip_act_id, 查询参数)` | tip 前移即换键 |
| 报价基线 | 按 purpose 的滑动平均 | 滚动更新 |
| 素材派生变体（缩略图 / 转码） | `(blob_ref, variant)` | 永不（内容寻址）；`clear_derived()` 可整体清空重建 |

全部可清空重建（INV-7）。

## 8. 日志、追踪与调试

- 模块使用 `logging.getLogger(__name__)`，不配置 handler、level 或文件输出；当前 `serve` 以 `log_config=None` 启动。JSON lines 落 `logs/` 是部署侧可配置的目标，现行接入示例见 `backend/README.md`。模型用量由账本记录，每次逻辑调用聚合一条（含工具循环），trace 保留请求数。
- **提示词存档**：`debug.keep_prompts = false` 缺省关；开时把完整提示词与输出存到 `logs/prompts/<run_id>/`，用于调参与地基验证；界面不暴露。
- 不做任何遥测上报（隐私立场，PRD §12.3）。

## 9. API 版本与兼容

- REST 前缀 `/api/v1`；破坏性变更升 `v2` 并并存一个次版本周期。
- 交换文档 `fireside_exchange: "1.1"`，读取端必须接受同主版本内的更高次版本。
- SQLite schema 迁移线性编号；`fireside db migrate` 幂等；升级前自动备份 `fireside.db.bak-<ts>`（不含 `blobs/`：内容寻址文件不随迁移变化，只增不改）。

## 10. 国际化与文案

- 前端所有用户可见字符串走 i18n 资源（zh-CN 首发，en 后续）；术语只允许来自 `06-glossary.md` 的"用户可见"列；禁用词表进测试。
- 后端返回的文本（提醒、降级摘要、观测句）也走模板资源，保证同一套术语。

## 11. 安全与隐私缺省

- 监听 `127.0.0.1`；改为 `0.0.0.0` 时必须设置 `FIRESIDE_SERVER__TOKEN`（Bearer）。
- 客人（P2）用邀请令牌换取短期 session，绑定席位；服务端强制 `as_seat = 绑定席位`。
- 上传文件（导入）大小与类型白名单；PDF 入口受策略开关控制。素材上传按**魔数**判 mime（白名单：png / jpeg / webp / mpeg / ogg / wav / flac），SVG 不收，图像入库前去除 EXIF / XMP（含 GPS）。
- 素材内容读取在角色视图下按绑定目标裁决（`19-media.md §4.6`）；生成时的描述快照只有作者可见。
- 导出产物落本机目录，下载走同源。

## 12. 分页与查询约定

- 列表接口统一 `?limit=&cursor=`（游标 = 末项 id，ULID 可比较）；事件流按 `(act 位置, seq)`。
- 过滤参数命名：`branch`（分支 id）、`as_of_act`（截至幕）、`as_seat`（视角席位）、`layer`、`effective=true|false`。
