# 17 · 后端测试策略与地基验证台

本文记录 `40-delivery/03-verification-matrix.md` 的十类测试目标（U/P/A/D/I/C/G/E/S/B）及当前落点。当前测试主要在 `backend/libs/*/tests/test_*.py` 与 `backend/tests/test_*.py`，使用 pytest-asyncio、临时数据库和固定种子随机测试。`.github/workflows/verify.yml` 已配置后端、前端、OpenAPI 漂移、Playwright 和发行安装检查；本地执行证据见 `40-delivery/06-implementation-audit.md`，远端 CI 尚未运行。Hypothesis、schemathesis、覆盖率门槛和下文明确标出的专项工具仍未接入；工程回归通过不代表真实模型质量验收。

## 1. 策略

| 原则 | 含义 |
|---|---|
| **不变式先于功能** | 现有 INV-1–INV-10 相关回归随全量 pytest 进入 Verify；V 编号覆盖仍需逐项对照，后续功能不能使已覆盖不变式变红（`01-milestones.md` 硬规则 2） |
| **CI 里没有真模型** | 门禁 1–4 只用 `test` 提供方与确定性替身；真模型只出现在 `bench`（非门禁） |
| **替身放在端口上** | 只替换 `Protocol`（Gateway、Distiller、Clock、Rng、仓储），不 monkeypatch 内部函数 |
| **仓储测试用真 SQLite 临时库** | 全部代码异步（D-056），pytest `asyncio_mode = "auto"`；领域纯函数直接测，涉及仓储的用例一律 `await make_env(tmp_path)` 建临时**文件**库（异步多连接下内存库不可靠），跑完整 Alembic 迁移与触发器 |
| **确定性** | 时间用 `FrozenClock`，随机用 `SeededRng`，模型输出用哈希选择脚本；任何 `sleep` / 墙钟 / 网络都是缺陷 |
| **测试读设计文档** | 错误码表、实时事件表、禁用词表等"文档即规范"的地方，目标是由测试直接解析 `design/` 中的表格比对，当前尚未完整覆盖这些文档约束 |
| **金字塔** | 数量级：U/P ≫ I ≫ C ≫ E；E2E 覆盖创作金路径、权限、恢复、作品版本和规模交互 |

## 2. 十类测试一览

未注明目录的命令在 `backend/` 执行；前端命令在 `frontend/` 执行。

| 类 | 当前落点 / 命令 | 状态与目标 |
|---|---|---|
| U 单元 | `libs/*/tests/`；`uv run pytest libs -q` | 领域纯函数及临时库测试 |
| P 属性 | `libs/fireside-memory/tests/test_visibility_property.py` 等 | 已有固定种子随机不变量测试；Hypothesis 策略为待接入目标 |
| A 架构 | `uv run pytest tests/test_architecture.py -q` | AST 分层、领域 IO、提供方 SDK、模式白名单 |
| D 数据库 | `uv run pytest libs/fireside-store/tests -q` | 触发器、约束、迁移、恢复；native KNN 与回退相关用例另在 memory 测试，CI 安装 vector extra |
| I 集成 | `uv run pytest tests -q` | 容器、临时库、HTTP 金路径及领域流程 |
| C 契约 | `tests/test_*routes.py` 等 HTTP 测试 | HTTP 契约回归及前端 `pnpm check:api` 漂移门禁已接入；schemathesis 待接入 |
| G Golden | `uv run pytest libs/fireside-export/tests -q` | 已有投影与渲染断言；独立 golden 文件更新流程待接入 |
| E 端到端 | `frontend/e2e/*.spec.ts`；`pnpm test:e2e` | 真实后端/SQLite、离线模型，桌面/移动 Chromium |
| S 扫描 | `tests/test_architecture.py` 与各包架构测试 | §5 另列未覆盖的专项扫描目标 |
| B 验证台 | `uv run fireside bench --help` | foundation / persona-drift / context-growth / hydration-fidelity 均已注册；离线流程与真实质量分开验收 |

全量运行 `uv run pytest -q`。当前未注册 unit / property / integration / contract / golden 分类 marker，也没有 `--hypothesis-profile` / `--update-golden` 选项；不要用旧文档命令代替实际测试收集。

## 3. 替身与夹具

