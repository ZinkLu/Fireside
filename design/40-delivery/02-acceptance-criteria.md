# 02 · 验收标准（Acceptance Criteria）

> 本表是持续保留的验收要求，不是待办清单；已实现的要求仍用于回归，不能因条目存在就视为未完成。当前可运行的检查见[验证矩阵](03-verification-matrix.md)，已确认尚未满足的项见[实现状态](06-implementation-audit.md)。工具替代只要验证同一性质即可；接口与类型示例应结合现行实现约定阅读。Foundry 相关条目保留为后续范围，不纳入本轮验收。

编号 `AC-<模块>-nn`。每条写成 Given / When / Then，可由测试或人工演示判定。`P2` 是原规划阶段标签，不代表当前尚未实现。模块文档第七节只**引用**这里的编号并补充更细的测试用例（`T-<模块>-nn`），不新增 AC。

模块代码：KER kernel · LLM llm · MGN mediagen · WLD world · TLN timeline · CHN channel · MEM memory · REH rehearsal · CUR curation · INS insight · EXP export · IMP import · MED media · ADJ adjudication · ACC access · STO store · SRV server · CLI cli · FE-* 前端界面。

## kernel（KER）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-KER-01 | 任一前缀 | `new_id("act")` | 返回 `act_` + 26 位 ULID；把 `SeatId` 传给要 `ActId` 的函数在静态类型检查中报错（当前工具为 Pyrefly） |
| AC-KER-02 | 用例内发布领域事件 | 事务回滚 | 订阅者未收到；事务提交后才收到 |
| AC-KER-03 | 全部 `DomainError` 子类 | 映射到 HTTP | 每个错误码在 `04-errors.md` 有登记且映射表完整（测试枚举比对）|

## llm（LLM）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-LLM-01 | 配置了 Anthropic key | `POST /settings/providers/anthropic/test` | 返回 `ok`、延迟；无 key 返回 `E_PROVIDER_UNAVAILABLE` |
| AC-LLM-02 | 总结 Agent 的有效模型按 D-057 配为 model-X（模板/档案覆盖及缺省槽位） | 以 `purpose=summary` 调用 | 请求发往 model-X；账本新增一条含 channel / act / run / purpose 的记录 |
| AC-LLM-03 | `FIRESIDE_MODEL=test` | 任意 purpose 调用 | 离线返回按 purpose 的脚本化确定性输出；账本成本为 0 |
| AC-LLM-04 | 要求结构化输出 | 模型返回不合 schema | 一次修复重试；仍失败抛 `E_MODEL_OUTPUT_INVALID`，不返回部分结果 |
| AC-LLM-05 | 注册本地 OpenAI 兼容端点 | ping / 调用 | 可用性正确；价格 0；离线时 `E_PROVIDER_UNAVAILABLE` 且附 provider 名 |
| AC-LLM-06 | 一个 ActPlan 与上下文规模估计 | `quote()` | 返回按 purpose 分项估价与合计；有 ≥ 5 条历史时 `basis = history` |
| AC-LLM-07 | PUT 了 key | GET providers / 查看日志 | GET 只见掩码；`secrets.yaml` 权限 0600；日志全文不含 key |
| AC-LLM-08 | 提供方 429 | 调用 | 指数退避重试 ≤ 3 次；仍失败 `E_PROVIDER_REJECTED` |

