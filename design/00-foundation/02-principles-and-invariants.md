# 02 · 模块拆分原则与系统不变式

## 1. 模块拆分原则

以下原则决定了 `10-backend/` 与 `20-frontend/` 中每一个包的边界。评审一个模块划分是否合理，就拿这张表逐条对。

| # | 原则 | 含义 | 机械校验手段 |
|---|---|---|---|
| **A1** | **按限界上下文拆包** | 一个包 = PRD 概念模型中的一个上下文（世界、Channel、版本线、推演……），包内共享一套统一语言；上下文之间只通过 id 与显式端口交互 | 包清单与 `03-domain-model.md` 的上下文地图一一对应 |
| **A2** | **依赖单向、无环、可校验** | 允许的依赖边在 `04-architecture.md` 中画成图，后端用 `backend/tests/test_architecture.py` 的 AST 检查，前端按其架构检查约束 | 本地架构测试 + prek 钩子 |
| **A3** | **领域纯净** | 领域包（`world` `timeline` `channel` `memory` `rehearsal` `curation` `insight` `export` `import` `adjudication` `access`）不做 IO：不 import 数据库驱动、HTTP 客户端、文件系统。IO 通过端口（`Protocol`）注入 | AST 架构测试禁止领域包 import `sqlite3` / `httpx` / `sqlalchemy` 等 |
| **A4** | **端口与适配器** | 领域包定义"我需要什么"（repository、agent、clock）与"我提供什么"（application service）。适配器集中在 `store`（持久化）、`llm`（模型）、`server`（HTTP）三处 | 每个模块文档第三节列出端口 |
| **A5** | **跨上下文引用一律用 id** | 不在一个包里 import 另一个包的实体类型做字段；`Event.act_id` 是字符串，不是 `Act` | 类型检查 + 架构测试 |
| **A6** | **写模型不可变，派生可重算** | 幕定稿后其事件、方向、总结、席位快照全部只读；一切统计（诊断、图、对照、蒸馏）都是从不可变记录派生的、可删除重建的缓存 | 数据库触发器 + 缓存键含 `act_id` |
| **A7** | **配置优于分叉** | 编剧 / TRPG 之别只允许出现在**一张**预设表里；其余代码读矩阵字段，不读模式枚举 | 架构测试：`Mode` 枚举只允许在 `channel/permissions/presets.py` 与 DTO 中出现 |
| **A8** | **契约先行** | REST / 实时连接 / 交换格式先写进 `30-contracts/`，服务端实现产出 OpenAPI，前端客户端由 OpenAPI 生成；三者漂移在提交前由 `pnpm check:api` 报错 | OpenAPI 快照与生成类型 diff 由 `pnpm check:api` 本地校验；schemathesis 待接入 |
| **A9** | **可见性由服务端裁决** | 角色视图不是前端过滤，而是同一个 `visible_events()` 函数同时服务 hydration 与 UI；前端在角色视图下只请求 `as_seat=` 版本的数据 | 契约测试 + 端到端测试 |
| **A10** | **观测不评判** | 任何 API 响应、任何界面文字都不出现分数、评级、"好 / 坏"判断；诊断输出全部是可复算的计数与事实句 | schema 测试禁止字段名含 `score` `rating` `grade`；界面禁用词测试 |
| **A11** | **必要抽象、不多一层** | 只在存在 ≥ 2 个实现或 ≥ 1 个测试替身需求时才引入端口。例如模型提供方（多实现）、规则引擎（多实现 + 替身）要抽象；`Act` 的树操作不需要抽象。依赖装配统一用 IoC 容器（ADR-0005），它不新增端口，不受本条约束 | 评审 |
| **A12** | **长任务与请求分离** | 一次推演可能跑几分钟，必须是可取消、可观察进度、失败可回滚的后台任务；HTTP 请求只负责下单与查询 | `rehearsal` Run 状态机 |

## 2. 系统不变式

PRD 附录 C 给了五条架构不变式。本设计把它们**扩成十条**，每一条都写明：由哪个模块在哪一步保证、违反时什么会坏、用什么手段验证。验证手段的编号在 `40-delivery/03-verification-matrix.md` 中展开为具体测试。

### INV-1 可见性由构造保证

> 不该知道的，不进 context。（PRD 附录 C-1，P2）