共享数据库夹具在 `fireside_store.testing`（`make_env`、`seed`），各包 `conftest.py` 提供所需端口替身；没有 `fireside-testing` dev 包。下表是需要覆盖的替身行为目录；后续伪码表达测试意图，不是可以直接 import 的接口清单。现行 Service / 仓储 / 网关均为异步，依赖通过 IoC 注入。

| 替身 | 替换的端口 | 行为 | 用于 |
|---|---|---|---|
| `TestProvider` | `fireside_llm.ProviderAdapter`（经 `FIRESIDE_MODEL=test` 或容器 `overrides`） | 按 `purpose` 从 `_providers/test_scripts.json` 与适配器的确定性逻辑生成输出；`output_schema` 校验；用量 token=字符估算、cost=0。控制句柄 `TestProviderControl`：`fail_on_call(n)`、`fail_always()`、`invalid_output_on_call(n)`、`latency_ms(x)`、`forbid_all_calls()`、`calls: list[CallRecord]`（断言调用次数与 purpose 序列） | AC-LLM-03/04、AC-REH-04、V-5b、AC-INS-03、AC-EXP-05 |
| `DeterministicDistiller` | `fireside_memory.Distiller` | 输出 = 段内事件文本按 seq 用 `⏎` 拼接，前缀 `[段 act_id/sub]`；**零改写**，使泄漏检测可做字面子串比对 | V-1a、V-2a/b、AC-MEM-01/02/03 |
| `DeterministicMonologuer` | `fireside_memory.Monologuer` | 输出 = `f"{entity_name}: " + 蒸馏文本`；不删不增 | 同上 |
| `FrozenClock` | `kernel.Clock` | `now()` 固定；`tick(s)` 前进 | 一切含时间戳 / 过期 / TTL 的用例（邀请过期、环形缓冲 TTL、账本按月聚合） |
| `SeededRng` | `adjudication.Rng`、降级摘要分类兜底 | `random.Random(seed)` | AC-ADJ-01 |
| `InMemory*Repository` | 各包仓储 `Protocol` | （D-056 后不再使用：仓储测试改用 `fireside_store.testing.make_env` 的临时库，见 §4.1；事件"提交后派发、回滚丢弃"由真 `transaction_scope()` 保证） | — |
| `RecordingEventBus` | `kernel.EventBus` | 记录发布顺序；可断言"提交前未发布"（AC-KER-02） | 用例事务边界测试 |
| `ImmediateTaskRunner` | `server.TaskRunner` | `submit` 时同步 `await` 执行，便于集成测试不等待 | server 集成测试 |
| `SseSink` | `Broadcaster` 的订阅者 | 收集帧到列表，带 `ViewContext` | T-SRV-05/07/09 |
| `FakeFs` | 导出产物 / 导入上传路径 | `tmp_path` 封装 | export / import |
| `MediaTestProvider` | `fireside_mediagen.MediaProviderAdapter`（`FIRESIDE_MODEL=test` 一并启用） | 确定性 PNG / WAV（`18-mediagen.md §4.8`）；控制句柄 `MediaTestControl`：`fail_on_call(n)`、`reject_content_on_call(n)`、`partial_on_call(n, keep)`、`latency_ms(x)`、`forbid_all_calls()` | AC-MGN-02/03、AC-MED-06/07 |
| `InMemoryBlobStore` | `kernel.BlobStore` | dict 实现；`iter_refs` / `delete` / derived 可断言 | media 单测、export bundle |
| `FakeProbes` | `ImageProbe` / `AudioProbe` | 从固定 PNG / WAV 头读尺寸与时长；`strip_metadata` 去掉夹具里的 EXIF 标记字节 | AC-MED-01/02 |

`TestProvider` 的脚本文件是**被测资产**：每个 `purpose` 至少 3 个候选输出，且形状合法（T-LLM 侧校验）；`actor_turn` 脚本输出的 `speech` 含固定前缀 `〔test〕`，让 E2E 能识别离线演出。

替身的设计示意（现行签名以各包端口为准；异步 IO 必须 await）：

