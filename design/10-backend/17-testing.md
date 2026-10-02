# 17 · 后端测试策略与地基验证台

本文把 `40-delivery/03-verification-matrix.md` 的十类测试（U/P/A/D/I/C/G/E/S/B）落成后端的目录、命令、替身、生成器与 CI 配置。各模块文档第七节的 `T-<MOD>-nn` 用例都按这里的约定放置与运行。

## 1. 策略

| 原则 | 含义 |
|---|---|
| **不变式先于功能** | INV-1–INV-10 的测试（V-1a…V-10b）从 M1 起在 CI，功能测试后补也不能让它们变红（`01-milestones.md` 硬规则 2） |
| **CI 里没有真模型** | 门禁 1–4 只用 `test` 提供方与确定性替身；真模型只出现在 `bench`（非门禁） |
| **替身放在端口上** | 只替换 `Protocol`（Gateway、Distiller、Clock、Rng、仓储），不 monkeypatch 内部函数 |
| **仓储测试用真 SQLite 临时库** | 全部代码异步（D-056），pytest `asyncio_mode = "auto"`；领域纯函数直接测，涉及仓储的用例一律 `await make_env(tmp_path)` 建临时**文件**库（异步多连接下内存库不可靠），跑完整 Alembic 迁移与触发器 |
| **确定性** | 时间用 `FrozenClock`，随机用 `SeededRng`，模型输出用哈希选择脚本；任何 `sleep` / 墙钟 / 网络都是缺陷 |
| **测试读设计文档** | 错误码表、SSE 事件表、禁用词表等"文档即规范"的地方，测试直接解析 `design/` 中的表格比对（防漂移） |
| **金字塔** | 数量级：U/P ≫ I ≫ C ≫ E；E2E 只覆盖金路径与 INV-1 的 DOM 断言 |

## 2. 十类测试一览

| 类 | 目录 | 命令 | 门禁 | 备注 |
|---|---|---|---|---|
| U 单元 | `packages/*/tests/unit/` | `uv run pytest -m unit` | 2 | 领域纯函数；涉及仓储的用临时库（`make_env`） |
| P 属性 | `packages/*/tests/property/` | `uv run pytest -m property --hypothesis-profile=ci` | 2 | `ci` profile：`max_examples=300`、`deadline=None`、`derandomize=True` |
| A 架构 | `backend/tests/arch/` | `uv run lint-imports && uv run pytest tests/arch` | 1 | import-linter + AST 扫描 |
| D 数据库 | `packages/fireside-store/tests/` | `uv run pytest packages/fireside-store` | 2 | 触发器、约束、迁移、恢复 |
| I 集成 | `backend/tests/integration/` + `packages/fireside-server/tests/integration/` | `uv run pytest -m integration` | 3 | 容器 + `tmp_path` 临时库 + `TestProvider` |
| C 契约 | `packages/fireside-server/tests/contract/` | `uv run pytest -m contract`（内部起 app 跑 schemathesis） | 3 | 另有前端 codegen diff job |
| G Golden | `packages/fireside-export/tests/golden/` | `uv run pytest -m golden` | 2 | 更新需 `--update-golden` + 评审 |
| E 端到端 | `frontend/packages/e2e/` | `pnpm e2e`（后端由 Playwright `webServer` 拉起） | 4 | 后端只提供接口（§8） |
| S 扫描 | `backend/tests/arch/scans/` | `uv run pytest tests/arch/scans` | 1 | 表白名单、OpenAPI 字段、bench 措辞 |
| B 验证台 | `fireside bench …` | 手动 / 夜间 | 无 | 报告归档 |

pytest markers 在根 `pyproject.toml` 注册：`unit property integration contract golden arch quarantine slow`。

## 3. 替身目录（`backend/tests/doubles/`，作为 `fireside-testing` 内部 dev 包安装，不发布）