## world（WLD）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-WLD-01 | 空库 | 建世界、建人物（含档案）、建地点 | 可查、可改；删除实体变为 `archived` 而非消失 |
| AC-WLD-02 | 世界层 f1（无终止）；channel 层 f2 出生于分支 A 第 3 幕；世界层 f3 在分支 A 第 5 幕被 `event` 终止；世界层 f4 被 `act_id = null` 的 `retract` 终止。分支 B 从第 2 幕分岔（不含 A 的第 3、5 幕）| `effective_facts(B 第 6 幕)` / `effective_facts(A 第 6 幕)` | B：含 f1、f3；不含 f2（出生幕不在血统）、f4（全局终止）。A：含 f1、f2；不含 f3、f4 |
| AC-WLD-03 | 世界层 fact f | `revise(f, 新语句)` / `retract(f)` | 新 fact `revision_of = f`；f 获 `revision` 终止（null）；retract 得 `retract` 终止；f 语句本身未变 |
| AC-WLD-04 | 两条 `located_in` 同主语不同宾语区间重叠 | `GET /worlds/{id}/graph?branch=` | `conflicts[]` 含该对；状态边带生效区间，事件边带幕 |
| AC-WLD-08 | 世界含一条 secret 边（known_by 不含张三）、一条张三 `believes` 为假的边 | `GET /worlds/{id}/graph?branch=&as_seat=张三` | secret 边不出现；张三的 believes 边出现且 `own=true`；`conflicts[]` 不含信念与真值的相抵；`event_edges` 只含受众含张三的事件；全知图两条边都在且 `modality` 区分 |
| AC-WLD-05 | 任一 fact | 尝试改 `statement` / `structured` | 拒绝；只允许改 `knowledge` / `presentation` / `tags` |
| AC-WLD-06 | 三条 fact：common；secret known_by=[A]；secret known_by=[B] | `facts_known(A)` | 恰含前两条 |
| AC-WLD-07 | 世界 W 有剧本 | `DELETE /worlds/W` | `E_WORLD_IN_USE` |

## timeline（TLN）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-TLN-01 | 分支 tip = X | `open_draft` | 草稿 parent = X，depth = depth(X)+1；再次 open_draft → `E_DRAFT_EXISTS` |
| AC-TLN-02 | 同一草稿被两个请求并发提交 | `commit` ×2 | 恰一成功；落败方 `E_ACT_NOT_DRAFT`。另：直接把分支 tip 改到别处后再提交（模拟外部篡改）→ `E_TIP_MOVED`（条件更新 `UPDATE branches SET tip=? WHERE id=? AND tip=?` 的纵深防御）|
| AC-TLN-03 | 定稿幕 X 有 1000 条事件 | `branch_from(X)` | O(1)：不复制事件；新分支 tip = X |
| AC-TLN-04 | 定稿幕 X（有后代） | `redraft(X)` | 新分支 tip = X.parent；草稿方向预填 X 的方向；X 与后代不变 |
| AC-TLN-05 | 随机生成的幕树 | `lineage` / `fork_point` | 满足定义（属性测试 ≥ 1000 例）|
| AC-TLN-06 | 两条分支 | `PUT canon` | 只改指针；原正传变番外（派生），无数据移动 |
| AC-TLN-07 | 活动分支数 = 上限 | `POST branches` | `E_PARALLEL_LIMIT`；`?force=true` 成功 |

## channel（CHN）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-CHN-01 | 矩阵 `preset=trpg` | PUT `director_channel=on` | `E_PERMISSION_MATRIX`；`preset=screenwriter` 关旁白允许；`custom` 遵守蕴含约束 |
| AC-CHN-02 | 幕在场 {A,B}，驱动席 D；私聊 {A,C} | 主公屏事件 / 私聊事件写入 | 前者受众 = {A,B,D}；后者 = {A,C}；受众列不可变 |
| AC-CHN-03 | 同幕交替写主公屏与子 channel | 读 seq | 严格递增、无重复、跨 scope 全序 |
| AC-CHN-04 | 上述事件 | `visible_events(B)` | 不含私聊事件；`visible_events(A)` 含；作者视图全含 |
| AC-CHN-05 | 编剧矩阵 | Agent 输出 `request_sub_channel` | 产生 `request` 事件，受众仅驱动席；Agent 不能直接创建子 channel |
| AC-CHN-06 | 私聊 {A,C} 有 5 条事件 | `close` | 生成 `degraded_summary` 事件，文本 ∈ 模板 × 词表；不含任一私聊事件文本的 ≥ 6 字子串；受众 = 在场 + 驱动席 |
| AC-CHN-07 | 席位由 Agent 占据且已有事件 | 改为 human / vacant | 历史事件不变；发布 `SeatChanged` |
| AC-CHN-08 | 幕已定稿 | 直接 SQL UPDATE / DELETE 其事件 | 数据库 RAISE |
| AC-CHN-09 | 新建 channel | 读席位 | 存在 `role=driver` 的席位，占据者为 owner |