```python
class TestProviderControl:                       # 全局句柄，仅测试进程
    def fail_on_call(self, n: int, code: ErrorCode = ErrorCode.E_PROVIDER_UNAVAILABLE) -> None: ...
    def fail_always(self) -> None: ...
    def invalid_output_on_call(self, n: int) -> None: ...   # 返回不合 schema 的 JSON，触发修复重试
    def forbid_all_calls(self) -> None: ...                  # 任何调用 → AssertionError
    def latency_ms(self, ms: int) -> None: ...
    def reset(self) -> None: ...
    calls: list[CallRecord]                                  # (purpose, model, ctx.act_id, ctx.seat_id, ok)

class DeterministicDistiller:                    # 实现 memory.Distiller
    def distill(self, segment: Segment, *, ctx: CallContext) -> str:
        return f"[段 {segment.act_id}/{segment.sub_channel_id or 'main'}]" + "⏎".join(e.content.text for e in segment.events)

class DeterministicMonologuer:                   # 实现 memory.Monologuer
    def rewrite(self, distilled: str, *, entity: Entity) -> str:
        return f"{entity.name}: {distilled}"
```

两个确定性替身的性质是 INV-1 / INV-10 属性测试成立的前提：它们**不丢字、不改字**，因此"非成员上下文不含私聊标记"可以用字面子串断言；换成真模型后同一测试只能降级为结构断言（不在 CI）。

## 4. 夹具与生成器

### 4.1 pytest 夹具

当前 `backend/tests/conftest.py` 提供隔离临时库的 `client`（FastAPI TestClient）和 `wait_run`，下表是领域测试希望复用的逻辑场景，不是这个文件的现有导出清单。

| 夹具 | 提供 |
|---|---|
| `clock` | `FrozenClock(2026-01-01T00:00:00Z)` |
| `db` | `Database(tmp_path / "fireside.db")` + `await db.migrate()`（Alembic）；每测试新建 |
| `container(db, clock)` | `Container(settings, config, overrides={clock, provider: TestProvider, db})`，`ImmediateTaskRunner` |
| `world_with_cast(container)` | 世界 + 4 角色（含 1 条 `initial_beliefs` 为假）+ 6 条世界 fact（含 1 secret、1 `hostile_to`、1 `owns` 物件、2 单值谓词） |
| `channel_screenwriter(world_with_cast)` | 编剧预设、3 个 Agent 席位 + 1 空席、驱动席 = owner；返回 `channel, branch, seats` |
| `channel_trpg` | TRPG 预设（`policy.trpg_enabled=True` 覆盖） |
| `committed_lineage(n)` | 用 `TestProvider` 跑 n 幕并定稿，返回 `acts[]`；每幕 2 轮；第 2 幕含一次私聊 |
| `forked_pair(committed_lineage)` | 在第 `k` 幕 `branch_from`，两条各推 2 幕 |
| `api(container)` | 目标异步客户端使用 `httpx.AsyncClient(transport=httpx.ASGITransport(app=...))`；`api.as_seat(seat_id)` 返回带查询参数的副本 |
| `sse(container)` | `SseSink` 工厂 |

各包共享的仓储级夹具在 `fireside_store.testing`（D-056）：

```python
async def test_x(tmp_path):
    env = await make_env(tmp_path)            # Env(db, repos, clock: FrozenClock, bus, events: 已派发事件列表)
    s = await seed(env)                       # 灰港小世界 + 一部剧本 + 首幕草稿 → Seeded(world_id, channel_id, branch_id, act_id, …)
    async with env.write() as repos:          # 一个写事务：块结束提交、异常回滚；提交后事件进 env.events
        await some_use_case(repos, s.act_id, ...)
    async with env.read() as repos:           # 只读，不开事务；退出时关闭会话，下一次读看到最新数据
        assert await repos.acts.get(s.act_id) is not None
```

### 4.2 Hypothesis 策略（待实现目标）

当前没有 `backend/tests/strategies.py` 或 Hypothesis 依赖；已存在的固定种子随机属性测试仍需保留。下面描述未来生成器与收缩要求。

