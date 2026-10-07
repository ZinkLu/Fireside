# 历史归档：03-verification-matrix.md（截至2026-10-07收尾前）

> 本文保留逐批实现、测试和研究记录。下文的“当前”“最新”“待实现”“待授权”等只属于各记录形成时的状态，不是新的待办或执行授权；本轮付费试验已结束。现状以[实现状态](../06-implementation-audit.md)和[验证矩阵](../03-verification-matrix.md)为准。引用的本机临时证据可能被系统清理，不保证永久存在。

---

# 03 · 验证矩阵

把 `00-foundation/02-principles-and-invariants.md` 的不变式与 `02-acceptance-criteria.md` 的验收项映射到**具体的测试类型与位置**，并定义 CI 门禁。

## 1. 当前可运行的检查

2026-10-05 已新增 `.github/workflows/verify.yml`：push / PR 执行下列本地可复验检查。远端是否启用分支保护需在仓库设置中另行配置；工作流文件存在不等于远端已运行通过。

| 检查 | 工具与位置 | 命令 |
|---|---|---|
| 后端单元、集成、数据库、迁移与固定种子随机性质测试 | pytest；`backend/libs/*/tests/`、`backend/tests/` | 在 `backend/` 执行 `uv run pytest -q` |
| 后端架构边界 | pytest + AST；`backend/tests/test_architecture.py` | 已包含在上一项 |
| 后端 lint / 类型 | Ruff、Pyrefly | 根目录执行 `backend/.venv/bin/python scripts/check_backend.py`；包含 Ruff 与显式列出全部 workspace 源文件的 Pyrefly |
| 前端纯函数与交互状态回归 | Node 内置 `node:test`；`frontend/packages` 下 `*.test.mjs` | 根目录执行 `node --test $(rg --files frontend/packages -g '*.test.mjs')` |
| 前端类型、lint、构建 | TypeScript、ESLint、Vite | 在 `frontend/` 执行 `pnpm typecheck`、`pnpm lint`、`pnpm build` |
| 类型化 API 与漂移 | `export_contract.py`、openapi-typescript、openapi-fetch | 在 `frontend/` 执行 `pnpm gen:api`；提交检查 `pnpm check:api` |
| 浏览器主流程、权限、故障与规模 | Playwright；`frontend/e2e/` | 在 `frontend/` 执行 `pnpm test:e2e`，产物在系统临时目录 |
| 安装发行包 | 前端嵌入 wheel 与独立 venv 冒烟 | 根目录 `python scripts/build_release.py --out /tmp/fireside-wheels` 后执行 `python scripts/smoke_release.py --wheels /tmp/fireside-wheels` |
| 历史原型引擎 | Node 内置 `node:test`；只验证原型，不代替应用测试 | 根目录执行 `node --test docs/prototypes/engine.test.mjs` |
| 地基观测 | `fireside bench foundation` | 在 `backend/` 执行 `FIRESIDE_MODEL=test uv run fireside --home /tmp/fireside-bench-home bench foundation --acts 12 --allow-test --yes --out /tmp/fireside-bench-foundation` |

Pyrefly 使用提交钩子的逐文件模式；裸项目模式在 uv workspace 中可能将 editable 源码当作 site-packages 排除，不能据零诊断认定全部源文件已检查。

2026-10-06 按用户调整，Foundry 集成与客户端验收移出本轮目标和默认 CI。已有 `scripts/smoke_foundry.mjs` 保留为可选检查，不要求为当前工作安装 Foundry。

2026-10-06 已在隔离工作空间完成 OpenRouter 一次真实文生图：Recraft V4.1 Flash 固定端点、单张、无重试/回退，响应费用与生成任务及账本一致，素材来源/自动绑定/原图/缩略图均通过。离线协议与费用回归位于 `fireside-mediagen/tests/test_openrouter_images.py`、`test_openrouter_gateway.py`，设置与重启回归位于 `backend/tests/test_settings_providers.py`。具体模型、费用与临时证据见[实施记录](../06-implementation-audit.md)；真实付费调用不加入默认 CI。

以下为同日较早版本的历史复验；最新完整真实45幕及后续修复见§6。同日该版本本地复验：完整后端573项、前端Node88项、桌面/移动浏览器单轮24/24、类型/lint/契约漂移以及重新构建的wheels独立安装均通过。最终ID类型补齐后另有50项受影响测试通过，显式检查417个后端源文件无类型诊断；测试批次与证据限制见[实施记录](../06-implementation-audit.md)。随后补充真实文字失败报告回归（整个bench文件6项通过）及ElevenLabs离线HTTP协议测试（整个mediagen包59项通过）；这些定向批次不计作另一轮完整后端复测。真实DeepSeek长程测试已有部分完成和失败证据，该历史批次的Beta A/B完成12/3幕后，按用户收尾要求在B第4幕总结阶段停止；取消和未知费用预留全部保留，完整对照与质量不判通过。OpenRouter中文TTS已通过一次真实生成、资产/账本一致与浏览器播放；账单GET暂不可用，保留目录估算，听感另由回传音频判断。最新语音改动的137项定向后端、91项Node、类型/lint/构建与契约检查均通过，不将其计为另一轮全量后端复测。

2026-10-04 实现审查执行结果见[实现状态](../06-implementation-audit.md)。测试通过只能证明已覆盖路径，不能代替整个验收矩阵的覆盖率。

2026-10-06 追加演员输出校验：`backend/libs/fireside-agents/tests/test_outputs.py` 的43项边界用例覆盖已复现的动作参数串入台词、缺失/空白动作字段，以及代码、引文、普通 XML 和来源字样的保留。`backend/tests/test_actor_output_validation.py` 的5项正式HTTP/SQLite回归覆盖一次修复后保存、再次失败时回滚且保留调用/账本，以及人类输入原样保存。最终 **154项受影响回归通过**（已包含上述48项新增用例），Ruff/格式与修改源码Pyrefly通过；这不表示真实供应商修复质量或长程故事质量已通过。本次无供应商请求，原12/3幕结果不变。可复验命令（在 `backend/`，临时目录每次新建）：

```sh
task_tmp=$(mktemp -d /tmp/fireside-actor-output.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  libs/fireside-agents/tests libs/fireside-llm/tests/test_deepseek_compatible.py \
  libs/fireside-rehearsal/tests tests/test_agents.py tests/test_architecture.py \
  tests/test_actor_output_validation.py tests/test_flows.py \
  --basetemp="$task_tmp/pytest" --junitxml="$task_tmp/results.xml"
```

