# 03 · 验证矩阵

本页维护现行检查入口与验收映射。当前实现与质量待办见[40/06](06-implementation-audit.md)。矩阵中的要求是持续验收标准，不表示每个组合都已有自动化或已经通过。

## 1. 当前可运行的检查

从仓库根目录执行；正式测试不需要加载真实提供方密钥。临时日志、JUnit、截图、trace和发行产物全部指定仓库外目录。

```sh
FIRESIDE_CHECK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/fireside-check-XXXXXX")
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B scripts/check_backend.py
(cd backend && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -rs \
  -p no:cacheprovider --basetemp "$FIRESIDE_CHECK_DIR/pytest" \
  --junitxml="$FIRESIDE_CHECK_DIR/backend.xml" -o junit_family=legacy)
(cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm check:api)
node --test docs/prototypes/engine.test.mjs
(cd frontend && FIRESIDE_TEST_ROOT="$FIRESIDE_CHECK_DIR/e2e" pnpm test:e2e)
```

浏览器脚本构建到`FIRESIDE_TEST_ROOT`，启动隔离数据库和离线模型。需安装Playwright Chromium，或者用`CHROMIUM_EXECUTABLE`指定已有浏览器；`FIRESIDE_TEST_PORT`可选择空闲端口。fixture不复用已有服务。前端常规发行构建使用`pnpm build`；完整打包与独立安装检查在仓库根执行：

```sh
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B scripts/build_release.py --out "$FIRESIDE_CHECK_DIR/wheels"
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B scripts/smoke_release.py --wheels "$FIRESIDE_CHECK_DIR/wheels"
```

可选PDF／向量依赖按[后端运行说明](../../backend/README.md)安装。PDF原生库和字体、Windows进程锁、远端CI与发布各有独立环境要求；本机成功不能替代目标平台验证。

### 结果记录与限制

检查结果应注明源码版本、执行命令、依赖环境、失败项与未执行项，并随对应 CI 运行或评审保存。公共文档维护检查方法与覆盖边界，不保存单次本机日志路径、临时数据库 ID 或会话交接记录。

现行 CI 未启用全量警告即错误。资源生命周期告警仍需清理，定向严格回归不能代表全量零警告；GC 报告所属测试也不能直接视作资源泄漏来源。采用 JUnit `legacy` 格式可解决 `record_property` 的报告兼容告警，不能解决连接／文件关闭问题。

### 覆盖状态

| 范围 | 已建立 | 仍保留的覆盖目标 |
|---|---|---|
| 后端 | pytest／真实SQLite、HTTP与架构回归、固定种子性质检查、失败计量、输出／记忆／权限回归 | Hypothesis／schemathesis、统一AC→测试映射、覆盖率门槛及全量资源生命周期告警清理 |
| 前端 | Node纯函数与真实QueryClient、生成客户端负类型断言、契约漂移、桌面／移动Playwright | React组件／Hook失败路径、随机树、实时连接协议和载荷校验、快速视角切换／mutation组合 |
| 界面 | 键盘、部分可访问性、窗口化／轨道／5000事件观测 | 全站axe／读屏／主题视觉矩阵及全部终端性能 |
| 发行 | 构建脚本、前端嵌入、独立安装、CLI／health／静态资源／子路由检查 | 远端CI实际运行、正式发布、目标平台复验 |
| 真实模型 | OpenRouter 图像／中文人声链路、长程剧情与记忆对照 bench 入口 | 剧情连续性、记忆内容保真和人工听感；结构／调用成功不作质量通过 |

## 2. 不变式 × 验证

类型：U单元、P属性、A架构、D数据库、I集成、C契约、G固定输出、E端到端、S扫描；B为独立的真实模型观测。