| 替身 | 替换的端口 | 行为 | 用于 |
|---|---|---|---|
| `TestProvider` | `fireside_llm.ProviderAdapter`（经 `FIRESIDE_MODEL=test` 或容器 `overrides`） | 按 `purpose` 从 `scripts/<purpose>.json` 哈希选择输出；`output_schema` 校验；用量 token=字符估算、cost=0。控制句柄 `TestProviderControl`：`fail_on_call(n)`、`fail_always()`、`invalid_output_on_call(n)`、`latency_ms(x)`、`forbid_all_calls()`、`calls: list[CallRecord]`（断言调用次数与 purpose 序列） | AC-LLM-03/04、AC-REH-04、V-5b、AC-INS-03、AC-EXP-05 |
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

替身的接口片段（与 `02-llm.md §4.8`、`06-memory.md` 的端口签名一致）：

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

### 4.1 pytest 夹具（`backend/tests/conftest.py`）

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
| `api(container)` | `httpx.AsyncClient(app=create_app(...))`；`api.as_seat(seat_id)` 返回带查询参数的副本 |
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

### 4.2 hypothesis 策略（`backend/tests/strategies.py`）

| 策略 | 生成 | 用于 |
|---|---|---|
| `act_trees(max_nodes=40, max_children=3)` | 随机有根树（`parent_act_id`），附 `depth`；返回 `nodes, parent_of` | AC-TLN-05：`lineage` 沿父链、`fork_point` 为 LCA（用暴力算法对照） |
| `permission_matrices()` | 覆盖 `preset ∈ {screenwriter, trpg, custom}`，`custom` 随机字段后过滤掉违反蕴含约束的样本；另有 `invalid_matrices()` 只生成违反者 | AC-CHN-01、V-3b |
| `channel_topologies(chars=3..6, acts=5..10, privates=0..3 per act)` | 角色集合、每幕在场子集（≥ 2）、每幕若干私聊子集（大小 2..在场数−1）、每个（子）channel 若干事件；**事件文本 = `f"<{uuid4}>"` 唯一标记** | V-1a / V-10b：对每个非成员 `hydrate` 输出断言不含该私聊任一标记；对成员断言含 |
| `triples()` | 受控 13 谓词 × 实体对 × 可选字面量；`single_valued_pairs()` 生成同主语同单值谓词不同宾语的两条 | AC-WLD-04、AC-CUR-03 |
| `direction_texts()` | 混合台词样文本（引号 + 说/道）与意图文本 | AC-REH-09 规则检测无误报 / 漏报的边界样本 |
| `event_sequences()` | 交替 main / sub 的写入顺序 | AC-CHN-03 seq 全序 |

`derandomize=True` 保证 CI 可重复；失败样本由 hypothesis 数据库落到 `.hypothesis/`（CI 上传为 artifact）。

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

`materialize()` 与 `assert_no_leak()` 在 `tests/asserts.py` / `tests/builders.py`，供 memory、channel、access、server 四处复用同一份泄漏检测语义。

## 5. 门禁 1：架构与扫描

### 5.1 import-linter（`backend/.importlinter`）

三份合同见 `00-monorepo.md §2`：`领域分层`、`领域包不做 IO`、`只有两个网关能碰提供方 SDK`（V-9a，`llm` 与 `mediagen`）。运行 `lint-imports`；任一违规输出违规链并失败。

### 5.2 AST 扫描（`backend/tests/arch/test_ast_rules.py`，基于 `ast` 模块，白名单文件 `tests/arch/allow/*.txt`）