同日追加生成音频时长修复：216项受影响回归通过，含 `fireside-store/tests/test_audio_probes.py` 的52项帧/标签/拼接/损坏输入测试、`fireside-media/tests/test_audio_duration.py` 的6项服务边界测试及 `backend/tests/test_audio_duration_api.py` 的6项HTTP/SQLite测试。验证探测在事务外线程执行、探测失败仍保存资产、已有提供方时长和账本费用保留；Ruff/格式与修改源码Pyrefly通过。旧真实MP3经本地模拟响应回放保存6408ms，重启后保持，原音频/工作库不变；这是编码帧时长，非精确播放时长或听感验收。本次没有新增付费调用。可复验命令（在 `backend/`）：

```sh
task_tmp=$(mktemp -d /tmp/fireside-audio-duration.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  libs/fireside-media/tests libs/fireside-mediagen/tests libs/fireside-store/tests \
  tests/test_audio_duration_api.py tests/test_media_voice_api.py \
  tests/test_settings_providers.py tests/test_architecture.py \
  --basetemp="$task_tmp/pytest" --junitxml="$task_tmp/results.xml"
```

同日连续性续查与输入语义修复：演员实际上下文保留事件类型与场合，蒸馏/改写/压缩保留说法、指令、承诺和已发生动作的区别；缓存键与生产提示版本同步更新。`fireside-memory/tests/test_event_semantics.py` 的25项回归和 `backend/tests/test_actor_context_semantics.py` 的1项真实HTTP轨迹回归验证类型/场合/原文/顺序、缓存升级与共享、预算及隐私。193项邻近批次＋26项最终定点批次去重后共195项通过，源码lint/格式/类型与24包独立安装一致性检查通过。A12实际导演输入核对证明旧故障发生时已收到前幕完整动作；本轮不能宣称修复重复动作或完整长程质量。版本与证据见[实施记录](../06-implementation-audit.md)。可复验命令（在 `backend/`）：

```sh
task_tmp=$(mktemp -d /tmp/fireside-event-semantics.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  libs/fireside-memory/tests libs/fireside-agents/tests libs/fireside-rehearsal/tests \
  tests/test_agents.py tests/test_actor_model_budget.py tests/test_actor_output_validation.py \
  tests/test_actor_context_semantics.py tests/test_director_history_budget.py \
  tests/test_bench_observations.py tests/test_architecture.py \
  --basetemp="$task_tmp/pytest" --junitxml="$task_tmp/results.xml"
```

2026-10-06补齐演员独白长度验证：`backend/tests/test_inner_monologue_length.py`新增9项全部通过，旧源码同测试5失败/4通过；相关agents/rehearsal/API/长程观测与架构共185项通过（`-W error`，45.46秒）。超长结果走现有一次输出修复，保留完整短文；再次超长正常失败并保留账本，整次推演事件按原事务规则回滚。并发角色40/120字限制隔离、空白与归一化边界、on_demand/every_turn均覆盖。提供方JSON schema保持不变，源码与新增测试Ruff/格式/Pyrefly通过。该版`memory-quality-next/release/`仅重建agents、复用23包，24包524文件一致，安装版补验7种独白场景（10次Mock HTTP/7条账本）及前轮防护。这不证明真实模型缩写语义或长篇连续性通过。证据在`/private/tmp/fireside-completion-01a10c78/memory-quality-next/`。可从仓库根复验：

```sh
FIRESIDE_INNER_CHECK_DIR=$(mktemp -d /private/tmp/fireside-inner-check-XXXXXX)
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B -m pytest -q -p no:cacheprovider -W error \
  --basetemp="$FIRESIDE_INNER_CHECK_DIR/pytest" --junitxml="$FIRESIDE_INNER_CHECK_DIR/results.xml" \
  backend/libs/fireside-agents/tests backend/libs/fireside-rehearsal/tests \
  backend/tests/test_agents.py backend/tests/test_actor_context_semantics.py \
  backend/tests/test_agent_trace_usage.py backend/tests/test_actor_output_validation.py \
  backend/tests/test_summary_output_validation.py backend/tests/test_inner_monologue_length.py \
  backend/tests/test_bench_observations.py backend/tests/test_architecture.py
```

同轮对两条此前被截字的完整原输入执行真实`InnerVoice.aspeak`：4次HTTP/2条账本、估算¥0.012706，一条259→242字符仍失败，另一条304→239字符成功且全文保留。四个响应均正常以tool_calls结束，触发的是字符校验，不是token截断。两输入本身不同，不是新的单变量A/B；成功文字仍有引述压缩歧义，未执行演员回合。入口6种离线故障/正常控制、逐请求记账和源码/安装一致性均通过，不能据机制通过认定语义缩写稳定。

外部连续性研究另有24项来源合同单测、7项入口检查、12种离线控制。8组/14个预声明新挑战的真实结果为20次HTTP/20条账本、估算¥0.103191：1组提取来源失败跳过2例，2个判断来源失败，10个来源有效判断中9个标签匹配（保留全14例分母）。合理新动作仍会被过度判为不确定，同名身份也有多余疑问；不接入产品拦截。旧12个development没有在该版本付费执行，研究使用`raw-memory/release/`的相同Gateway；与最新发行仅独白模块差异，不能称为新版演员长程验证。协议与证据在`memory-quality-next/continuity/`，详细结论见[实施记录](../06-implementation-audit.md)。

2026-10-06继续明确独白长度提示的字符单位，加入约四分之三上限的短文规划建议，原硬上限/schema/一次修复机制不变。既有9项独白用例更新提示断言，相关同一组**185项再次通过**（`-W error`，41.26秒），不是又新增9项；源码/测试Ruff、格式与源码Pyrefly通过，可复用上方正式命令。最新`memory-quality-followup/release/`仅重建agents、复用23包，24包524文件源码→wheel→安装一致，安装版复验7个独白逻辑调用（10次Mock HTTP）与原31项原文/预算/FTS、5项召回、9项失败计量及既有防护。未重跑完整后端或UI/完整服务smoke。

同轮4条真实`InnerVoice.aspeak`首次输出为106/114/33/44字符，4HTTP/4条ok账本、0修复、0未知用量，估算¥0.050163。两个历史输入只替换首次长度提示，其余内容保留；另两条80/120字符上限合成输入预先冻结。6种离线控制先通过。短文仍有无据温度、时间压合和条件词弱化疑点，不是单变量A/B、演员回合或普遍保真验收。证据在`/private/tmp/fireside-completion-01a10c78/memory-quality-followup/inner-probe/`。