| 策略 | 生成 | 用于 |
|---|---|---|
| `act_trees(max_nodes=40, max_children=3)` | 随机有根树（`parent_act_id`），附 `depth`；返回 `nodes, parent_of` | AC-TLN-05：`lineage` 沿父链、`fork_point` 为 LCA（用暴力算法对照） |
| `permission_matrices()` | 覆盖 `preset ∈ {screenwriter, trpg, custom}`，`custom` 随机字段后过滤掉违反蕴含约束的样本；另有 `invalid_matrices()` 只生成违反者 | AC-CHN-01、V-3b |
| `channel_topologies(chars=3..6, acts=5..10, privates=0..3 per act)` | 角色集合、每幕在场子集（≥ 2）、每幕若干私聊子集（大小 2..在场数−1）、每个（子）channel 若干事件；**事件文本 = `f"<{uuid4}>"` 唯一标记** | V-1a / V-10b：对每个非成员 `hydrate` 输出断言不含该私聊任一标记；对成员断言含 |
| `triples()` | 受控 13 谓词 × 实体对 × 可选字面量；`single_valued_pairs()` 生成同主语同单值谓词不同宾语的两条 | AC-WLD-04、AC-CUR-03 |
| `direction_texts()` | 混合台词样文本（引号 + 说/道）与意图文本 | AC-REH-09 规则检测无误报 / 漏报的边界样本 |
| `event_sequences()` | 交替 main / sub 的写入顺序 | AC-CHN-03 seq 全序 |

`derandomize=True` 保证 CI 可重复；失败样本保存到仓库外任务临时目录的 Hypothesis 数据库（CI 上传为 artifact）。

### 4.3 不变式测试配方（V-1a / V-2a / V-2b / V-10b 的骨架）

```python
@given(topo=channel_topologies())
@settings(max_examples=500)
def test_V1a_non_member_hydration_has_no_private_text(container_factory, topo):
    c = container_factory(distiller=DeterministicDistiller(), monologuer=DeterministicMonologuer())
    ids = materialize(c, topo)                        # 建世界/channel/幕/子channel/事件，全部定稿
    for act in ids.acts:
        for seat in ids.seats:
            ctx = c.memory.hydrate(seat, act, upto_seq=None).render()      # 纯文本视图
            for sub in topo.privates_in(act):
                markers = topo.markers_of(sub)
                if seat in sub.members: assert all(m in ctx for m in markers)
                else:                   assert_no_leak(ctx, markers)       # 字面子串
            # 降级摘要允许出现，但它是模板文本，不含任何标记

def test_V2a_hydrate_is_pure(container, committed_lineage):
    a = container.memory.hydrate(seat, act, upto_seq=None)
    b = container.memory.hydrate(seat, act, upto_seq=None)
    assert_same_context(a, b)

def test_V2b_fork_shares_prefix_and_hits_cache(container, forked_pair, provider_control):
    fork = forked_pair.fork_act
    provider_control.reset()
    ctx_a = container.memory.hydrate(seat, forked_pair.a_tip, None)
    ctx_b = container.memory.hydrate(seat, forked_pair.b_tip, None)
    assert prefix_segments(ctx_a, upto=fork) == prefix_segments(ctx_b, upto=fork)
    assert not [r for r in provider_control.calls if r.purpose == Purpose.distill and r.act_id in lineage(fork)]
```

`materialize()` / `assert_no_leak()` 是以上伪码的目标辅助函数；当前未提供统一的 `tests/asserts.py` / `tests/builders.py`，相应断言在各包测试中。后续可抽取共享语义，不能据此假称文件已存在。

## 5. 门禁 1：架构与扫描

### 5.1 当前 AST 架构检查

`backend/tests/test_architecture.py` 检查主要分层、领域 IO、两个网关的提供方 SDK 边界及 pydantic-ai 提供方构造边界。运行 `uv run pytest tests/test_architecture.py -q`，不需要 import-linter。具体层级和当前边界见 `00-monorepo.md §2`。

### 5.2 专项 AST 扫描目标

模式字面量白名单当前内嵌在上述 Python 测试中；`no-module-mutable-state`、`no-cross-call-cache` 等更细专项规则和独立 `tests/arch/allow/` 文件体系尚未完整实现。下表保留待补的检查要求。