| | |
|---|---|
| **精确表述** | 任一角色实例在任一时刻的 hydration 输入，只包含它所在席位属于其受众（audience）的事件、它被列为知晓者或范围为公共知识的设定、以及它自己的档案。子 channel 非成员实例的输入中不出现该子 channel 的任何事件内容，只出现降级摘要。角色视图下的**素材**同理：每条素材绑定带与 fact 相同的 `knowledge`，只看得见 `known(binding.knowledge, entity)` 为真的素材（给设定配的插图继承那条设定的 knowledge）；库存不可见。关系图同理：角色视图下的图以 `facts_known(entity)` 为输入重构，不是全知图的裁剪 |
| **由谁保证** | `channel`：每条事件写入时**快照**受众席位集合（`event_audience`），受众 = 该（子）channel 在此刻的成员；`channel.visible_events(seat, acts)` 只按快照过滤。`memory.hydrate()` 只能通过该函数取事件 |
| **为什么写入时快照** | 成员资格事后可能变化（角色中途加入私聊）；受众必须是"写入那一刻在场的人"，否则后加入者会"回忆起"没听过的话 |
| **违反时** | 秘密泄漏、误解消失、戏剧失效；且与刻意设计的错误信念在数据上不可区分（PRD §10.1） |
| **验证** | V-1a 属性测试：随机生成 channel 拓扑与事件，断言非成员 hydration 文本不含任何私聊事件内容（用确定性蒸馏替身，使内容可字面比对）；V-1b 数据库：`event_audience` 非空约束；V-1c 契约测试：`as_seat=` 查询返回集合 ⊆ 受众快照；V-1d E2E：角色视图下页面 DOM 不含私聊文本；V-1e 属性测试：随机绑定 × 随机 knowledge 下，角色视图可见素材集合 == `known()` 为真的绑定（与 V-1a 共用生成器；AC-MED-04）；V-1f 属性测试：个人关系图的边 == 以 `facts_known(entity)` 为输入重构的边（AC-WLD-08）|

### INV-2 实例无状态，hydration 是纯函数

> 记忆归角色，可见性归 channel。（PRD 附录 C-2，§6.2，§10.1）

| | |
|---|---|
| **精确表述** | `hydrate(seat_id, act_id, upto_seq) = f(lineage(act_id), 成员资格, 角色档案, 生效设定)`。输入集合**不含素材**（画像 / 场景图 / 配乐不进上下文）。相同输入必得相同输出（在确定性蒸馏替身下字面相同；在真实模型下结构相同、缓存命中）。不存在任何跨回合、跨幕、跨分支的进程内可变 Agent 状态 |
| **由谁保证** | `memory`：无实例对象，只有无状态服务；所有缓存以 `(act_id, segment, model)` 为键；`rehearsal` 每回合重新调用 `hydrate()` |
| **Agent 实例（D-054）** | "实例"指持久化的**档案**（`agent_profiles`，剧本级配置）+ 每次调用现场组装的运行时对象；运行时对象不跨回合存活。实例"发展出的故事"（说过的、做过的、心里想过的）全部是事件，按血统读取——所以本不变式不受影响 |
| **违反时** | 回滚 / 换分支后记忆污染（PRD §10.1 的失败场景） |
| **验证** | V-2a 纯函数属性测试：同输入两次调用结果相等；V-2b 分支测试：两条分支在分岔点之前的 hydration 完全相同，之后仅因各自事件不同；V-2c 架构测试：`memory` 与 `rehearsal` 包内不允许模块级可变状态、不允许在类上持有跨调用的事件缓存（ruff 自定义规则 + 评审清单） |

### INV-3 模式是配置，不是代码分叉

> 一张 channel 拓扑 + 一张权限矩阵。（PRD 附录 C-3，§8.6）

| | |
|---|---|
| **精确表述** | 编剧与 TRPG 的全部行为差异由 `PermissionMatrix` 的字段取值推导；`rehearsal` `memory` `export` `insight` 中不出现 `if mode == TRPG` |
| **由谁保证** | `channel.permissions`：预设表 + 约束校验（TRPG ⇒ `director_channel=off`，`narrator=on`，`adjudication=on`）；其余包只读字段 |
| **验证** | V-3a 架构测试：`Mode` 枚举引用位置白名单；V-3b 行为测试：手工构造一个"编剧矩阵但开裁定"的非预设矩阵，系统应能运行且行为随字段变化（证明不依赖枚举） |

### INV-4 只有 fact 与 event 两类资产

> 模组是 fact，剧本是 fact + event。（PRD 附录 C-4，§7）

| | |
|---|---|
| **精确表述** | 世界真值与发生之事只存在于 `facts`（含终止记录）与 `events` 两张表。导出只读这两类。作者侧的批注（线头、提醒的忽略记录、方向）是**元数据**：不进世界真值、不进 hydration、在剧本导出中只能落到"作者备注"层。素材（图片 / 音频）是**附件**：绑定到实体 / 幕上只是装饰，删空素材库叙事不缺一个字；导出的内容层不因素材存在与否而变 |
| **由谁保证** | `world`（fact）、`channel`（event）、`export`（只查询这两类） |
| **验证** | V-4a schema 测试：持久化层的表被显式分为三类并逐张白名单——**资产表**仅 `facts` `fact_knowledge` `fact_terminations` `events` `event_audience`；**结构与元数据表**（`acts` `branches` `act_records` `runs` `fact_candidates` `conflicts` `reminders` `annotations` `fact_references` …）；**缓存与支撑表**；**素材与附件表**（`media_assets` `media_bindings` `media_style_presets` `media_generations`）。出现未分类的新表即测试失败；V-4b 导出 golden 测试：模组产物中每一条内容都能反向追溯到一条 fact；V-4c：清空素材表后导出的内容层 golden 不变 |