新版外部连续性研究保留全部前轮14例并新增8例，移除模型动作ID纯复述字段，输入完整性与动作覆盖/精确来源检查继续保留。28项来源合同单测、7项入口检查、12种离线控制及1次development正常对照通过。新holdout10HTTP/10账本、¥0.062072，3/4提取来源有效、6判断均标签匹配、2跳过，全部案例口径6/8；既有development18HTTP/18账本、¥0.085462，6/8提取有效、10判断匹配、4跳过，口径10/14。N03B相同输入的合理新动作误判纠正，但说法/动作冲突分类、N06最后状态削弱、N08身份猜测仍存在；N02的无依据来源规则可能未区分支持与反证引用，需要先审查合同。所有标签均为预声明机器辅助标签，移除字段改变合同，不能把9/14→10/14称为准确率提升。研究使用前版相同Gateway、不调用独白；旧12例未在本版付费执行，未接入产品或重演演员。本轮合计32HTTP/32账本、估算¥0.197697，3个进程已exit0，来源失败不改变成功供应商账本。逐例评审、费用汇总和限制见[实施记录](../06-implementation-audit.md)，冻结协议/原始证据在`memory-quality-followup/continuity/`。

2026-10-06—07连续性来源修复研究：第一版新增非动作说明，并让精确来源校验与schema共享Gateway已有的一次修复；50项合同测试、9项入口测试和23组离线控制通过。四组真实研究74HTTP/65账本、¥0.527543。注释状态编号回显与“一事件只能一效果”造成历史样本误拒，7例跳过；N06A还在正确状态输入下错误放行。第一版失败不改写，详见`continuity-source-repair/`。

第二版去掉注释编号回显，允许同一动作连续拆分效果，但保留全事件覆盖、顺序、类型和精确引文检查；同时明确物理起点断言本身可构成矛盾。60项合同测试、9项入口测试、23组离线控制及独立实际SDK/SQLite核查通过。四组75HTTP/72账本、¥0.536241，26提取与46判断全部来源有效，0跳过；3次来源修复成功。标签匹配分别为challenge12/12、historical-actor10/12、holdout8/8、development14/14。全部46例已见，联合修改不是单变量A/B或盲评，标签不是人工金标准。

CC01/CC07两条真实演员动作片段均被错误放行；N06A本次判对，R06A却另有无据席位歧义，多例仍把无关未知列作关键未知。因此不将44/46称为整体语义通过，也不接入正式拦截。historical-actor共12例只有2条真实动作片段，其余6条衍生候选（1条也改历史）和4条合成；未生成新的演员回合。最新外部合同、逐请求证据、费用和语义评审在`continuity-source-repair-v2/`，仍使用`memory-quality-followup/release/`的相同Gateway；本次无产品源码改动、无新发行或185项产品回归重跑。两版合计149HTTP/137账本、¥1.063784；完整费用口径和下一步实际演员重写验证见[实施记录](../06-implementation-audit.md)。

2026-10-07实际演员辅助重写：完整保留A12/B12原上下文，各附完整未执行草稿及Codex冻结出处反馈，真实调用`AgentHost.actor.take_turn`各一次，未调用HTTP推演或重新hydrate。原工具与权限保留；相对历史回放的4包11源码成员差异如实记录。6组最终离线控制通过，独立核查正常/修复/未知用量/无响应/非JSON证据。真实8HTTP/5条ok账本、¥0.259518、0未知；含3次自主独白，演员输出修复0次，两进程均exit0。原始请求、SDK、SQLite和窗口额度对账通过，没有剧情写入。完整言行评审中A12局部可接受，B12虽改善门道连续性，却出现speech停步与action不停步冲突；其首段独白也弱化船期条件。因此不是两例全过或长期质量验收，继续补输出分工/同回合时序提示。证据在`actor-revision/`，不以未来提示修改倒推本轮结果。

2026-10-07补充演员基础输出说明，明确台词/舞台动作字段归属和同回合时序自洽；只改`roles.py`两句提示，schema/验证器和人类输入不变。139项既有回归通过（`-W error`，12.88秒），源码lint/格式/类型检查通过；没有新增字符串镜像测试。最新`actor-output-fields/release/`只重建agents、复用23包，24包524文件一致，依赖及原安装行为验证通过。另两正常Mock的8份实际请求仅演员system新增两句，输入、工具schema及独白请求不变。

在仓库根复验这139项：

```sh
FIRESIDE_OUTPUT_CHECK_DIR=$(mktemp -d /private/tmp/fireside-output-check-XXXXXX)
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B -m pytest -q -p no:cacheprovider -W error \
  --basetemp="$FIRESIDE_OUTPUT_CHECK_DIR/pytest" --junitxml="$FIRESIDE_OUTPUT_CHECK_DIR/results.xml" \
  backend/libs/fireside-agents/tests backend/tests/test_agents.py \
  backend/tests/test_actor_context_semantics.py backend/tests/test_actor_history_recall.py \
  backend/tests/test_actor_model_budget.py backend/tests/test_actor_output_validation.py \
  backend/tests/test_agent_trace_usage.py backend/tests/test_inner_monologue_length.py \
  backend/tests/test_architecture.py
```

原样两案输入的新版真实复测为6HTTP/4条ok账本、¥0.154587，含2次自主独白、0输出修复/未知，两进程exit0，完整计量对账通过。B12本次字段和停步时序问题未复发，A12却仍把舞台说明写入speech；说明基础提示已送达，不能保证模型遵守。A12还新增当前记录未建立的同僚相遇；B12台词/独白弱化船期条件，独白的两船指代也压缩，局部时序通过不代表保真通过。两例仍附Codex出处反馈，不证明无反馈原始输入或长程质量通过。最新费用与原始证据在`actor-output-fields/probe/`；该轮与前轮演员重写合计14HTTP/9账本、¥0.414105，旧失败不改写。原场景反馈、模型选择、源码版本与各项限制见[实施记录](../06-implementation-audit.md)。

2026-10-07追加原始输入/模型对照：同一最新安装包、同一A12/B12完整原上下文，不附草稿或Codex反馈，Flash和Pro各执行一次演员回合；保持人物、权限、工具、测试窗口/输出额度及非思考模式。两模型各两正常Mock确认请求差异，未重复正式回归或整套故障控制。Flash 8HTTP/5账本、¥0.029516；Pro 7HTTP/4账本、¥1.252154，Pro按自身费率核算。合计15HTTP/9条ok账本、5次自主独白、0输出修复/未知用量，四实际进程exit0。完整请求/响应、SDK/SQLite与零剧情写入通过，费用记录在`actor-original-input/accounting.json`和`actor-model-pro/accounting.json`。

六维内容审阅与结构检查分开：四例本次台词/动作分工均合规，Flash两例仍重复离场，B12另有兄长归属混淆；Pro A12承接已出门，B12仍重复出收文房；“最后一个”的离场比较范围仍不明。Pro未稳定解决问题，不改默认模型；单案单次不作为普遍胜率或12幕验收。完整言行的来源检测及一次修复结果见下；合理新行动不作关键词拦截，最新待办与运行入口见实施记录。