| 规则 | 检查 | 白名单 | 对应 |
|---|---|---|---|
| `mode-enum-whitelist` | 任何对 `Preset` / `PermissionMatrix.preset` / 字面量 `"trpg"` `"screenwriter"` 的比较或分派出现在白名单以外的模块 → 失败 | `fireside_channel/domain/permissions/{matrix,presets}.py`、`fireside_server/dto/*.py`、`fireside_samples`、各 `tests/` | V-3a |
| `no-module-mutable-state` | `fireside_memory` / `fireside_rehearsal` 内模块级 `Assign` 目标为 `dict/list/set` 字面量或调用、或类属性为可变容器 → 失败；`Final` + 不可变类型放行 | `ContinuousActorHarness`（`fireside_cli.bench`，T-CLI-11）——它不在这两个包内，只登记说明 | V-2c |
| `no-cross-call-cache` | 上述两包内 `functools.lru_cache` / `cache` 装饰器、以 `self._cache` 命名的属性 → 失败（缓存必须经 `CacheStore` 端口且键含 `act_id`） | 无 | V-2c、INV-7 |
| `provider-sdk-import` | `import anthropic` / `openai` / `replicate` / `elevenlabs` / `stability_sdk` 出现在 `fireside_llm` / `fireside_mediagen` 之外 → 失败（现行主要边界已有 AST 检查）；`_providers` 子包只被各自 `gateway.py` import | 无 | V-9a |
| `no-media-in-hydration` | `fireside_memory` 内出现 `fireside_media` import 或 `MediaAsset` / `blob` 标识符 → 失败 | 无 | INV-2（素材不进上下文）|
| `no-io-in-domain-ast` | 领域包中 `open(` / `Path.write_*` / `sqlite3` 调用 | 无 | A3 |

目标白名单文件格式（尚未实现；拟放 `tests/arch/allow/*.txt`，每行一个模块路径或 `模块:符号`，`#` 注释）：

```
# mode-enum-whitelist.txt
fireside_channel.domain.permissions.matrix
fireside_channel.domain.permissions.presets
fireside_server.dto.*                 # 通配到子模块
fireside_samples.*
*.tests.*
# no-module-mutable-state.txt
fireside_memory.domain.vocab:ACTION_PHRASES   # Final[tuple[str, ...]]，误报登记示例
```

扫描器输出违规的 `文件:行:规则:片段`，并要求白名单条目必须仍被引用（未使用的白名单行同样失败，防止豁免腐化）。

### 5.3 数据与契约扫描目标

当前表分类与禁评分字段扫描在 `backend/tests/test_architecture.py`，没有 `tests/arch/scans/` 目录。其他逐项与设计对照的扫描仍需补齐。

| 扫描 | 方法 | 对应 |
|---|---|---|
| 表白名单 | 对临时库（`tmp_path`）跑全部迁移后读 `sqlite_master`，与当前 `backend/tests/test_architecture.py::test_tables_are_classified` 内的分类集合比对：每张表必须分类；资产表集合遵循 INV-4（包括 facts / events 的 knowledge、termination、audience 支撑表）；批注为元数据 | V-4a |
| OpenAPI 字段名 | `openapi_document(create_app(...))` 递归 `components.schemas.*.properties` 与 inline schema 的键名，正则 `/score\|rating\|grade\|rank\|quality/i` | V-8b、AC-SRV-06、AC-INS-08 |
| 错误码对照 | 解析 `design/30-contracts/04-errors.md` 表格 → 与 `ErrorCode` 与 `HTTP_STATUS_BY_CODE` 三方一致 | AC-KER-03 |
| 实时事件名对照 | 解析 `02-realtime.md` 事件列 → 与 `fireside_server.frame_mapping` 的输出名集合一致 | T-SRV 侧 |
| bench 措辞 | `fireside_cli/bench/templates/*.md` 不含判定词 | T-CLI-07 |

## 6. 门禁 2：单元、属性、数据库

### 6.1 数据库触发器与约束（`fireside-store/tests/test_immutability.py`，V-6a；具体触发器名以 `14-store.md` 为准）