### INV-5 归属看出处，不看语义

> 驱动席写下的是 fact，角色行动产生的是 event。（PRD 附录 C-5，§7.1 闸二）

| | |
|---|---|
| **精确表述** | 设定候选的默认归属层由其来源事件的作者角色决定：作者为驱动席或导入 ⇒ 世界层；作者为席位（无论人或 Agent）⇒ channel 层。该判定路径上**不允许有模型调用**。人可以在采纳时改层（上提），这是显式操作，不是判定 |
| **由谁保证** | `curation.default_layer(candidate)` 是纯函数 |
| **验证** | V-5a 单元测试覆盖四种出处；V-5b 用"任何调用即失败"的模型替身运行归属判定，证明无 LLM 参与 |

### INV-6 定稿即不可变

> 幕 = commit。（ADR-0001）

| | |
|---|---|
| **精确表述** | `Act.status = committed` 后：其事件、受众快照、子 channel 记录、方向与席位快照、总结快照、由它出生的 fact 与终止记录均不可 UPDATE / DELETE；分支 tip 只能前移到 parent == tip 的新幕 |
| **由谁保证** | `timeline.commit()` 的前置条件；`store` 的数据库触发器（对 committed 幕相关行的写操作 RAISE） |
| **验证** | V-6a 数据库触发器测试；V-6b `commit` 并发测试：两个 draft 同时提交到同一 tip，恰有一个成功、另一个得到 `E_TIP_MOVED` |

### INV-7 派生数据可重算、缓存以幕为键

| | |
|---|---|
| **精确表述** | 蒸馏、Monologue、嵌入、图、诊断、对照全部可以删除后从 facts / events / acts 重建得到相同结果（模型非确定性除外，结构相同）；缓存键必含 `act_id`，因此定稿幕的缓存永不失效并可跨分支共享分岔点之前的部分 |
| **验证** | V-7a "清空缓存表后重算 == 原值"测试（确定性替身）；V-7b 缓存命中测试：分岔后新分支对分岔前段的蒸馏请求 0 次模型调用 |

### INV-8 用户面不出现技术词、不出现评分

> P6 与 P1。

| | |
|---|---|
| **精确表述** | 前端所有面向用户的字符串不含禁用词表（`06-glossary.md`）中的词；API 响应 schema 不含 `score / rating / grade / rank / quality` 字段；诊断响应只有计数、幕号、引用与模板化事实句 |
| **验证** | V-8a i18n 文案禁用词测试；V-8b OpenAPI schema 字段名测试 |

### INV-9 成本对用户透明

| | |
|---|---|
| **精确表述** | 每一次模型调用（文本、嵌入、图像、音频）都记入**同一张**账本并可归到（world, channel, branch, act, run, job, purpose）；每次开跑 / 生成前可拿到报价；并行推进时代价倍数可见 |
| **由谁保证** | `llm.UsageLedger` 在网关层强制记录（没有绕过网关的模型调用路径）；`mediagen` 写同一个 `UsageRepository`；`rehearsal.quote()`、`media.QuoteGeneration` |
| **验证** | V-9a 架构测试：只有 `llm` 与 `mediagen` 两个网关包可 import 提供方 SDK；V-9b 账本守恒测试：一次 run 的账本合计 == run.usage；V-9c：一次生成作业的账本记录 `job_id` 可归因且 `usage` 与作业一致 |

**当前实现**：四类辅助模型适配器和定稿预热已显式传递业务归因；自动推进在方向生成前检查预算，以 task/run 关联账本并集累计方向、记忆及成功、失败、取消调用。账本归因与聚合已由 SQLite 回归覆盖；调用前估价仍不是供应商实付硬上限，详见 `10-backend/02-llm.md`、`10-backend/07-rehearsal.md §4.10`。

### INV-10 隔离在写入分流，不在蒸馏之后

> PRD §6.5、§7.3。

| | |
|---|---|
| **精确表述** | 蒸馏的输入是**单条已过滤的段**（同一（子）channel 内同一幕的事件），从不以"全局流"为输入再删句子；作者视图的全局流是 UI 层的一次 join |
| **由谁保证** | `memory.distill(segment)` 的参数类型就是 `Segment`（按 sub_channel_id 分段），没有接收跨 channel 事件列表的重载 |
| **验证** | V-10a 类型级：`Segment` 构造函数断言所有事件 `sub_channel_id` 相同；V-10b 属性测试同 V-1a |

## 3. 原则与不变式如何进入日常开发

- 每个模块文档第七节"验收与测试"必须引用它所守护的 `INV-n`。
- PR 模板包含一栏"触及的不变式"，需勾选并链接对应测试。
- 仓库不设远端 CI（2026-10-10 移除）：门禁由 prek 钩子（静态检查）+ 本地验证顺序承担——后端 pytest 与 pyrefly、前端类型/lint/回归/契约漂移、Playwright 桌面/移动回归与发行包安装检查（见仓库根 `AGENTS.md`）。任何已配置门禁失败不得提交；Hypothesis、schemathesis 与覆盖率门槛仍待接入。