## memory（MEM）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-MEM-01 | 确定性蒸馏替身 | `hydrate(S, X, seq)` 调用两次 | 字面相同 |
| AC-MEM-02 | 随机拓扑（≥ 3 角色、≥ 2 私聊、≥ 5 幕） | 对每个非成员席位 hydrate | 输出不含任何私聊事件文本（属性测试 ≥ 500 例）|
| AC-MEM-03 | 分支 A 已蒸馏第 1–8 幕；从第 8 幕开分支 B | B 的草稿 hydrate | 第 1–8 幕段 0 次蒸馏调用（缓存命中）|
| AC-MEM-04 | 混合两个 sub_channel 的事件列表 | 构造 `Segment` | 抛错 |
| AC-MEM-05 | context_window 小于全部内容 | hydrate | 档案、已知设定、信念、本幕原文与分段记忆按预算装填；先降级远近记忆与非自身设定，本幕仍超预算时按完整事件边界压缩早期事件并保留末条，标记 `current_act_compacted`；无法缩减时明确 `over_budget`，不静默裁切事件文本；计数包含完整序列化与独白，历史原文补充仅使用剩余预算 |
| AC-MEM-06 | 4 角色共 6 段 | 全部 hydrate | 蒸馏调用 6 次（按段），独白调用 ≤ 4 × 6 且按角色缓存 |
| AC-MEM-07 | 角色 A 的 initial_beliefs 与一条 secret(known_by=[B]) | hydrate(A) | 含 beliefs；不含该 secret |

## rehearsal（REH）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-REH-01 | 分支有 tip | `POST /branches/{id}/acts` | 201，`ActDetail.reminders` 已含事前提醒 |
| AC-REH-02 | 3 个 Agent 席位，plan 2 轮 | `POST runs` | 6 回合，每回合先 hydrate 再 take_turn；每条事件 `run_id` 正确；SSE `run.progress` 6 次 |
| AC-REH-03 | 编剧矩阵 | run | 每个在场 Agent 席位一个 director 子 channel + 一条幕前指令；Actor 上下文**不含**方向原文。TRPG 矩阵：无 director 子 channel，方向以旁白事件公开 |
| AC-REH-04 | 演出第 4 回合模型失败，或演出完成后总结失败（替身分别注入）| run | 演出失败：回滚本 run 已写事件，保留开跑前事件、方向、草稿与账本；总结失败：保留演出事件与账本，允许单独重生成总结。两者均为 `failed`，`error.stage` 分别为 `perform` / `summary`（D-033） |
| AC-REH-05 | 席位 B 为人 | 轮到 B | run `awaiting_human`，SSE 只推给 B 与作者；`human-turn` 写事件并继续；`skip` / `let_agent` 各生效 |
| AC-REH-06 | run 完成 | 总结 | 三项齐全；每个候选含 `gate1_reason`、`author_role`、`default_layer`、`source_event_ids`；`facts_invoked` 写入 |
| AC-REH-07 | 草稿有总结、tip 未动、无 run | `commit` | 成功；随后 PATCH 该 ActRecord 被拒 |
| AC-REH-08 | 开跑前 | `quote` | 返回 Quote；run 后 `run.usage` == 账本按 run_id 合计 |
| AC-REH-09 | 方向文本含 `「…」他说` | PATCH act | `looks_like_dialogue = true`；不拒绝保存 |
| AC-REH-10 | `axis = life` | `directions/suggest` | 2–3 条沿"杀 / 不杀"轴取值的方向；无 axis → `E_VALIDATION` |
| AC-REH-11 | 驱动席为 Agent，预算 X | `advance {acts: 3}` | 逐幕：方向 → run → 总结 → （auto_commit）定稿；累计超 X 停止并 `E_BUDGET_EXCEEDED`；每幕前推送报价 |
| AC-REH-12 | 分支 A 有活动 run | 再对 A 开 run | `E_RUN_ACTIVE`；对分支 B 开 run 成功并发 |
| AC-REH-13 | 草稿有事件与总结 | `redo` | 事件 / 总结 / 候选 / 子 channel 清空；方向与在场保留 |
| AC-REH-14 | TRPG 矩阵，Agent 输出 `check_request` | run | 调用裁定端口；过程事件（裁定子 channel，受众驱动席）+ 结果事件（主公屏）|