| 用例 | 操作 | 期望 |
|---|---|---|
| T-STO-01 | 定稿幕的 `events` UPDATE / DELETE | RAISE（AC-STO-02、AC-CHN-08） |
| T-STO-02 | 定稿幕的受众快照行 UPDATE / DELETE | RAISE |
| T-STO-03 | 定稿幕的 `act_records` / `sub_channels` / `sub_channel_members` UPDATE / DELETE | RAISE |
| T-STO-04 | `acts.status` 由 `committed` 改为任何值；DELETE committed act | RAISE |
| T-STO-05 | `facts.statement` / `structured` UPDATE | RAISE；`knowledge` / `presentation` / `tags` UPDATE 放行（AC-WLD-05） |
| T-STO-06 | `facts` / `fact_terminations` DELETE | RAISE（不可变；撤回走终止记录） |
| T-STO-07 | `branches.tip_act_id` 前移到 parent ≠ 旧 tip 的幕 | RAISE（INV-6 的数据库层兜底；应用层先抛 `E_TIP_MOVED`） |
| T-STO-08 | 插入受众为空的事件 | 约束失败（AC-STO-03） |
| T-STO-09 | 草稿幕的事件 DELETE（回滚路径） | 放行 |
| T-STO-10 | 迁移两次；升级前备份存在 | AC-STO-01 |
| T-STO-11 | 预置 `running` run 后调用 `recover_interrupted` | run `failed(E_INTERRUPTED)`、其 `[first_seq,last_seq]` 事件已删（AC-STO-06） |
| T-STO-12 | 清空全部 `cache` 类别表后重算蒸馏 / 对照 | 与清空前一致（AC-STO-07，用确定性替身） |
| T-STO-13 | 两个连接并发写（线程） | 无 `database is locked` 异常泄漏（AC-STO-05） |
| T-STO-14 | native KNN、扩展缺失/失效及 FTS 降级相关回归 | 已知候选隔离与 fallback；真实 KNN/5000 fact 用例在 `fireside-memory/tests/test_retrieval_index.py`（AC-STO-04），未安装扩展时 native 用例跳过 |

### 6.2 单元与属性测试的组织

- 每个领域包 `tests/test_<aggregate>.py` 对应 `03-domain-model.md` 的一个实体或算法节（如 `test_effective_facts.py` 直接实现 §11.2 的四例 AC-WLD-02）。
- 属性测试沿用 `test_*.py` 收集约定，目标是在 docstring 中注明守护的 `V-` 编号。
- 计划抽取的共享断言辅助（当前未建立 `tests/asserts.py`）：`assert_no_leak(text, markers)`、`assert_same_context(a, b)`、`assert_seq_total_order(events)`、`assert_problem(resp, code)`。

## 7. 门禁 3：集成与契约

### 7.1 集成测试

- 入口统一走**应用服务**或 **HTTP**（`api` 夹具），不直接操作仓储；每个 AC 至少一个集成用例。
- 金路径集成脚本 `tests/test_golden_path.py` 与 `03-verification-matrix.md §5` 的步骤一一对应，作为 E2E 之前的"无浏览器版"。
- 并发用例（AC-TLN-02、AC-REH-12、AC-STO-05）用 `asyncio.Barrier` / 线程栅栏制造竟态，不靠 sleep。
- 事务边界用例：在组合用例第二步注入异常，断言第一步未落库（T-SRV-12）。

以下是按验收责任划分的目标测试清单，文件名不是当前目录清单。现行跨包入口在 `backend/tests/`（如 `test_golden_path.py`、`test_flows.py`、`test_access_routes.py`），领域场景也分布在各 lib 的测试中：

| 文件 | 覆盖 |
|---|---|
| `test_golden_path.py` | `03-verification-matrix.md §5` 全部步骤（无浏览器） |
| `test_one_act_loop.py` | AC-REH-01/02/03/04/06/07/08/13、AC-CHN-02/03/04、AC-TLN-01 |
| `test_branching.py` | AC-TLN-02/03/04/06/07、AC-REH-12、AC-INS-03/04、AC-CUR-06 |
| `test_curation_flow.py` | AC-CUR-02/03/04/05/07/08、AC-WLD-02/03、AC-INS-01/02 |
| `test_subchannels_and_views.py` | AC-CHN-05/06、AC-REH-05、AC-ACC-02、AC-MEM-03/06 |
| `test_export_import_roundtrip.py` | AC-EXP-01/02/05、AC-IMP-01/02/05 |
| `test_trpg_matrix.py` | AC-CHN-01（TRPG 约束）、AC-REH-14、AC-ADJ-02/03、AC-INS-07、V-3b |
| `test_recovery_and_concurrency.py` | AC-STO-05/06、AC-TLN-02（并发）、T-SRV-11 |
| `test_samples.py` | T-CLI-08/09 |
| `test_usage_ledger.py` | AC-LLM-02、AC-REH-08、V-9b（账本合计 == run.usage） |