| 规则 | 检查 | 白名单 | 对应 |
|---|---|---|---|
| `mode-enum-whitelist` | 任何对 `Preset` / `PermissionMatrix.preset` / 字面量 `"trpg"` `"screenwriter"` 的比较或分派出现在白名单以外的模块 → 失败 | `fireside_channel/domain/permissions/{matrix,presets}.py`、`fireside_server/dto/*.py`、`fireside_samples`、各 `tests/` | V-3a |
| `no-module-mutable-state` | `fireside_memory` / `fireside_rehearsal` 内模块级 `Assign` 目标为 `dict/list/set` 字面量或调用、或类属性为可变容器 → 失败；`Final` + 不可变类型放行 | `ContinuousActorHarness`（`fireside_cli.bench`，T-CLI-11）——它不在这两个包内，只登记说明 | V-2c |
| `no-cross-call-cache` | 上述两包内 `functools.lru_cache` / `cache` 装饰器、以 `self._cache` 命名的属性 → 失败（缓存必须经 `CacheStore` 端口且键含 `act_id`） | 无 | V-2c、INV-7 |
| `provider-sdk-import` | `import anthropic` / `openai` / `replicate` / `elevenlabs` / `stability_sdk` 出现在 `fireside_llm` / `fireside_mediagen` 之外 → 失败（与 import-linter 互为冗余）；`_providers` 子包只被各自 `gateway.py` import | 无 | V-9a |
| `no-media-in-hydration` | `fireside_memory` 内出现 `fireside_media` import 或 `MediaAsset` / `blob` 标识符 → 失败 | 无 | INV-2（素材不进上下文）|
| `no-io-in-domain-ast` | 领域包中 `open(` / `Path.write_*` / `sqlite3` 调用 | 无 | A3 |

白名单文件格式（`tests/arch/allow/*.txt`，每行一个模块路径或 `模块:符号`，`#` 注释）：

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

### 5.3 扫描（`backend/tests/arch/scans/`）

| 扫描 | 方法 | 对应 |
|---|---|---|
| 表白名单 | 对临时库（`tmp_path`）跑全部迁移后读 `sqlite_master`，与 `tests/arch/allow/tables.toml` 比对：每张表必须登记且带类别 `asset \| attribute \| structure \| meta \| cache \| system`；`asset` 类别必须**恰等于** `{facts, fact_terminations, events}`；`annotation*` 必须为 `meta` | V-4a |
| OpenAPI 字段名 | `openapi_document(create_app(...))` 递归 `components.schemas.*.properties` 与 inline schema 的键名，正则 `/score\|rating\|grade\|rank\|quality/i` | V-8b、AC-SRV-06、AC-INS-08 |
| 错误码对照 | 解析 `design/30-contracts/04-errors.md` 表格 → 与 `ErrorCode` 与 `HTTP_STATUS_BY_CODE` 三方一致 | AC-KER-03 |
| SSE 事件名对照 | 解析 `02-sse-events.md` 事件列 → 与 `server.sse.mapping` 的输出名集合一致 | T-SRV 侧 |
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
| T-STO-14 | `sqlite-vec` 有 / 无两环境 | 向量检索结果一致（AC-STO-04；CI 矩阵 §11） |

### 6.2 单元与属性测试的组织

- 每个领域包 `tests/unit/test_<aggregate>.py` 对应 `03-domain-model.md` 的一个实体或算法节（如 `test_effective_facts.py` 直接实现 §11.2 的四例 AC-WLD-02）。
- 属性测试文件名以 `prop_` 开头，每个测试注明守护的 `V-` 编号。
- 断言辅助（`tests/asserts.py`）：`assert_no_leak(text, markers)`、`assert_same_context(a, b)`、`assert_seq_total_order(events)`、`assert_problem(resp, code)`。

## 7. 门禁 3：集成与契约

### 7.1 集成测试

- 入口统一走**应用服务**或 **HTTP**（`api` 夹具），不直接操作仓储；每个 AC 至少一个集成用例。
- 金路径集成脚本 `tests/integration/test_golden_path.py` 与 `03-verification-matrix.md §5` 的步骤一一对应，作为 E2E 之前的"无浏览器版"。
- 并发用例（AC-TLN-02、AC-REH-12、AC-STO-05）用 `asyncio.Barrier` / 线程栅栏制造竟态，不靠 sleep。
- 事务边界用例：在组合用例第二步注入异常，断言第一步未落库（T-SRV-12）。

跨包集成用例文件（`backend/tests/integration/`）与覆盖的 AC：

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

每个文件顶部 docstring 列出所覆盖的 AC，`tests/tools/coverage_matrix.py` 据此生成"AC → 测试"矩阵，缺失项在门禁 3 的报告中列为警告（不阻断，但里程碑退出时必须为零）。

### 7.2 契约测试（schemathesis）

