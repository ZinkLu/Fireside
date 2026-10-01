# 03 · 验证矩阵

把 `00-foundation/02-principles-and-invariants.md` 的不变式与 `02-acceptance-criteria.md` 的验收项映射到**具体的测试类型与位置**，并定义 CI 门禁。

## 1. 测试类型

| 代号 | 类型 | 工具 | 位置 |
|---|---|---|---|
| U | 单元测试（领域纯函数） | pytest / vitest | 各包 `tests/unit/` |
| P | 属性测试 | hypothesis / fast-check | 各包 `tests/property/` |
| A | 架构测试 | import-linter、ruff 自定义规则、eslint-plugin-boundaries、自写 AST 扫描 | `backend/tests/arch/`、`frontend/packages/config/arch/` |
| D | 数据库约束 / 触发器测试 | pytest + sqlite | `fireside-store/tests/` |
| I | 集成测试（应用服务 + 真实 SQLite + 模型替身） | pytest | `backend/tests/integration/` |
| C | 契约测试 | schemathesis；OpenAPI → 客户端生成 diff | `fireside-server/tests/contract/`、CI job |
| G | Golden 文件 | pytest 快照 | `fireside-export/tests/golden/` |
| E | 端到端 | Playwright，后端 `FIRESIDE_MODEL=test` | `frontend/packages/e2e/` |
| S | schema / 文案扫描 | 自写脚本 | CI job |
| B | 地基验证台（非门禁，报告） | `fireside bench` | 手动 / 夜间 |

## 2. 不变式 × 验证

| 不变式 | 验证编号 | 类型 | 断言要点 | 首次生效里程碑 |
|---|---|---|---|---|
| INV-1 可见性由构造保证 | V-1a | P | 随机拓扑下非成员 hydration 不含私聊文本（AC-MEM-02）| M5 |
| | V-1b | D | `event_audience` 非空（AC-STO-03）| M0 |
| | V-1c | C | `as_seat` 响应 ⊆ 受众（AC-ACC-02）| M5 |
| | V-1d | E | 角色视图 DOM 不含私聊文本（AC-FE-VIEW-02）| M5 |
| | V-1e | P | 随机绑定 × 随机知晓范围下角色视图素材集合 == 按 `knowledge` 可知的绑定（与 V-1a 共用生成器；AC-MED-04）| M4 |
| | V-1f | P | 个人图 == 以 `facts_known(entity)` 为输入重构；秘密边不出现（AC-WLD-08）| M6 |
| INV-2 hydration 纯函数 | V-2a | P | 同输入同输出（AC-MEM-01）| M1 |
| | V-2b | I | 分岔前一致、缓存命中（AC-MEM-03）| M5 |
| | V-2c | A | `memory` / `rehearsal` 无模块级可变状态、无跨调用缓存字段 | M1 |
| INV-3 模式即配置 | V-3a | A | `Mode`/`preset` 枚举引用白名单（presets 模块、DTO、前端设置页）| M1 |
| | V-3b | I | 非预设 custom 矩阵可运行且行为随字段变化 | M7 |
| INV-4 只有 fact 与 event | V-4a | S | 表清单白名单：资产表仅 facts / fact_terminations / events；`annotation_*` 显式标记元数据；`media_*` 归"素材与附件"类 | M1 |
| | V-4b | G | 模组每条内容可追溯 fact id（AC-EXP-03）| M4 |
| | V-4c | G | `include_media=none` 与 `all` 的导出内容层逐字节一致（AC-EXP-07）| M9 |
| INV-5 归属看出处 | V-5a | U | 四种出处（AC-CUR-01）| M1 |
| | V-5b | U | "调用即失败"替身下判定无调用 | M1 |
| INV-6 定稿即不可变 | V-6a | D | 触发器（AC-STO-02 / AC-CHN-08）| M0 |
| | V-6b | I | 并发 commit 恰一成功（AC-TLN-02）| M1 |
| INV-7 派生可重算 | V-7a | I | 清缓存重算一致（AC-STO-07）| M5 |
| | V-7b | I | 分岔前 0 次调用（AC-MEM-03）| M5 |
| INV-8 无技术词无评分 | V-8a | S | 前端 i18n 禁用词（AC-FE-SHELL-03）| M0 |
| | V-8b | S | OpenAPI 字段名（AC-SRV-06 / AC-INS-08）| M0 |
| INV-9 成本透明 | V-9a | A | 仅 `fireside_llm` 与 `fireside_mediagen` 可 import 提供方 SDK | M0 |
| | V-9b | I | run.usage == 账本合计（AC-REH-08）| M1 |
| | V-9c | I | 一次生成作业的账本记录 `job_id` 可归因且与 `job.usage` 一致（AC-MED-07）| M9 |
| INV-10 隔离在写入分流 | V-10a | U | `Segment` 拒绝混合（AC-MEM-04）| M1 |
| | V-10b | P | 同 V-1a | M5 |