## curation（CUR）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-CUR-01 | 候选证据事件作者分别为 driver / seat(agent) / seat(human) / importer | `default_layer` | world / channel / channel / world；用"调用即失败"模型替身运行 → 无调用 |
| AC-CUR-02 | 草稿期 adopt → commit；定稿后 late adopt | 查 fact | 前者 `born_act_id = 该幕`；后者出生于目标分支草稿（或自动开的整理草稿）|
| AC-CUR-03 | 候选 `李四 located_in 城外`，既有生效 `李四 located_in 雾郡` | 检测 | `Conflict(structural)`；0 次模型调用 |
| AC-CUR-04 | 开启语义冲突；候选与既有文本矛盾 | 检测 | `Conflict(semantic)` 附 `existing_fact_id`；关闭时不产生 |
| AC-CUR-05 | 冲突 | resolve 三选一 | take_new：新 fact + 既有 `resolution` 终止（act=本幕）；keep_existing：候选 discarded；both_as_claim：候选 discarded、无新 fact、原事件保留 |
| AC-CUR-06 | 分支 B 有 / 无草稿 | `pick(f, B)` | 新 channel 层 fact `provenance=picked`；无草稿时自动开整理草稿并在响应中返回 |
| AC-CUR-07 | channel 层 fact f（分支 A）| `promote(f)` | 世界层新 fact；f 获 `retract` 终止；分支 B 的 effective_facts 含新 fact |
| AC-CUR-08 | 线头 Annotation | hydrate 任一席位 / 模组导出 | 都不含 |

## insight（INS）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-INS-01 | 在场 {周衡, 李四}，生效 `周衡 hostile_to 李四`（第 7 幕）；张三持钥匙、钥匙 8 幕未提 | 开草稿 | 提醒 `co_presence_relation`（文本含"第七幕"）与 `suspended_item` 各一 |
| AC-INS-02 | 总结候选提及"钥匙" | 事后提醒 | `related_history` 指向第 3 幕的 fact |
| AC-INS-03 | 两分支分岔于第 8 幕，各推到 12 / 11 | `compare` | `fork_act_id` 正确；`per_depth_diff` 覆盖 9–11；终态 / 独占 / 命运三块非空；响应头 `X-LLM-Calls: 0` |
| AC-INS-04 | 同上 | `diagnostics.decay` | 与 compare 的逐深度计数一致 |
| AC-INS-05 | 实体别名 "张师傅" 在第 10 幕出现 | suspension | `last_referenced_depth = 10`；阈值改 3 后过滤结果随之变化 |
| AC-INS-06 | fact 出生第 5 幕，之后无 `facts_invoked` 且无主宾同现 | dead facts | 含该 fact，`suspended_for = tip − 5` |
| AC-INS-07 | TRPG 桌外 3 条发言 | `ooc_signals` | 每条 tag ∈ {stuck, bored, confused, meta}，附原文 |
| AC-INS-08 | 任一诊断响应 | 检查 schema | 无字段名匹配 `/score\|rating\|grade\|rank\|quality/i` |
| AC-INS-09 | 4 条分支（P2） | `fold` | 路径图节点带频次；断言改写为条件句；仅第三步有模型调用 |