```
uv run fireside openapi export --out /tmp/openapi.json
FIRESIDE_HOME=$(mktemp -d) FIRESIDE_MODEL=test fireside demo --no-open --port 8765 &   # 有数据的服务
schemathesis run /tmp/openapi.json --base-url http://127.0.0.1:8765/api/v1 \
  --checks all --stateful=links --hypothesis-max-examples=50 --request-timeout=5000 \
  --exclude-checks response_time \
  --exclude-operation-id 'acts_summarize|branches_advance|insight_fold|imports_rulebook' \   # 长任务与上传另测
  --header 'X-Test-Run: 1'
```

- 回环访问无需 `Authorization`；非回环场景另有单测（T-SRV-15）。
- `links` 由 `openapi.py` 定义（创建→读取链），使状态化测试能构造有效 id。
- 断言：无 5xx；响应体符合 schema；`problem+json` 的 `code` ∈ `ErrorCode`。
- 前端 job：`pnpm gen:api && git diff --exit-code packages/api-client/src/generated`（`20-frontend/00-monorepo.md §4`）。

## 8. 门禁 4：端到端（后端提供的接口）

| 项 | 约定 |
|---|---|
| 启动 | Playwright `webServer`: `FIRESIDE_HOME=<tmp> FIRESIDE_MODEL=test FIRESIDE_SERVER__PORT=8765 fireside serve --no-open`；健康检查 `/api/v1/health` |
| 数据 | 用例通过界面点击"开局"安装示例（与用户路径一致）；需要预置多幕时调用 `POST /samples/{name}/install` 后经 API 用 `TestProvider` 推幕（`e2e/fixtures/seed.ts` 封装） |
| 确定性 | `TestProvider` 脚本输出含 `〔test〕` 前缀；E2E 断言事件出现与顺序，不断言剧情文本 |
| INV-1 DOM 断言 | 私聊事件文本含唯一标记（seed 时注入 `HumanTurn` 写入含 `<leak-marker>` 的私聊事件）→ 角色视图 DOM 不含该标记（V-1d） |
| 头 | 每个响应带 `X-LLM-Calls`（test 模式），E2E 对"对照"页断言为 `0` |
| 隔离 | 每个 spec 文件独立 `FIRESIDE_HOME`；并行度由 Playwright workers 决定，各自端口 |

E2E 种子夹具与后端的契约（`e2e/fixtures/seed.ts` 只调用公开 API，不依赖任何测试专用端点）：

| 需要 | 调用 |
|---|---|
| 一部有 3 幕定稿的剧本 | `POST /samples/{name}/install` → 循环 3 次：`POST /branches/{id}/acts` → `POST /acts/{id}/runs` → 轮询 `GET /runs/{id}` 至 `succeeded` → `POST /acts/{id}/commit` |
| 一条含泄漏标记的私聊 | 在草稿幕 `POST /acts/{id}/sub-channels {kind: private}` → `PATCH /seats/{id}` 把成员换成 human → `POST /sub-channels/{id}/messages {text: "<leak-marker-…>"}` → `POST /sub-channels/{id}/close` |
| 两条可对照的分支 | `POST /channels/{id}/branches {from_act_id}` → 各推 1 幕 |
| 一个 `awaiting_human` 的 run | 把一个席位换成 human 后开跑，轮询到 `awaiting_human` |

以上全部在 `FIRESIDE_MODEL=test` 下秒级完成；若某步需要 > 10 s，说明 `TestProvider` 的 `latency_ms` 被误设或后端有真实等待。

## 9. Golden 文件

- 位置 `fireside-export/tests/golden/<sample>/{module.json, module.md, script.json, script.md}`，由示例世界 + `committed_lineage(3)`（含私聊、一次 event 终止）生成。
- 比对前归一化：删除 `generated_at`、`id`、`exp_` 前缀 id → 稳定占位 `<id:n>`（按出现顺序编号）。
- 更新流程：`uv run pytest -m golden --update-golden` 生成 diff → PR 中必须附 diff 说明 → 评审人核对 AC-EXP-01（守卫仍在门口）与 AC-EXP-02（私下场次、无桌外）。
- 交换文档同时用 `exchange-1.0.schema.json` 校验（AC-EXP-03）；示例数据文件也用同一 schema（T-CLI-08）。