## 3. 验收项 × 测试类型（摘要）

| 模块 | U | P | A | D | I | C | G | E |
|---|---|---|---|---|---|---|---|---|
| KER | 01 | | 02 | | | 03 | | |
| LLM | 04, 06 | | 07 | | 01, 02, 03, 05, 08 | | | |
| WLD | 02, 05, 06 | 02, 08 | | | 01, 03, 04, 07 | | | |
| TLN | 01, 03, 04, 06 | 05 | | | 02, 07 | | | |
| CHN | 02, 03, 04, 06 | 03 | | 08 | 01, 05, 07, 09 | | | |
| MEM | 04, 05, 07 | 01, 02 | | | 03, 06 | | | |
| REH | 09 | | | | 01–08, 10–14 | | | |
| CUR | 01 | | | | 02–08 | | | |
| INS | 05, 06 | | | | 01–04, 07, 09 | 08 | | |
| EXP | | | | | 05 | 03 | 01, 02, 04, 06, 07 | |
| IMP | | | | | 01–07 | | | |
| MED | 03, 06 | 04 | | 09 | 01, 02, 05, 07, 08 | | | |
| MGN | 04, 06 | | | | 01, 02, 03, 05 | | | |
| ADJ | 01 | | | | 02, 03 | | | |
| ACC | | | | | 01, 03, 04 | 02 | | |
| STO | | | | 01–07 | | | | |
| SRV | | | | | 05 | 01, 02, 03, 06 | | 04 |
| CLI | | | | | 02, 04 | | | 01, 03 |
| FE-* | 选择器 / 术语 | 轨道图布局 | 边界 | | 组件测试 | 生成 diff | | 全部界面 AC |

（表中数字为 AC 序号。）

## 4. CI 门禁

```mermaid
flowchart LR
  A[门禁 1 · 架构与扫描<br/>import-linter · boundaries · 禁用词 · schema 字段 · 表白名单] --> B[门禁 2 · 单元 + 属性 + 数据库<br/>pytest · hypothesis · vitest]
  B --> C[门禁 3 · 集成 + 契约<br/>pytest integration · schemathesis · 客户端生成 diff]
  C --> D[门禁 4 · 端到端<br/>Playwright · FIRESIDE_MODEL=test · 金路径脚本]
```

- 门禁 1–3 每个 PR 必跑；门禁 4 每个 PR 跑金路径子集，合并到主干跑全量。
- 任一门禁失败禁止合并。
- `bench` 不设门禁，但每个里程碑结束前跑一次并把报告归档到 `design/40-delivery/bench-reports/`（本设计约定的目录，实施时创建）。

## 5. 金路径端到端脚本（M1 起维护，每里程碑追加）

| 步骤 | 断言 |
|---|---|
| `fireside demo && fireside serve` | 书房显示示例世界 |
| 开局 → 舞台 | 首幕方向预填；席位 3 个 Agent |
| 开跑（test 模型）| 事件按 seq 追加；顶栏花费出现（test 模型为 0 但字符数变化）|
| 总结 → 采纳一条候选（世）→ 定稿 | 世界页出现该设定，层 = 属于世界 |
| 从第 1 幕分平行线 → 推一幕 → 对照 | 逐幕差异 ≥ 0 条显示；`X-LLM-Calls: 0` |
| 导出模组 JSON → 加载为新世界 → 开桌 | 新世界无旧事件 |
| （M5）坐进席位 | 横幅出现；方向与总结不可见；私聊只剩舞台提示 |

## 6. 地基验证台（bench）指标（PRD §13.1）

| 指标 | 计算 | 判读（观测，不评分）|
|---|---|---|
| 长时程一致性 | 第 12 幕总结中 `facts_invoked` 对第 1–3 幕出生设定的引用计数；人工阅读问卷 | 计数为 0 提示遗忘 |
| 分支实质差异 | `decay_series` 至第 12 幕 | 末项为 0 提示合流 |
| 人格趋同 | 各角色发言嵌入的类间 / 类内距离比 | 比值接近 1 提示趋同 |
| 上下文膨胀 | 每幕 hydration token 数曲线 | 斜率与预算上限对照 |
| hydration 保真 | 同一剧本：连续会话 Agent vs 每幕重 hydrate Agent，比较总结的结构化状态集合差 | 差异条数 |
| 闸一准确率 | 人工标注 50 条候选 | 漏收 / 误收各自计数 |