## export（EXP）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-EXP-01 | 世界层 `守卫 located_in 门口`；分支上 event 终止之 | 导出模组 | 守卫仍在门口；golden 文件比对 |
| AC-EXP-02 | 分支含私聊与桌外事件 | 导出剧本 | 事件按 (act, seq)；私聊为"私下"场次；桌外缺省不含；`terminated_at_depth` 正确 |
| AC-EXP-03 | 任一导出 | schema 校验 | 通过 `exchange-1.1.schema.json`；每条 fact `id` 可在库中找到 |
| AC-EXP-04 | 交换文档 | 渲染 markdown / html | 模组：boxed / GM notes 分层；剧本：场次页；HTML 带打印样式 |
| AC-EXP-05 | `prose_polish=false` | 导出 | 0 次生成模型调用；开时仅 `render_prose` purpose，且文档 `provenance_note` 标注 |
| AC-EXP-06 | P2 | 导出 foundry | `module.json` + `packs/`（JournalEntry / Actor）通过 Foundry 清单校验 |
| AC-EXP-07 | 世界含上传与生成两种素材 | 导出 `json` / `bundle` / `foundry` | `json` 只有清单；`bundle` 内每个文件 sha256 = 文件名且去重；`foundry` 缺省不含生成素材；`include_media=none` 的内容层与 `all` 逐字节一致 |

## import（IMP）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-IMP-01 | 模组 JSON | 加载为新世界 | id 重映射；`provenance.kind=import`；重复加载同一文档到同一世界不产生重复 |
| AC-IMP-02 | 来自"守卫已死"演出的模组 | 加载后开桌 | 守卫在门口；无旧 event |
| AC-IMP-03 | Markdown 规则书 | 导入 | 分块提取 → `ImportItem(proposed)` → `accept all` → 世界层 fact（`author_role=importer`）；进度 SSE |
| AC-IMP-04 | `allow_pdf=false` | 上传 PDF | `E_IMPORT_POLICY`；开启后可解析 |
| AC-IMP-05 | 加载到既有世界 | 有同名实体与单值冲突 | 实体合并；冲突项 `conflicted` 待人审 |
| AC-IMP-06 | P2 剧本文本 | 导入 | 重建 channel + 幕 + 受众 + 信念；输出"无法解释的转折"自检列表 |
| AC-IMP-07 | 含素材的 bundle / 只有清单的 json | 加载模组 | bundle：素材还原、同 sha256 共用 blob、`provenance.kind=imported` 且 `origin` 保留原出处、绑定目标已重映射；json：`stats.assets_missing` 计数，世界与 fact 正常落库 |

## media（MED）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-MED-01 | 一张 PNG（含 EXIF） | 上传两次 | 第一次 `201`；第二次 `200` 同 id；`blobs/` 只有一份；入库内容无 EXIF |
| AC-MED-02 | 声明 `image/png` 实为 SVG；或超过 `media.max_upload_mb` | 上传 | `415 E_MEDIA_UNSUPPORTED`；`413 E_PAYLOAD_TOO_LARGE`；均不落盘 |
| AC-MED-03 | 素材与目标 | 绑定 | 非法 `(target, slot)` → `400`；`fact` 目标带 `knowledge` → `400`；缺省 `knowledge` 按槽位为 common；单槽位第二次绑定替换前者并发 `binding.changed(old, new)`；`gallery` / `illustration` 可多条 |
| AC-MED-04 | 随机绑定 × 随机 `knowledge`（与 fact 同一生成器）| 以 `as_seat` 列表 / 取内容 | 可见集合 == 画像 ∪ `known()` 为真的绑定 ∪ 所属 fact 在 `facts_known` 内的插图；其余 `403`；被终止 fact 的插图在那条线上不可见；`MediaAssetRestricted` 无描述快照 |
| AC-MED-05 | 素材被画像 / 头像 / 绑定 / 画风引用 | `DELETE ?purge=true` | `409 E_MEDIA_IN_USE` 且 `references` 列全；解除后成功；`media gc` 回收文件 |
| AC-MED-06 | 人物有公共与秘密两种 fact | `prompt-draft(polish=false)` | 0 次模型调用（`X-LLM-Calls: 0`）；描述不含任何 secret fact 文本；`polish=true` 恰 1 次 `media_prompt` |
| AC-MED-07 | `FIRESIDE_MODEL=test` | 生成 2 张画像 | 作业 `succeeded`；2 条素材 `provenance.kind=generated` 含模型与描述快照；账本 1 条 `job_id` 匹配、`modality=image`；`PATCH provenance` → `409 E_IMMUTABLE` |
| AC-MED-08 | 作业 `running` 时进程被杀 | 重启 | 作业 `failed(E_INTERRUPTED)`；孤儿文件被 `doctor` 报出并可 `gc` |
| AC-MED-09 | 已定稿的幕 | 绑定场景图 | 成功；`acts` / `events` 行未变 |