| 不变式 | 验证编号 | 类型 | 断言要点 | 首次生效里程碑 |
|---|---|---|---|---|
| INV-1 可见性由构造保证 | V-1a | P | 随机拓扑下非成员 hydration 不含私聊文本（AC-MEM-02）| M5 |
| | V-1b | D | `event_audience` 非空（AC-STO-03）| M0 |
| | V-1c | C | `as_seat` 响应 ⊆ 受众（AC-ACC-02）| M5 |
| | V-1d | E | 非成员私聊原文不进入角色 DOM；成员可见其受众范围内原文（AC-FE-VIEW-02）| M5 |
| | V-1e | P | 随机绑定 × 随机知晓范围下角色视图素材集合 == 按 `knowledge` 可知的绑定（与 V-1a 共用生成器；AC-MED-04）| M4 |
| | V-1f | P | 个人图 == 以 `facts_known(entity)` 为输入重构；本角色不知晓的秘密边不出现（AC-WLD-08）| M6 |
| INV-2 hydration 纯函数 | V-2a | P | 同输入同输出（AC-MEM-01）| M1 |
| | V-2b | I | 分岔前一致、缓存命中（AC-MEM-03）| M5 |
| | V-2c | A | `memory` / `rehearsal` 无模块级可变状态、无跨调用缓存字段 | M1 |
| INV-3 模式即配置 | V-3a | A | `Mode`/`preset` 枚举引用白名单（presets 模块、DTO、前端设置页）| M1 |
| | V-3b | I | 非预设 custom 矩阵可运行且行为随字段变化 | M7 |
| INV-4 只有 fact 与 event | V-4a | S | 表分类：叙事资产为facts／events及其知情、终止、受众支撑表；批注显式标记元数据，媒体归素材附件；与当前架构测试的表集合对应 | M1 |
| | V-4b | G | 模组每条内容可追溯 fact id（AC-EXP-03）| M4 |
| | V-4c | G | `include_media=none` 与 `all` 的导出内容层逐字节一致（AC-EXP-07）| M9 |
| INV-5 归属看出处 | V-5a | U | 四种出处（AC-CUR-01）| M1 |
| | V-5b | U | "调用即失败"替身下判定无调用 | M1 |
| INV-6 定稿即不可变 | V-6a | D | 触发器（AC-STO-02 / AC-CHN-08）| M0 |
| | V-6b | I | 并发 commit 恰一成功（AC-TLN-02）| M1 |
| INV-7 派生可重算 | V-7a | I | 清缓存重算一致（AC-STO-07）| M5 |
| | V-7b | I | 分岔前 0 次调用（AC-MEM-03）| M5 |
| INV-8 无技术词无评分 | V-8a | S | 界面文案禁用词扫描（AC-FE-SHELL-03：`web/src/glossaryScan.test.mjs`，词表解析 §7；后端错误文案由 `tests/test_user_copy_glossary.py` 守护）| M0 |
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

## 4. 本地门禁

仓库不设远端 CI（2026-10-10 移除 verify.yml）。静态检查由 prek 钩子（ruff / pyrefly / eslint / tsc）在提交时执行；其余门禁按仓库根 `AGENTS.md` 的本地验证顺序自查：后端 pytest 与全量静态检查（`scripts/check_backend.sh`）、前端类型／lint／Node 测试、OpenAPI 漂移（`pnpm check:api`）、原型回归、Playwright 桌面／移动回归与发行安装冒烟。

普通CI使用离线模型和隔离数据。真实模型bench保留观测及用量，不把词向量距离作为作品评分，也不将一次内容样本作为机械合并门禁。

## 5. 核心浏览器流程

四个正式spec位于`frontend/e2e/`：`creative-flow`、`recovery`、`publications`、`access-scale`。覆盖桌面与窄屏的示例开局、推演／总结／定稿、分线／对照、模组导出再导入、失败／取消／重连、角色身份／私聊、作品固定版本／取用／撤回及规模加载。

角色范围按服务端实际受众验证：私聊成员可见自己的原文，非成员只能收到允许的降级说明。演出失败回滚本次演出；总结失败保留已演正文并允许重生成。浏览器通过不能证明所有任意时序、第三方服务或人工听感通过。

## 6. 地基验证台与真实质量

`foundation`、`persona-drift`、`context-growth`、`hydration-fidelity` 四个bench入口已实现；用`fireside bench <入口> --help`查看现行参数。foundation在共同第3幕起点分叉，以同一信息轴的分歧继续；fidelity B组按回合重建完整可见原文，不是SDK持久会话。报告保存原文、上下文观测、真实模型与包括失败／辅助调用的账本；压缩和蒸馏共用`distill`用途，不能只凭用途名分开统计。

真实质量评审需检查重复离场、道具状态回退、口吻趋同和总结遗漏等语义问题。连续性守卫只能覆盖部分矛盾，单次重写成功不代表长程质量通过。先以具体失败样例验证修复，再按明确的模型、范围和费用预算开展真实长程验收；旧快照和旧入口不得混作当前结果。