目标：每个文件顶部 docstring 列出所覆盖的 AC；尚待实现的 `tests/tools/coverage_matrix.py` 据此生成"AC → 测试"矩阵，缺失项在门禁 3 的报告中列为警告（不阻断，但里程碑退出时必须为零）。

### 7.2 契约测试（schemathesis，待接入）

当前可导出运行时契约供核对：

```bash
uv run fireside openapi export --out /tmp/fireside-openapi.json
```

`frontend` 中的 `pnpm gen:api` 通过 `backend/scripts/export_contract.py` 导出 OpenAPI，再生成 `api-client/src/generated.ts`；`typedClient.ts` 基于 openapi-fetch 提供类型化调用。`pnpm check:api` 对快照与生成类型检查漂移，已接入 Verify；编译负例与真实请求回归覆盖方法、参数、响应、身份、错误和取消。schemathesis 依赖与状态化 job 仍待接入，不沿用未经固定版本验证的旧 CLI 参数示例。

## 8. 门禁 4：端到端

当前工程位于 `frontend/e2e/`，运行 `cd frontend && pnpm test:e2e`。`playwright.config.ts` 配置桌面 Chrome 与 iPhone 13 尺寸的 Chromium 项目；单 worker、不开重试，共用本次隔离服务。最近一次完整本地运行 24/24 通过；这是已记录批次的证据，后续源码变化须按影响范围重验。

| 项 | 当前实现 |
|---|---|
| 启动 | `e2e/server.mjs` 构建到系统临时目录并启动 `e2e/backend.py`；健康检查 `/api/v1/health`，不复用已有服务 |
| 数据与模型 | 真实 Container / SQLite；`model=test`、`memory.prewarm=false`；通过公开 API 安装示例和准备状态，正式交互由浏览器执行 |
| 故障注入 | 仅测试包装服务提供 `POST /__test/control` 设置延迟与失败调用；发行服务没有此端点 |
| 临时输出 | `FIRESIDE_TEST_ROOT` 或系统 `mkdtemp`；home、构建、screenshots、trace、results 均在仓库外 |
| 创作流程 | `creative-flow.spec.ts`：示例 → 推演 → 采纳 → 定稿 → 分线 → 对照 → 导出 / 再导入开桌 |
| 恢复 | `recovery.spec.ts`：失败、取消、刷新和断线恢复 |
| 作品 | `publications.spec.ts`：固定版本、阅读、独立取用及撤回 |
| 权限与规模 | `access-scale.spec.ts`：owner / guest、私聊成员隔离、刷新与换人、5000 事件窗口和交互 |

浏览器回归使用确定性模型；不对真实文本质量或音频听感作出验收结论。完整入口与范围见 `20-frontend/07-testing.md`。

## 9. Golden 文件（待接入的独立文件流程）

- 位置 `fireside-export/tests/golden/<sample>/{module.json, module.md, script.json, script.md}`，由示例世界 + `committed_lineage(3)`（含私聊、一次 event 终止）生成。
- 比对前归一化：删除 `generated_at`、`id`、`exp_` 前缀 id → 稳定占位 `<id:n>`（按出现顺序编号）。
- 目标更新流程：建立专用更新命令生成 diff（当前没有 `--update-golden` 选项） → PR 中必须附 diff 说明 → 评审人核对 AC-EXP-01（守卫仍在门口）与 AC-EXP-02（私下场次、无桌外）。
- 交换文档同时用 `exchange-1.1.schema.json` 校验（AC-EXP-03）；示例数据文件也用同一 schema（T-CLI-08）。

## 10. 地基验证台（B）

`bench` 的命令、子命令与指标定义在 `16-cli-and-samples.md §4.4`；这里只规定它在测试体系中的位置：

| 项 | 规则 |
|---|---|
| 门禁 | 无。它衡量的是模型与提示词，不是代码正确性 |
| 频率 | 每个里程碑结束前一次（`01-milestones.md` 硬规则 1 的补充）；`nightly-bench` 可选 |
| 输入固定 | 示例世界 + `bench_directions.json`，保证跨版本可比 |
| 输出 | `report.json`（机器可读，含逐回合上下文/原文/账本）+ `report.md`（观测句）；运行输出写仓库外任务临时目录，长期结论进入交付文档 |
| 自检 | 四个子命令均支持 `--allow-test`；foundation 两线和 fidelity 两副本各 12 幕、persona-drift / context-growth 各 12 幕已有离线记录（T-CLI-06） |
| 与 CI 测试的分工 | CI 断言"机制成立"（0 次调用、缓存命中、无泄漏）；bench 观测"效果如何"（衰减、趋同、膨胀、保真）。前者绿不代表后者好，后者的判读由人完成（PRD §13.1） |