## mediagen（MGN）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-MGN-01 | 路由 `portrait → model-X` | 以 `purpose=portrait` 生成 | 请求发往 model-X；账本一条含 `world_id` / `job_id` / `modality=image` |
| AC-MGN-02 | `FIRESIDE_MODEL=test` | 同一描述生成两次 | 字节相同；成本 0；账本有记录 |
| AC-MGN-03 | 提供方内容策略拒绝 | 生成 | 不重试；`E_PROVIDER_REJECTED(reason=content_policy)`，`provider_message` 已脱敏 |
| AC-MGN-04 | 模型不支持负面描述 / 尺寸越界 | 生成 | 负面描述被丢弃并记 warning；越界 → `400 E_VALIDATION(option)`，不发请求 |
| AC-MGN-05 | 注册本地 ComfyUI | `list_models` / 生成 / 离线 | 工作流登记为 `local`、价格 0；`prefer_local` 时被选中；离线 → 回退链或 `E_PROVIDER_UNAVAILABLE(modality)` |
| AC-MGN-06 | 单价表 | `quote` | 图像按张 × 单价；音频按秒；未知价格 → `cost_unknown=true` 且不阻塞 |

## adjudication（ADJ）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-ADJ-01 | 种子 RNG | 两次相同 `CheckRequest` | 相同 `CheckResult`；缺省 d20 引擎输出 roll / total / success / margin |
| AC-ADJ-02 | TRPG run | 一次裁定 | 过程事件受众 = {驱动席}；结果事件受众 = 在场 + 驱动席 |
| AC-ADJ-03 | 编剧矩阵 | `check_request` | 拒绝并记 `E_PERMISSION_MATRIX`（run 继续）|

## access（ACC）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-ACC-01 | 缺省配置 | 请求 | owner 无需登录；绑定 `0.0.0.0` 且无 token → 启动拒绝 |
| AC-ACC-02 | `as_seat=张三` | screen / stream / sub-channels / facts | 只含受众含张三的事件；无方向 / 总结 / 候选 / 冲突 / 提醒 / 批注；secret 不含张三的 fact 不返回 |
| AC-ACC-03 | 客人 session 绑定席位 B（P2）| 请求 `as_seat=A` | 被忽略，按 B 过滤；访问非成员子 channel → 403 |
| AC-ACC-04 | 邀请（P2）| 过期 / 二次 claim | 均失败 |

## store（STO）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-STO-01 | 旧 schema | `migrate` 两次 | 第二次无变化；升级前生成 `.bak-<ts>` |
| AC-STO-02 | committed 幕 | UPDATE / DELETE events、act_records、fact(born) | RAISE |
| AC-STO-03 | 插入无受众的事件 | | 约束失败 |
| AC-STO-04 | 1000 条 fact | FTS 查询 / 向量检索 | 返回；`sqlite-vec` 缺失时走进程内检索且结果一致 |
| AC-STO-05 | 两个并发写用例 | | 无 `database is locked` 崩溃（`BEGIN IMMEDIATE` + busy_timeout）|
| AC-STO-06 | 进程在 run 中被杀 | 重启 | run `failed(E_INTERRUPTED)`，其事件已回滚 |
| AC-STO-07 | 清空全部缓存表 | 重算 | 与清空前一致（确定性替身）|

## server（SRV）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-SRV-01 | 运行中的服务 | schemathesis 全端点 | 无 5xx、响应符合 schema |
| AC-SRV-02 | 任一 409 前置错误 | 对比 `ActDetail.capabilities.blockers` | 一致 |
| AC-SRV-03 | SSE 断线 | 携 `Last-Event-ID` 重连 | 补发缺失事件；`as_seat` 过滤生效 |
| AC-SRV-04 | 构建后的 SPA | 访问 `/` 与 `/api/v1/health` | 均正常；深链路由回退到 index |
| AC-SRV-05 | 长任务 | POST | 202 + 任务资源；`cancel` 生效 |
| AC-SRV-06 | OpenAPI 文档 | 扫描字段名 | 无 `score / rating / grade / rank / quality` |