2026-10-07完整言行检测及实际反馈重写：Flash/Pro各8例，保留完整候选及未执行独白、原当前幕窗口和缓存来源状态。共16HTTP/16条ok账本、¥0.619415，0来源/结构修复与未知用量；两模型均6/8匹配，但真实矛盾仅检出1/3，四条合理新动作控制均通过。来源有效仍会漏检，当前检查器不采用为强制拦截。仅将有据的Flash AC02实际完整反馈原样交给B12演员重写一次：完整原上下文、草稿和引用事件保留，新增3HTTP/2账本、¥0.019350，含一次自主独白、0输出修复/未知。本次从房外继续行动，未再次出收文房；不外推为整体质量通过。A12两模型均未给出有效反馈，没有人工补造或继续重写。三个真实进程均观察exit0，无剧情写入；本轮无生产源码修改，也未重复正式回归或12幕运行。证据分别在`actor-continuity-review/`和`actor-detected-revision/`；本轮付费试验至此收束，三项质量待办保留。

### 验证类型与尚待建设的能力

下表代号供后续矩阵使用；它是目标分工，不声称每一种工具或目录已经存在。

| 代号 | 类型 | 当前状态 / 待补 |
|---|---|---|
| U | 单元测试 | 已有 pytest 与 node:test；无需把更换为 Vitest 作为验收前提 |
| P | 属性测试 | 已有固定种子随机性质测试；Hypothesis / fast-check、更多边界与规模覆盖待补 |
| A | 架构测试 | 已有后端 AST 扫描及 Ruff；前端完整依赖边界门禁待补 |
| D | 数据库约束 / 触发器 | 已有 pytest + SQLite / ORM 测试 |
| I | 集成测试 | 已有真实临时 SQLite + 离线模型的应用与 HTTP 流程测试 |
| C | 契约测试 | OpenAPI 快照、自动类型生成、类型化客户端、生成 diff 与负向类型检查已接入；全面 schema 驱动 HTTP 检查仍可扩展 |
| G | Golden / 投影输出 | 已有导出投影与往返断言；后续按不变式补固定样本，不预设不存在的目录 |
| E | 浏览器端到端 | 桌面/移动 Playwright 已覆盖创作金路径、访客刷新/私聊、换席位、失败/取消/断线、作品版本与 5000 事件；覆盖边界见正式脚本 |
| S | schema / 文案扫描 | 已有部分 schema 和用语断言；完整自动扫描门禁待补 |
| B | 地基验证台 | 已有 foundation；其余观测见 §6 |

2026-10-06新增历史原文补充与完整上下文计数：相关139项严格回归通过，其中新增32项。`test_history_recall.py`的14项验证有损摘要下原句/来源恢复、私聊/旁支/截止隔离、完整事件选择、剩余预算、关闭与缓存复用、零调用估算；`test_budget_rendering.py`的7项覆盖完整序列化边界、降级顺序、不可缩输入以及非可加计数器；`test_fact_fts.py`的10项覆盖先去重再取128唯一词及真实SQLite候选权限；`test_actor_history_recall.py`通过真实HTTP preview、HydrationService、AgentHost/ActorInstance和Gateway Test提供方核对首个演员请求、计数与dry-run无写入。预算7例旧实现全部失败，FTS旧实现3失败/7通过。Ruff/格式和7个修改源码Pyrefly通过；这不是真实模型质量验收。证据在`/private/tmp/fireside-completion-01a10c78/raw-memory/`。可在仓库根复验：

```sh
FIRESIDE_RAW_MEMORY_CHECK_DIR=$(mktemp -d /private/tmp/fireside-raw-memory-check-XXXXXX)
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B -m pytest -q -p no:cacheprovider -W error -o junit_family=xunit1 \
  --basetemp="$FIRESIDE_RAW_MEMORY_CHECK_DIR/pytest" --junitxml="$FIRESIDE_RAW_MEMORY_CHECK_DIR/results.xml" \
  backend/libs/fireside-memory/tests backend/libs/fireside-store/tests/test_fact_fts.py \
  backend/tests/test_actor_history_recall.py backend/tests/test_actor_model_budget.py \
  backend/tests/test_actor_context_semantics.py backend/tests/test_bench_observations.py \
  backend/tests/test_bench_transcript_semantics.py backend/tests/test_architecture.py
```

该轮`raw-memory/release/`仅重建memory/store、复用22包，24包524文件与源码及安装一致；安装版再执行31项原文/预算/FTS场景、原5项召回/9项失败计量及既有防护。独立复核通过，未重跑UI/完整服务smoke。两个不同末期角色输入的4次真实演员对照已结束：18次HTTP、10条账本，全部用量已知，估算¥0.200384。原上下文完整冻结并逐字保留，只插入由正式选择器产生的来源块；这是控制变量的研究回放，不是新的完整hydrate或长程验收。首请求实际token增量3591/3533，高于本地经验估计；调用次数和缓存命中不同，不能据单样本费用推广节省结论。A12两臂都重复离馆，HA09原话均未被宽查询选中。机制送达与演员语义质量分开记录，证据在`raw-memory/actor-probe/actor-live-xolc7joh/`，定性结论与待办见[实施记录](../06-implementation-audit.md)。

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
  A[门禁 1 · 架构与扫描<br/>AST · Ruff · 前端边界 · 禁用词 · schema 字段 · 表白名单] --> B[门禁 2 · 单元 + 属性 + 数据库<br/>pytest · 随机性质 · node:test]
  B --> C[门禁 3 · 集成 + 契约<br/>pytest HTTP · schema 契约 · 客户端生成 diff]
  C --> D[门禁 4 · 端到端<br/>Playwright · FIRESIDE_MODEL=test · 金路径脚本]