## 10. 地基验证台（B）

`bench` 的命令、子命令与指标定义在 `16-cli-and-samples.md §4.4`；这里只规定它在测试体系中的位置：

| 项 | 规则 |
|---|---|
| 门禁 | 无。它衡量的是模型与提示词，不是代码正确性 |
| 频率 | 每个里程碑结束前一次（`01-milestones.md` 硬规则 1 的补充）；`nightly-bench` 可选 |
| 输入固定 | 示例世界 + `bench_directions.json`，保证跨版本可比 |
| 输出 | `report.json`（机器可读，供后续画图）+ `report.md`（观测句），归档 `design/40-delivery/bench-reports/` |
| 自检 | `--allow-test` 下用 `TestProvider` 跑通全部子命令（T-CLI-06），保证脚本本身不坏 |
| 与 CI 测试的分工 | CI 断言"机制成立"（0 次调用、缓存命中、无泄漏）；bench 观测"效果如何"（衰减、趋同、膨胀、保真）。前者绿不代表后者好，后者的判读由人完成（PRD §13.1） |

## 11. CI 配置

```yaml
jobs:
  gate1-arch:      { python: "3.12", run: lint-imports · pytest tests/arch · ruff · mypy --strict }
  gate2-unit:      { matrix: python [3.12, 3.13],  run: pytest -m "unit or property or golden" · pytest packages/fireside-store }
  gate2-store-vec: { matrix: sqlite_vec [present, absent], run: pytest packages/fireside-store -k vector }   # AC-STO-04
  gate3-integ:     { python: "3.12", needs: gate2, run: pytest -m "integration or contract" }
  gate4-e2e:       { needs: gate3, run: pnpm e2e --grep @golden-path }   # 主干全量
  nightly-bench:   { schedule, manual, secrets: provider keys, run: fireside bench foundation --yes --budget-usd 5 → upload report }
```

- `uv` 缓存按 `uv.lock` 哈希；`.hypothesis/` 失败样本作为 artifact 上传。
- 时间预算：门禁 1 < 2 min，门禁 2 < 5 min，门禁 3 < 8 min，门禁 4 < 10 min；超时视为失败并要求拆分或标 `slow`（`slow` 只在主干跑）。
- `nightly-bench` 使用仓库 secrets 中的 key，`--budget-usd` 硬上限；报告以 artifact 形式保存，人工挑选后归档到 `design/40-delivery/bench-reports/`。

## 12. 覆盖率与稳定性

| 项 | 目标 / 规则 |
|---|---|
| 覆盖率 | 领域包（world / timeline / channel / memory / rehearsal / curation / insight / export / import / adjudication / access）行 ≥ 90%、分支 ≥ 80%；kernel / llm / store / server 行 ≥ 80%；cli 行 ≥ 70%。`pytest --cov --cov-branch --cov-fail-under` 按包配置 |
| 不变式测试豁免 | V-* 测试不计入覆盖率目标但**不可跳过**（`-m "not quarantine"` 之外无任何排除） |
| flaky | 禁用 `pytest-rerunfailures`；出现偶发失败：先修确定性（时钟 / 随机 / 竟态），修不掉的加 `@pytest.mark.quarantine` + issue 链接，最长 7 天，隔离期间从门禁排除但每日报告 |
| 模型非确定性 | 只允许出现在 `bench`；任何门禁测试若依赖真模型即为缺陷 |
| 测试数据 | 一律夹具生成，不落 fixture JSON（示例世界与 golden 除外） |
| 速度 | 单个单测 > 200 ms 需说明；集成测试用 `tmp_path` 临时文件库；E2E 用示例世界最小路径 |
| 命名 | `test_<行为>_<条件>_<期望>`；每个测试 docstring 首行写 `AC-…` 或 `V-…` 或 `T-…` 编号，便于用 `pytest --collect-only` 生成覆盖矩阵（`tests/tools/coverage_matrix.py` 输出 AC → 测试清单，评审时对照 `02-acceptance-criteria.md`） |