## cli（CLI）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-CLI-01 | 全新安装 | `fireside serve --open` | 服务起、浏览器开、书房可见 |
| AC-CLI-02 | | `fireside doctor` | 数据库 / 密钥 / 本地模型 / 磁盘 检查表 |
| AC-CLI-03 | 无任何 key | `fireside demo`（安装示例并打开首幕）→ 在舞台点"继续推演" | 离线模型走通一幕并定稿；再次执行 `demo` 幂等（返回既有 id） |
| AC-CLI-04 | | `fireside export module <world>` / `import module <file>` | 与 API 同产物 |
| AC-CLI-05 | 示例世界 | `fireside bench foundation --acts 12` 及独立 `hydration-fidelity` 对照 | foundation 记录两线衰减、角色语言距离与上下文长度；hydration 对照比较逐回合重建的完整可见原文与生产 hydrate，不是 SDK 持续会话。报告保存来源与费用；离线跑通、距离指标和输入完整均不等于真实叙事质量通过 |

## 前端（FE）

| 编号 | Given | When | Then |
|---|---|---|---|
| AC-FE-SHELL-01 | 任一 URL | 加载 | 路由解析到对应页；`viewMode` 在会话内保持 |
| AC-FE-SHELL-02 | SSE `usage.updated` | | 顶栏累计与字符数实时变化 |
| AC-FE-SHELL-03 | i18n 资源 | 禁用词测试 | 0 命中（含例外白名单审核）|
| AC-FE-SHELL-04 | 切主题 / 改头像 | 刷新 | 恢复；有保存反馈 |
| AC-FE-STUDY-01 | 两个世界各有剧本 | 书房 | 按世界分组；显示进度 / 累计 / 命门数 |
| AC-FE-STUDY-02 | 未安装示例 | 点"开局" | 安装并进入舞台首幕 |
| AC-FE-STUDY-03 | 新故事 | 三步向导 | 选世界 → 选写法（跑团按策略灰置）→ 摆席位 → 进入舞台 |
| AC-FE-STAGE-01 | 舞台 | SSE 追加事件 | 按 (act, seq) 插入；不重复 |
| AC-FE-STAGE-02 | 席位 | 点席位 | 换成我来演 / 交给 Agent / 查看档案 |
| AC-FE-STAGE-03 | 驱动席输入 | 切粒度、输入台词样文本 | 灰字提示与一键改写；按钮上显示报价 |
| AC-FE-STAGE-04 | 事前提醒 | 知道了 / 这幕用它 | 卡片消失 / 方向追加提示 |
| AC-FE-STAGE-05 | 作者视图有私聊 | 展开 | 私下内嵌显示；降级摘要以舞台提示样式在稿纸上 |
| AC-FE-STAGE-06 | 总结 | 浮层 | 三栏；候选 此 / 世 标记与决策；冲突两侧选择；定稿 / 分线 |
| AC-FE-STAGE-07 | 角色视图轮到我 | | 出手托盘；提交后继续 |
| AC-FE-STAGE-08 | run 失败 | | 按 `error.stage` 反馈：演出失败说明本次演出已回滚、方向保留；总结失败说明演出保留并提供单独重生成总结入口，不提示已回到开跑前 |
| AC-FE-LINES-01 | 有分岔的时间线 | 平行线页 | 正传墨线、平行靛线、番外虚线、过场折叠、命门印 |
| AC-FE-LINES-02 | 节点 | 弹层 | 回看 / 回到这里换一条路（注明不删）|
| AC-FE-LINES-03 | 两条活动线 | 页脚与按钮 | ×2 说明、累计与平行线花费、推进按钮报价 |
| AC-FE-COMPARE-01 | 对照 | | 逐幕差异条数（观测句）|
| AC-FE-COMPARE-02 | | | 终态 / 独占事件 / 命运三块 |
| AC-FE-COMPARE-03 | 独占事件的设定 | 捡回正传 | 调用 pick；状态回显 |
| AC-FE-COMPARE-04 | | 定正传 | 调用 canon；另一条标番外 |
| AC-FE-WORLD-01 | 世界页 | 列表 | 层标记（属于世界 / 只属于这次）、谁知道、来源幕 |
| AC-FE-WORLD-02 | 只属于这次的设定 | 收进世界 / 修订 / 撤回 | 调对应接口并刷新 |
| AC-FE-WORLD-03 | | 关系图 | 节点 / 状态边（区间）/ 事件边；冲突高亮 |
| AC-FE-WORLD-04 | | 内嵌观测 | "悬置 N 幕""从未产生后果"句式 |
| AC-FE-INSIGHT-01 | 诊断页 | | 五项以观测句呈现；无任何评分 UI |
| AC-FE-INSIGHT-02 | 观测项 | 点击 | 定位到来源幕 / 设定 |
| AC-FE-EXPORT-01 | 导出页 | 选投影与格式 | 预览 |
| AC-FE-EXPORT-02 | | 下载 | JSON / Markdown 文件 |
| AC-FE-EXPORT-03 | 预览 | 打印 | 打印样式（分层排版）|
| AC-FE-SETTINGS-01 | 设置·写法 | 切跑团（若策略允许）| 幕前指令自动关死并提示 |
| AC-FE-SETTINGS-02 | 席位 | 加 / 换 / 空席 | |
| AC-FE-SETTINGS-03 | 花费与模型 | 钥匙与本地模型为全局设置的只读摘要（掩码 + 实测状态 + 跳转）；Agent 模板/档案覆盖与三个缺省模型槽位按 D-057 分工；并行上限 / 报价开关为剧本级设置 | 对应作用域的设置生效；跳转后在全局设置换 key / 实测并回显掩码 |
| AC-FE-SETTINGS-04 | 出口 | 导出剧本 / 模组 | 跳导出页 |
| AC-FE-IMPORT-01 | 上传模组 JSON | | 新世界出现在书房；可开桌 |
| AC-FE-IMPORT-02 | 上传规则书 | | 进度；审阅列表；全部接受 |
| AC-FE-VIEW-01 | 切换到角色视图 | 网络请求 | 全部带 `as_seat`；SSE 重连带参数 |
| AC-FE-VIEW-02 | 角色视图 | 界面 | 横幅常驻；方向 / 总结 / 平行线 / 对照 / 批注隐藏；本人受众范围内的私聊原文可见，非成员私聊原文不可见，仅可见受众包含本席位的降级摘要 |
| AC-FE-VIEW-03 | 退出 | | 恢复作者视图与数据 |
| AC-FE-THEATRE-01 | 剧场（P2）| | 全屏舞台呈现对白 / 旁白 |
| AC-FE-THEATRE-02 | | 认领角色 | "我所知"面板只含可见设定与记忆 |
| AC-FE-THEATRE-03 | | 行动 / 私聊 | 走 human-turn 与子 channel 接口 |
| AC-FE-THEATRE-04 | 刷新 / 重进 | | 进度恢复（服务端本就持久）|
| AC-FE-MEDIA-01 | 世界·素材页签 | 上传 / 浏览 | 网格显示缩略图、出处徽章、挂载处；重复文件提示；音频卡显示时长 |
| AC-FE-MEDIA-02 | 生成对话框 | 从设定生成描述 → 改参数 → 生成 | "不花钱"标注；报价随参数变化；进度卡；失败文案按 `reason`；策略关闭时无入口 |
| AC-FE-MEDIA-03 | 素材 | 设为画像 / 挂到幕 | 席位卡与 `ScenePlate` 出现；取下即消失 |
| AC-FE-MEDIA-04 | 角色视图 | 进入舞台 / 关系图 | 只见 `known()` 为真的素材；库存与标为 secret 且不含我的绑定不出现在任何 DOM 中；关系图为"我所知道的关系" |
| AC-FE-SETTINGS-05 | 设置·模型分配 | 图像与音频模型 | 按模态过滤模型；本地优先开关；媒体提供方在「模型服务」带 `kinds` 标记并可实测 |