```

- 当前 workflow 在 push / PR 运行已实现的后端架构检查、测试、生成 diff、全部桌面/移动浏览器用例和安装产物冒烟；不意味着完整矩阵中的每一项已有自动化。分支保护需单独启用。
- 任一门禁失败禁止合并。
- `bench` 不设门禁。里程碑验收前执行观测，把可重复的结论写入验收记录；截图、原始 JSON、DOM、临时日志一律放仓库外的系统临时目录，不写入 `.artifacts/` 或 `docs/`。

## 5. 金路径端到端脚本

| 步骤 | 断言 |
|---|---|
| Playwright 隔离 fixture 构建静态界面、启动离线后端，安装示例 | 书房显示示例世界；发行包的单命令启动另验 AC-CLI-01 |
| 开局 → 舞台 | 首幕方向预填；席位 3 个 Agent |
| 开跑（test 模型）| 事件按 seq 追加；顶栏花费出现（test 模型为 0 但字符数变化）|
| 总结 → 采纳一条候选（世）→ 定稿 | 世界页出现该设定，层 = 属于世界 |
| 从第 1 幕分平行线 → 推一幕 → 对照 | 逐幕差异 ≥ 0 条显示；`X-LLM-Calls: 0` |
| 导出模组 JSON → 加载为新世界 → 开桌 | 新世界无旧事件 |
| （M5）坐进席位 | 横幅出现；方向与总结不可见；私聊只剩舞台提示 |

## 6. 地基验证台（bench）指标（PRD §13.1）

完整真实长程批次之后，已补充总结双字段占位校验与纯文本明确截断修复；后者在原token上限内使用既有一次输出修复，连续失败不写入派生缓存。324项受影响测试在`-W error`下通过（含27项总结边界、4项HTTP/SQLite和17项截断/缓存回归），并通过类型/lint/格式检查。24包524文件独立安装验证覆盖新校验、原schema不变、截断成功/失败账本与`complete-text-v1`缓存版本；未重跑完整服务/UI smoke。测试与安装证据在`/private/tmp/fireside-completion-01a10c78/summary-placeholders/`，具体真实定点结果见[实施记录](../06-implementation-audit.md)。其后参与名单语义与蒸馏篇幅提示更新，该版合并严格回归为340项；包含同一组既有回归，并补入演员真实输入、导演窗口及蒸馏预算/缓存升级检查。日志在`roster-semantics/combined-strict.xml` / `.log`。可在仓库根复验最新正式回归：

```sh
FIRESIDE_TEXT_CHECK_DIR=$(mktemp -d /private/tmp/fireside-text-check-XXXXXX)
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B -m pytest -p no:cacheprovider -W error -o junit_family=xunit1 \
  --basetemp="$FIRESIDE_TEXT_CHECK_DIR/pytest" --junitxml="$FIRESIDE_TEXT_CHECK_DIR/results.xml" \
  backend/libs/fireside-agents/tests backend/libs/fireside-rehearsal/tests \
  backend/libs/fireside-curation/tests/test_curation.py backend/libs/fireside-llm/tests backend/libs/fireside-memory/tests \
  backend/tests/test_agents.py backend/tests/test_actor_output_validation.py backend/tests/test_summary_event_provenance.py \
  backend/tests/test_summary_output_validation.py backend/tests/test_actor_context_semantics.py \
  backend/tests/test_director_history_budget.py backend/tests/test_bench_observations.py \
  backend/tests/test_bench_transcript_semantics.py backend/tests/test_architecture.py
```

该版修复包位于`roster-semantics/release/`：重建agents/rehearsal/memory、复用21包，24包524文件一致。真实定点中，总结双占位一次修复后通过结构校验但仍有语义错误；原提示蒸馏两次`length`后按预期失败，新提示在同600额度下以408 tokens正常结束，仍漏行踪自述。B12演员单回合回放保留原context及可见范围，真实调用新`look_around`后保留钥匙状态，房门/正门的离场接续仍含糊。四项实验合计7次HTTP、5条逻辑账本（含1次失败），峰值估算¥0.168986；均与旧45幕分开，不据定点结构成功判长程质量通过。输入与逐项语义边界见实施记录。

继续调研发现独白/压缩输出额度没有进入缓存版本；现追加各自额度后缀。6项新增Gateway/模拟HTTP/SQLite缓存回归在修复前全部因复用旧结果失败，修复后通过：覆盖未带额度的旧key、不同额度，以及独白/历史压缩/当前幕压缩；只重算受影响派生物，第二次零调用，上游及旧缓存保留。连同全memory、LLM截断和正式bench观测共97项通过（`-W error`，32.54秒），不是又一轮340项合并回归。修改源码Pyrefly为0诊断，Ruff格式/lint通过。该轮安装包为`memory-retention/release/`，仅重建memory、复用23包，24包524文件一致；安装行为覆盖三个记忆端口的额度/版本及既有防护，未重复UI/完整服务smoke。日志和JUnit位于`/private/tmp/fireside-completion-01a10c78/memory-retention/`。本次受影响范围可从仓库根复验：

```sh
cd backend
env PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 .venv/bin/python -B -m pytest \
  -p no:cacheprovider -W error -o junit_family=xunit1 \
  --basetemp=/private/tmp/fireside-memory-budget-check \
  libs/fireside-memory/tests libs/fireside-llm/tests/test_text_truncation.py \
  tests/test_bench_observations.py
```

另有五项真实记忆实验：四项Flash覆盖提示实验各两次截断后失败；Pro沿用正式提示在600上限内正常结束，但仍遗漏预先选定的行踪自述与最终物件状态。合计9次HTTP、5条逻辑账本（4失败/1成功），新增峰值估算¥0.102348，0未知用量；未采用实验提示或改变默认模型/额度。`memory-retention/probe-accounting.json`和`semantic-review.json`保留账目及主任务语义核对；本轮并行审查因Codex额度限制未完成，不计作独立质量验收，也不将缓存修复解释为遗漏已解决。

随后补齐演员/独白的事件区分规则：`about`与旧独白不作为新增事件证据，仍保留猜测、误解和心理比喻。新增every_turn/on_demand两项正式API→Gateway→模拟HTTP→SQLite回归，修改前失败、修改后通过；覆盖原始可见事件、私密隔离、世界观/旧念头保留，分别2/3次HTTP、各2条账本，预览不新增事件。agents与相关API共105项通过（`-W error`，4.77秒），修改源码类型/lint/格式通过。该轮安装包为`inner-continuity/release/`：仅重建agents，复用23包，524文件一致；`memory-retention/release/`保留为前一版。未重跑UI/完整服务smoke。可从仓库根复验本次范围：

```sh
verification_dir=$(mktemp -d /private/tmp/fireside-inner-check-XXXXXX)
cd backend
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider -W error \
  --basetemp="$verification_dir/pytest" --junitxml="$verification_dir/result.xml" \
  libs/fireside-agents/tests tests/test_actor_context_semantics.py tests/test_agents.py