## 11. 当前 CI 与剩余门禁目标

`.github/workflows/verify.yml` 在 push / pull_request 运行单个 Ubuntu job，使用 Python 3.13、Node 24 与锁定依赖。工作流已配置；本轮本地命令与安装验证通过，远端 CI 尚未运行，不能把配置文件等同于远端成功记录。

| 门禁 | 当前命令 / 范围 |
|---|---|
| 后端静态 | 仓库根 `backend/.venv/bin/python scripts/check_backend.py`；Ruff 与显式全源 Pyrefly |
| 单元 / 属性 / 数据库 / 集成 | `backend/.venv/bin/pytest -q --basetemp <系统临时目录>`；AST 架构检查与跨资源 ID 防误传回归也由此收集 |
| 可选依赖 | `uv sync --locked --extra pdf-import --extra pdf --extra vector`；安装 Pango 和中文字体，`FIRESIDE_REQUIRE_PDF=1` 要求真实 PDF 回归可执行 |
| 前端与契约漂移 | `pnpm typecheck`、`pnpm lint`、`pnpm test`、`pnpm check:api` |
| 浏览器 | 安装 Chromium 后 `pnpm test:e2e`；同一次门禁运行桌面/移动项目 |
| 发行安装 | `scripts/build_release.sh --out <系统临时目录>` → `scripts/smoke_release.sh --wheels <同目录>`；验证独立安装、静态托管和子路由 |
| 保留原型 | `node --test docs/prototypes/engine.test.mjs`，仅守护原型行为 |

尚未配置：Python 3.12/3.13 矩阵、独立无 vector extra job、Hypothesis 失败样本归档、schemathesis、覆盖率阈值和 nightly-bench。现有 vec/fallback 回归不等同于完成独立依赖环境矩阵。

真实模型验证不属于 CI：长程文本的连续性、总结抽取和中文音频人工听感仍待验收，详见 `40-delivery/06-implementation-audit.md`。bench 在调用前检查估算预算并累计关联账本，供应商实际费用仍可能高于估算；`--budget-usd` 不是实付硬上限。Foundry 工具链/客户端不在本轮验收与默认 CI 范围。

## 12. 覆盖率与稳定性

下表是保留的质量目标；覆盖率插件 / 按包门槛、quarantine / slow marker、AC 自动映射工具均未配置，不代表已经达标。

| 项 | 目标 / 规则 |
|---|---|
| 覆盖率 | 领域包（world / timeline / channel / memory / rehearsal / curation / insight / export / import / adjudication / access）行 ≥ 90%、分支 ≥ 80%；kernel / llm / store / server 行 ≥ 80%；cli 行 ≥ 70%。`pytest --cov --cov-branch --cov-fail-under` 按包配置 |
| 不变式测试豁免 | V-* 测试不计入覆盖率目标但**不可跳过**（`-m "not quarantine"` 之外无任何排除） |
| flaky | 禁用 `pytest-rerunfailures`；出现偶发失败：先修确定性（时钟 / 随机 / 竟态），修不掉的加 `@pytest.mark.quarantine` + issue 链接，最长 7 天，隔离期间从门禁排除但每日报告 |
| 模型非确定性 | 只允许出现在 `bench`；任何门禁测试若依赖真模型即为缺陷 |
| 测试数据 | 一律夹具生成，不落 fixture JSON（示例世界与 golden 除外） |
| 速度 | 单个单测 > 200 ms 需说明；集成测试用 `tmp_path` 临时文件库；E2E 用示例世界最小路径 |
| 命名 | `test_<行为>_<条件>_<期望>`；每个测试 docstring 首行写 `AC-…` 或 `V-…` 或 `T-…` 编号，便于用 `pytest --collect-only` 生成覆盖矩阵（`tests/tools/coverage_matrix.py` 输出 AC → 测试清单，评审时对照 `02-acceptance-criteria.md`） |