```

真实连续性验证另计：B12最近动作序号/原文提示两项研究实验未验收、未采纳；新正式规则在B12仍有门道歧义，A12周衡虽在独白记得已离开，最终仍从桌边再次离馆。四项共16次HTTP、10条逻辑账本、估算¥0.321562，0未知用量。A12原SDK请求、17264字符上下文、截至#25的236条本人可见事件及无档案覆盖逐一核对；没有把目标输出#26–28喂作输入。请求/响应、费用、105项回归和独立安装证据在`/private/tmp/fireside-completion-01a10c78/inner-continuity/`；研究提示原证据在同级`continuity-anchor/`与`continuity-quote/`。提示契约通过不等于最终动作质量通过，具体待办见[实现状态](../06-implementation-audit.md)。

2026-10-06用户撤销测试费用/usage限制：正式Python bench允许`budget_usd_micros=None`，任务与报告保留`null`；原整数预算、负值拒绝和CLI默认保留。10项相关回归及24包524文件独立安装验证通过。新临时用量记录器15项测试、入口9项测试、完整45幕离线接线检查通过（1695次模拟HTTP，581文件冻结）。真实批次`live-unlimited/live-9cqutlto/`现已完整结束、进程退出0：foundation两线各12幕（共享3幕），hydration A/B各12幕，合计45个独立幕、360回合、2469次HTTP；1503条完整账本与报告/终态库一致，4次修复后成功、0失败，原始证据哈希不变。本批峰值费率估算¥18.816075、新增未知0，费用独立核对24733项通过。未知usage只记为未知、不当零费、不触发费用停机；下段受限批次与¥25额度作为历史记录保留。

本次原文复核确认foundation终幕仍有实质分歧；A/B都达到准备出港、交代承诺与未解问题的最低方向，但都有已离场后再次离场、后期口吻趋同。A一条早期自述在蒸馏缓存已缺失；B晚期16个实际首次请求完整含抽核7项早期事件，仍有输出连续性错误。演员首次实际输入末幕均值A/B约14960/49944 tokens，B最大输入加输出额度达60307/65536；`context_text`估算与真实完整输入分别列出。全部360条原话的BGE观测与1260对比较通过本地独立复算，数值不当质量分数。三个独立前三幕样本先冻结原文标签再看候选，共16/20/22条，覆盖误收、漏收与归属/语义问题，不作为全量准确率。原文、实际输入、曲线与限制见[实施记录](../06-implementation-audit.md)；完整运行不等于模型质量全部通过，后续修复不混入这份旧冻结批次。

后续发现失败AgentTrace会遗漏已发生用量，现改为metered退出后在finally读取结算结果。新增9项真实Gateway/模拟HTTP/SQLite场景，旧源码5失败/4通过，修复后全部通过；覆盖成功、唯一修复后成功/失败、工具异常/取消、请求前失败、账本持久化失败且原异常保留。已有演员/总结失败用量断言同步补强。相关123项通过（`-W error`，8.56秒），Ruff/Pyrefly通过。最新`continuity-checker/release/`只重建agents、复用23包，524文件一致，安装版重验9个计量场景和既有防护。没有变更调用/修复次数，没有重复UI/完整服务smoke。证据在`/private/tmp/fireside-completion-01a10c78/continuity-checker/trace-usage/`及`release/`。本次范围可从仓库根复验：

```sh
verification_dir=$(mktemp -d /private/tmp/fireside-trace-check-XXXXXX)
cd backend
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider -W error \
  --basetemp="$verification_dir/pytest" --junitxml="$verification_dir/result.xml" \
  libs/fireside-agents/tests tests/test_agents.py tests/test_actor_context_semantics.py \
  tests/test_agent_trace_usage.py tests/test_actor_output_validation.py tests/test_summary_output_validation.py
```

同目录另存三组**研究检查器**，没有接入产品拦截：首版Flash/Pro同8例分别6/8预声明标签匹配，两者都误拦明确折返；Pro一处引用不逐字。第二版Flash在原8例＋4个独立构造挑战中10/12匹配，却漏掉真实A12重演；不据小样本分数认定连续性改善。28次真实HTTP/28条账本全部用量已知，峰值估算¥0.271348。模型只接收身份、可见事件与候选，预声明标签/理由不在输入中。标签和synthetic变体由Codex编写，非人类专家验收；冻结数据的`human_authored_*`措辞由`provenance-correction.json`澄清而未改原文件。研究使用前一版`inner-continuity/release/`的Gateway，不能与最新计量修复发行包混作同一版本。正常/结构修复/网络失败离线控制与真实逐请求证据分别保留；unknown用量不会当零消费或触发新的费用锁停。

后续两阶段研究将原12例去重为8份历史，第一阶段只接收`actor/events`。7组满足引用与action来源合同，1组以inner证明“没有外部动作”，来源类型失败但引文仍逐字。第二阶段对11个可继续样本保留全部原事件及未经修改的模型状态参考：10例标签匹配、11例引文有效，CC01重复离场和CC03明确折返同时区分；CC07门道歧义仍未保留。CC08上游失败计入原12例分母，整体仍10/12，未接入产品拦截，也没有据此认定演员连续性改善。共19次真实HTTP/19条账本、估算¥0.147858、0未知；离线提取控制8/9/1/8次、判断控制11次。研究使用`continuity-checker/release/`，证据在`/private/tmp/fireside-completion-01a10c78/continuity-state/`。

最新正式修复把已可见事件的作者姓名加入`recall`检索键，保留原文、顺序、数量及权限入口；工具说明不再把受众可见误写为物理在场。新增真实SQLite 5例，旧源码4失败/1通过，修后全过，连同rehearsal/agents和相关API共158项通过（`-W error`，10.65秒），Ruff/格式/Pyrefly通过。最新`continuity-state/release/`只重建agents/rehearsal、复用22包，24包524文件一致，安装版重验5项召回、9项计量及既有防护；无UI/完整服务smoke。该姓名缺口修复不能保证长历史中的特定原话进入前6，也不保证演员调用工具；原A线HA09曾有两次真实recall命中。来源和限制见`memory-path-review.md`、`recall-fix/verification.md`；可从仓库根复验：

```sh
verification_dir=$(mktemp -d /private/tmp/fireside-recall-check-XXXXXX)
cd backend
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider -W error \
  --basetemp="$verification_dir/pytest" --junitxml="$verification_dir/result.xml" \
  libs/fireside-rehearsal/tests libs/fireside-agents/tests tests/test_agents.py \
  tests/test_actor_context_semantics.py tests/test_actor_output_validation.py tests/test_agent_trace_usage.py
```

2026-10-06恢复真实测试：用户已明确授权继续付费测试，按下述已验证入口启动一次独立批次，foundation在前、hydration-fidelity在后，共用新增¥25估算额度。启动前557个冻结文件匹配，授权与启动记录见`live-readiness/authorization-20261006.json`、`live-started.json`；运行目录为`live-readiness/live-sz5i0m5f/`。终态为foundation完成3幕、第4幕第173次请求因`usage_token_bound_invalid`锁停，hydration未启动；172次成功请求与104条完整逻辑账本已独立对账，新增峰值估算¥0.897058、未知预留¥2.101952。异常usage具体字段尚不可恢复，完整12幕质量没有通过；以下“待用户确认”为准备时历史状态，不能理解为尚未获得这次启动授权。

2026-10-06正式回归补强：`test_bench_observations.py`已移除错误的`memory_*`用途筛选。foundation先确认实际`distill/monologue`记录非空且两种均存在，再核对调用归因；hydration以A组两种调用确实存在为正控，检查B组均为零。压缩当前复用`distill`，不单独按`compact`统计。bench与memory网关适配器8项离线回归通过，Ruff格式与检查通过；不改变真实质量验收状态。可在仓库根复验（临时目录每次新建）：

```sh
FIRESIDE_BENCH_CHECK_DIR=$(mktemp -d /private/tmp/fireside-bench-purpose-XXXXXX)
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -B -m pytest backend/tests/test_bench_observations.py backend/libs/fireside-memory/tests/test_gateway_adapters.py -q -p no:cacheprovider --basetemp="$FIRESIDE_BENCH_CHECK_DIR/pytest"
```

2026-10-06历史准备记录（后续已授权，¥25限制已撤销）：`live-readiness/run_bench_suite.py`默认离线，两个实验共享拟议新增¥25估算额度，首次序列失败/截断后同时拦住后续分支与辅助HTTP。15项控制测试通过，完整默认离线执行完成45幕、360回合、1695次模拟模型HTTP、1340条完整账本；557个冻结文件与24包524个安装文件前后核对通过。断言覆盖实际派生用途`distill/monologue`（临时入口另查`compact`，但当前压缩按`distill`记账）；在该准备阶段没有真实调用，拟议额度当时待确认。提案、独立审查和结果在 `/private/tmp/fireside-completion-01a10c78/live-readiness/`，此处不将运行准备视作质量验收。复现本次默认离线预检前，先确认临时目录和安装环境仍存在；冻结失配应重新审阅，不能跳过哈希检查。

2026-10-06补充旧候选复核：对50条旧标注中的16条歧义项，两份独立Codex审阅按持续性、原文忠实度、引用充分性和原样可采纳性分别判断。一致建议10条修正、1条可原样收录、3条交编辑判断，另2条有审阅分歧，合计5条仍待作者判断；77段引文和候选来源范围核对通过。原始标签未改，不与另一口径的其余34条机械合并成准确率；机器辅助审阅不是人类验收，旧输出也不证明新版模型改善。逐条说明见[实施记录](../06-implementation-audit.md)，证据在 `/private/tmp/fireside-completion-01a10c78/gate1-adjudication/`。

2026-10-06最新安装包离线预检：正式Gateway/SDK严格工具路径完成foundation两线各12幕（21个独立幕/168回合）及hydration A/B各12幕（24幕/192回合），合计1695次模拟模型HTTP、1338条完整账本、14类schema和45次总结来源输入检查通过。B组96次原文上下文的最终token一致；临时runner的派生用途名称断言有误，已按实际账本用途独立补查B组为零。压缩与蒸馏共用`distill`，不能从用途账本单独判断压缩次数；实际工具调用仅覆盖inner_monologue，其他工具只验schema。24包524个安装文件与源码/发行清单一致，无真实供应商调用；外层报告明确`offline_only=true`，不以底层提供方名称推导是否联网。证据在 `/private/tmp/fireside-completion-01a10c78/acceptance-readiness/`，详细边界与后续入口见[实施记录](../06-implementation-audit.md)。该预检验证流程兼容性，未通过真实模型质量验收，也不替代下列正式回归。

2026-10-06追加总结来源修复：14条旧真实summary轨迹的280条事件正文完整，但逐事件作者缺失。现总结输入带作者身份、场合与受众，允许私聊证据并区别承诺/指令与已发生动作；内部独白排除及curation规则保留。最终149项回归在线程异常警告按错误处理时通过且零警告，含新增HTTP→总结trace→候选采纳→事实物化检查；24包独立安装、524文件一致。旧curation夹具清理警告已修复。没有新供应商调用，50条旧候选仍保留18可收/16不应收/16待判断，不能称为抽取准确率验收通过。范围与证据见[实施记录](../06-implementation-audit.md)。可复验命令（在 `backend/`）：

```sh
task_tmp=$(mktemp -d /tmp/fireside-summary-provenance.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  -W error::pytest.PytestUnhandledThreadExceptionWarning \
  libs/fireside-agents/tests libs/fireside-rehearsal/tests libs/fireside-curation/tests \
  tests/test_agents.py tests/test_actor_model_budget.py tests/test_bench_observations.py \
  tests/test_architecture.py tests/test_summary_event_provenance.py \
  --basetemp="$task_tmp/pytest" --junitxml="$task_tmp/results.xml"
```

2026-10-06追加修复B组完整原文对照：保留按幕边界、事件类型/场合、导演署名及本人独白私下语义；不再二次重建事件，冻结初始档案后对最终输入重算token。19项回归通过，包括既有两线/两副本12幕流程与新增3项SQLite/实际演员trace检查；B组16次实际调用的上下文部分与报告逐条一致。24包独立安装与524文件一致性、安装版展示和依赖检查通过。没有新增真实模型调用，因此未形成真实连续性或保真度通过结论。范围与证据见[实施记录](../06-implementation-audit.md)。可复验命令（在 `backend/`）：

```sh
task_tmp=$(mktemp -d /tmp/fireside-bench-transcript.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/test_bench_observations.py tests/test_bench_transcript_semantics.py \
  tests/test_actor_model_budget.py tests/test_architecture.py \
  --basetemp="$task_tmp/pytest" --junitxml="$task_tmp/results.xml"
```

2026-10-05 已实现 `foundation`、`persona-drift`、`context-growth`、`hydration-fidelity`，缺省 12 幕，方向来自示例固定序列。foundation 在同一第 3 幕起点分岔，第 4 幕使用同一 information 轴的说了 / 没说，之后固定方向一致；不以两次随机生成当作受控分歧。fidelity 使用两个隔离副本的同一序列，B 组输入为席位完整可见的血统原文，跳过 memory 派生模型和预算截断；此 harness 位于 CLI，并非 SDK 持久会话。bench 将预热配置固定为 false 并退出恢复，费用按隔离通道全账本核对；advance与bench没有调用HTTP手动定稿的预热钩子。该钩子具有独立费用归因，预热与装填并发时的缓存去重尚未验收。

| 指标 | 计算 | 判读（观测，不评分）|
|---|---|---|
| 长时程一致性 | 末幕总结 `facts_invoked` 对第 1–3 幕出生设定的引用数与出生总数；另列初始世界设定可用 / 引用数及 ID | 自动推进保留待采纳候选；出生数可能为零，不据零分母判定遗忘；正文人工阅读 |
| 分支实质差异 | `decay_series` 至第 12 幕 | 末项为 0 提示合流 |
| 人格距离 | 每幕发言嵌入的类内 / 类间平均 cosine 距离、比值、配对数与发言数 | 样本不足或零分母为 null；数值与正文一起阅读，不自动评分 |
| 上下文增长 | 每个 actor 回合的账本 tokens_in、hydration / 完整 prompt 估算、depth、seat、context_window 与截断标记 | 逐回合对应 run / seat 的有序账本，报告含输入原文；memory 截断幕数为 budget_hits |
| hydration 保真 | 同一序列的正常 hydration vs 完整可见原文 harness；按实体名归一化总结候选的结构化状态集合 | 逐幕对称差与双方状态；候选数、A / B 全用量分别给出 |
| 闸一准确率 | 将原文中应收约束与模型候选配对标注；分别记录持续性、忠实度与引用 | 旧50条仅为已产出候选的抽样，不能测量漏收。原18/16/16标签保留，16条歧义已有补充机器审阅；仍需人类复核及修复后新样本，不作为全量准确率 |

报告 JSON 保留所有实际模型、全文事件与总结、逐回合上下文、持久化自动推进任务、包括失败和辅助调用的完整账本。Markdown 只有规格、观测、用量与产物；重跑以秒级时间戳、实际模型名、随机后缀独占创建，不覆盖已有文件。调用前依据剩余预算与报价拦截后续执行；单次实际费用可能高于估算，不宣称提供方费用硬上限。

逐回合上下文窗口来自该席位实际用于装填的有效模型（含模板、席位档案与命门幕覆盖），而非缺省槽位。`test_actor_model_budget.py` 对三种覆盖运行实际推演，核对装填预算、观测和 actor 费用记录的模型一致。

在仓库根复验离线流程（所有运行产物在系统临时目录）：

```sh
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -m pytest backend/tests/test_bench_observations.py -q -p no:cacheprovider --basetemp=/private/tmp/fireside-bench-check
FIRESIDE_MODEL=test backend/.venv/bin/fireside --home /private/tmp/fireside-bench-home bench foundation --acts 12 --fork-at 3 --axis information --allow-test --yes --out /private/tmp/fireside-bench-reports
FIRESIDE_MODEL=test backend/.venv/bin/fireside --home /private/tmp/fireside-bench-home bench persona-drift --acts 12 --allow-test --yes --out /private/tmp/fireside-bench-reports
FIRESIDE_MODEL=test backend/.venv/bin/fireside --home /private/tmp/fireside-bench-home bench context-growth --acts 12 --allow-test --yes --out /private/tmp/fireside-bench-reports
FIRESIDE_MODEL=test backend/.venv/bin/fireside --home /private/tmp/fireside-bench-home bench hydration-fidelity --acts 12 --allow-test --yes --out /private/tmp/fireside-bench-reports
```

正式回归已跑通 foundation 两线到第 12 幕：共享 3 幕，执行 21 幕 / 168 个角色回合；fidelity 两遍各 12 幕：24 幕 / 192 个角色回合。回归核对固定分歧、方向一致、全账本守恒与 B 组席位可见性，并覆盖零预算、拒绝未声明轴、含点号模型名的同秒报告不覆盖和配置恢复。2026-10-06 CLI 实跑 `persona-drift`、`context-growth` 各 12 幕，均未截断，各 96 个角色回合、12 个人格观测点、96 个上下文观测点；397 条全部账本与报告聚合调用数一致。此次临时 JSON / Markdown 保存在 `/private/tmp/fireside-completion-01a10c78/backend-gaps/bench-cli-reports/`，不是永久归档。

`meta.offline=true` 表示离线模型；这些检查验证流程与记录，尚未验证真实模型的人格稳定、设定回忆、分歧实质或 hydration 效果。用户随后授权使用此前的DeepSeek密钥，真实首轮完成1幕后因2048输出上限截断总结而停止；失败幕报告的KeyError已修复，6项bench回归通过，原始错误和失败账本均保留。提高临时输出上限后主线12幕、分线10幕完成，共19个不同幕；分线第11幕结构输出无效，保留失败费用并标记截断。50条候选已逐条审核，正文连续性存在回退。导演缺前幕可见历史的实现问题已修复，59项相关回归及更新发行包独立安装通过；真实长程运行仍属修复前版本。费用、质量及前端真人扮演证据见[实施记录](../06-implementation-audit.md)。测试嵌入仍不证明人格距离质量；bench数值不作为门禁成绩。

导演执行范围修复另通过51项相关回归：涵盖主场/私聊交错、逐轮席位、人类操作、仅总结、非法主场计划在模型调用前拒绝、普通摘要与演员输入隔离，以及新增元信息参与历史预算。Ruff/格式及5处源码Pyrefly通过（1项既有抑制）。这不替代真实长篇质量验证；新Beta两副本对照随后获用户授权，完成12/3幕后按用户收尾要求停止；完整对照和质量仍未通过，详见[实施记录](../06-implementation-audit.md)。

检索规模由 `fireside-memory/tests/test_retrieval_index.py` 独立验证。真实 FTS5 与 sqlite-vec 0.1.9、5000 条公共事实及其他角色秘密，完整 hydrate 的本机离线冷 / 热观测：FTS 0.298 / 0.063 秒，128 维 KNN 1.869 / 0.146 秒。计时含候选加载、过滤、缓存、native 装表、检索和预算；Python 分配峰值 12.4 / 19.1 MB，进程 RSS 高水位增量 24.8 / 48.9 MB。向量为确定性替身，冷路径不包含真实嵌入服务延迟，热路径确认 5001 个缓存命中且零模型调用；该结果不等于真实相关度质量。测试要求 cold < 10 秒、warm < 5 秒、Python 峰值 < 128 MiB；没有 vector extra 时 native 测试会跳过，应先确认依赖再解释结果。

另对上述真实19幕的152条公开对白完成本地BGE中文模型后处理，保存完整向量/距离矩阵并独立复算：类内/类间平均距离0.189286/0.251075，比值0.753902。唯一超窗对白按句界分块，其余完整编码，确认无隐式截断；分块敏感性、固定模型版本与哈希见[实施记录](../06-implementation-audit.md)。这是独立语义观测，不改写原报告的测试嵌入，也不据比值自动认定人格质量通过。修复后真实hydration A/B首轮完成12/2幕，完整原文组第3幕发生网络传输错误并锁停，保留失败账本和未知费用预留；两副本使用同一12幕方向、65536窗口与8192输出。隔离续跑又在第3幕因角色连续两次非法JSON停止，新增42次成功HTTP，仍为12/2幕；534条合并逻辑账本保留失败。部分结果不能写为完整A/B通过。 随后新增显式DeepSeek Beta严格工具适配，56项邻近回归通过，完整TurnOutput单次真实schema验证与账本通过；这项定点不替代长篇对照或语义正确性，详见[实施记录](../06-implementation-audit.md)。
