# 后端实现约定（v3：全异步 + ORM + IoC）

本文件把 `design/` 的设计落成**代码层面的统一约定**，并钉死跨包接口。设计依据始终是 `design/`；这里只补充"怎么写代码"。
v2 起持久化与应用层照 `puzle-apps` 的写法：**SQLAlchemy 2 异步 ORM + 上下文会话 + `@transaction` 装饰器 + Alembic**，全部代码 `async`。
v3 起依赖装配照 `puzle-script-agent` 的 IoC：**`dependency-injector` 容器 + `BaseService` 字段注入**（见 §3.1）。

## 0. 布局

- 后端包在 `backend/libs/fireside-<ctx>/src/fireside_<ctx>/`（`backend/packages/` 是旧 MVP 代码，不是 workspace 成员，不要碰）。
- 领域包：`domain/`（领域模型、值对象、纯函数、`ports.py`）、`application/`（用例 = `BaseService`，`application/__init__.py` 导出全部 Service）、`config.py`（本包配置段）、`__init__.py`（公开 API）。
- IoC 机制在 `fireside_ioc`（`ApplicationContainer`、`BaseService`、loader）；仓储绑定在 `fireside_store.bindings`；应用组装（组合根）在 `fireside_server.container`。
- 持久化全部在 `fireside_store`：`orm/`（基类、列类型、会话、事务、仓储基类、异常翻译）、`entities/`（ORM 实体，一个限界上下文一个模块）、`repos/`（仓储实现）、`schema/`（Alembic：`env.py`、`versions/`、`baseline/schema.sql`）、`database.py`（引擎 + 迁移 + 维护）、`repositories.py`（`SqlRepositories` 容器）。
- 测试：`backend/libs/fireside-<ctx>/tests/test_*.py`；跨包集成测试在 `backend/tests/`。运行：`cd backend && uv sync && uv run pytest -q`。

## 1. 硬性要求（用户指定）

1. **日志**：每个模块 `logger = logging.getLogger(__name__)`；**不得**配置 handler / level / basicConfig。多打日志：用例入口与结果（info，带 id）、降级 / 回退（warning）、细节（debug）、异常（exception）。
2. **配置**：Dynaconf + 多个 YAML + Pydantic（`fireside_kernel.config.load_config`）。各包 `config.py` 定义 `XxxConfig(BaseModel)`，所有字段有缺省值；根模型 `FiresideConfig` 在 `fireside_server.config`。
3. **ORM**：表结构用 ORM 实体描述（`fireside_store/entities`），仓储用 SQLAlchemy 语句写查询；不要再写裸 SQL 字符串（触发器 / 视图 / FTS 除外，它们在 `schema/baseline/schema.sql` 与 Alembic 修订里）。
4. **有类型的数据**：结构化数据一律用 frozen dataclass / Pydantic 模型 / NamedTuple 表示，**尽量不用 `dict`**。JSON 列在实体上就是有类型的（`JsonOf(T)`）；DTO 是 Pydantic 模型；跨函数传的"一包东西"写成 dataclass。只有真正开放的形状（例如第三方原样透传的载荷）才允许 `dict[str, Any]`，并注释原因。
5. **类型检查与钩子**：pyrefly 最严配置（见 `pyproject.toml [tool.pyrefly]`）+ ruff；提交前由 prek 跑（`.pre-commit-config.yaml`，见 §8）。新代码必须全量标注、不留隐式 `Any`；参数 / 返回值不得写裸 `Any`（ruff `ANN401`），真正开放的形状写 `# noqa: ANN401 - <原因>`。
6. **IoC**：用例写成 `BaseService`，依赖写成有类型的字段，由容器注入（§3.1）。

## 2. 代码约定

- Python ≥ 3.12，类型标注齐全；覆写父类方法加 `@override`。
- **领域模型 = `@dataclass(frozen=True, kw_only=True)`**（列表字段用 `tuple[...]`，修改用 `dataclasses.replace`）；对外 / 受限输出 / 配置用 Pydantic。时间是 aware UTC `datetime`（Service 字段 `clock: Clock`，`self.clock.now()`）。
- id：`fireside_kernel.ids.new_<x>_id()`（带前缀的 ULID 文本）。错误：`fireside_kernel.errors` 的 `DomainError` 族。用户可见文案中文，避开 `design/00-foundation/06-glossary.md §7` 禁用词。
- 领域事件：`self.collector.collect(Evt(...))`（字段 `collector: EventCollector`）；最外层事务提交成功后才派发到总线，回滚即丢弃。
- **全异步**：仓储方法、用例、网关调用、路由、后台任务一律 `async def`。阻塞操作（Pillow、文件 IO、`zipfile`、同步库）用 `await asyncio.to_thread(...)`。不得在事件循环里 `time.sleep`。

## 3. 事务与会话 —— 最重要

照 `puzle-apps`（`puzle_repository.contexts` / `decorator.transaction`）：

- **会话在上下文变量里**（`fireside_store.orm.session.get_current_session()`），每个 asyncio 任务一个；仓储无状态，从上下文取会话。
- **事务边界只在组合层**：server 路由、后台任务步骤、CLI 命令用 `@transaction`（或 `async with transaction_scope():`）。嵌套调用并入外层事务（虚拟嵌套），只有最外层提交。**用例从不开 / 提交事务**。
- **用例**是 `BaseService` 的 `async` 方法（§3.1）。仓储无状态、会话在上下文里，所以 Service 是进程级单例，事务由调用方决定。
- **只读路径不加装饰器**：首次查询自动开启延迟事务（WAL 下不挡写），HTTP 请求结束时由中间件关闭会话。
- **写事务必须短**：`BEGIN IMMEDIATE` 持 SQLite 写锁。**任何模型调用（LLM / 图像 / 音频）都不得发生在写事务内**——网关检查 `fireside_kernel.context.write_transaction`，在写事务里调用模型会直接抛 `RuntimeError`。需要"读 → 调模型 → 写"的流程：先读（不加事务）→ 调模型 → `async with transaction_scope():` 写结果（"预计算 + 回放"模式不变）。
- 比 store 低层又要自己写一笔的包（llm 账本、memory 缓存、agents 调用记录、rehearsal 执行器）接收 `fireside_kernel.repositories.TransactionScope` 端口（组合根注入 `fireside_store.transaction_scope`）。
- 数据库异常：仓储写操作经 `BaseRepository._flush()` / `_execute()`，当场翻译成 `DomainError`（触发器 `ERR:<CODE>`、UNIQUE、FK、CHECK）；`@transaction` 提交时同样翻译。

## 3.1 IoC（照 puzle-script-agent 的 `puzle-script-ioc`）

- **机制**（`fireside_ioc`，不含业务）：`ApplicationContainer(DynamicContainer)`——`await c.load(Svc)` 按需构造并缓存 Service 单例；`c.bind(Proto, factory)` / `bind_async` / `bind_instance` 把类型绑定到实现；`c.provide(Svc, fake)` 顶替 Service（测试替身，须在首次 `load` 前）；`await c.dispose()` 回收资源。
- **Service**：`class XService(BaseService)` 自动成为 kw_only dataclass；依赖写成**有类型的字段**，`construct` 时解析：字段类型是 `BaseService` 子类 → `load`；是已绑定的类型 → `resolve`；有缺省值的字段是私有状态，不解析。**方法名 = 用例名**，每个 application 模块一个 Service。
- **三条规则（用户指定）**
  1. **Protocol 依赖**正常 import，字段直接注解为 Protocol：`entities: EntityRepository`（仓储 Protocol 来自各包 `domain/ports.py`）。
  2. **Service 依赖**用字符串字面量类型，并且只在 `if TYPE_CHECKING:` 下 import：`fact_service: FactService`。运行时按**类名**从登记表解析，所以 Service 类名全局唯一；组合根 / 测试夹具要先 import 全部 Service 包（`fireside_store.bindings.register_services()`）。
  3. **实现用局部 import**：具体实现（Sql 仓储、适配器、网关、具体 Service 类）只在组合根的绑定工厂 / 依赖函数体内 import。
- **仓储绑定**（`fireside_store.bindings.install`）：自动读出各包聚合 Protocol（`WorldRepos` 等）的"属性名 → 仓储 Protocol"，绑定到 `SqlRepositories` 的同名属性。**新增仓储**：在 `SqlRepositories` 加属性，在所属包的聚合 Protocol 加同名属性（返回类型是该仓储的 Protocol），Service 字段用同名同类型即可。另绑 `Clock`、`EventCollector`、`TransactionScope`、聚合 Protocol 本身。
- **组合根**（`fireside_server.container.Container`，继承 `ApplicationContainer`）：建基础设施（数据库、网关、文件存储、任务、推送），绑定全部非仓储端口（配置段、网关、探针、Agent、钩子 …）。`overrides={类型: 实例}` 在缺省绑定后覆盖。
- **路由**：`fireside_server.deps` 为每个 Service 生成一个依赖函数（返回类型是 `TYPE_CHECKING` 字符串注解，函数体内局部 import 实现），路由写 `svc: XService = Depends(x_service)`。
- 每次调用带运行时参数构造的对象（如 `RepoAuthorLens(channel_id=…)`）保持普通类，参数用仓储 Protocol，由持有字段的 Service 现场构造。

## 4. 持久化（`fireside_store`）

- **实体**：`fireside_store/entities/<ctx>.py`，`class XxxEntity(Base)`（`Base = MappedAsDataclass + DeclarativeBase`），与 `schema/baseline/schema.sql` 一一对应（`tests/test_entities_match_schema.py` 守护）。时间列 `Mapped[datetime]`（`UtcDateTime`，存 ISO 文本），JSON 列 `mapped_column("xxx_json", JsonOf(T))`，属性名去掉 `_json` 后缀。
- **实体 ↔ 领域对象**：实体上写 `def to_domain(self) -> Domain` 与 `@classmethod def from_domain(cls, d: Domain) -> Self`。仓储**只返回领域对象**，不把实体泄露给领域包（领域包不能 import SQLAlchemy）；转换后实体不再被访问（避免异步下的懒加载）。
- **仓储**：`fireside_store/repos/<ctx>.py`，`class SqlXxxRepository(BaseEntityRepository[XxxEntity])`，查询用 `select / update / delete`，方法 `async`，返回领域对象 / NamedTuple / dataclass。
- **`SqlRepositories`**：`fireside_store/repositories.py`，一个 dataclass，字段 = 全部仓储实例 + `clock`；`collect(event)` 转给当前事务。新增仓储时在这里加字段。
- **迁移**：Alembic（`fireside_store/schema`）。基线 `0001_baseline` 执行 `baseline/schema.sql`；以后的 schema 变化写新修订：`uv run alembic -c alembic.ini revision --autogenerate -m "..."`，检查生成的内容（SQLite 用 batch 模式），触发器 / 视图写 `op.execute` 的原样 SQL（经 `op.get_bind().exec_driver_sql`）。旧库（带 `schema_migrations`）首次启动时由 `legacy_migrations` 补齐后 stamp 基线。
- `Database(path)`：`await db.migrate()`、`db.bind(bus=, clock=)`（设为进程当前库）、`backup / restore / integrity_check / clear_caches / checkpoint / writable`（同步 sqlite3 在线程里跑）。

## 5. 钉死的跨包接口（异步版）

### 5.1 `fireside_llm`
```python
class Gateway:
    async def acall(self, purpose, messages, *, ctx, output_schema=None, max_tokens=None, temperature=None, timeout_s=None) -> tuple[Any, Usage]
    def metered(self, purpose, ctx, *, output_model=None, ...) -> AbstractAsyncContextManager[Metering]   # 给 agents：一个会话 = 账本一条
    async def embed(self, texts, *, ctx) -> list[list[float]]
    def resolve_model(self, purpose, ctx) -> ModelSpec            # 纯计算，同步
    def estimate_tokens(self, text, model_id=None) -> int        # 同步
    async def quote(self, plan, ctx) -> Quote                     # 零模型调用（读账本历史）
build_gateway(config, *, transaction: TransactionScope, repos, clock, secrets, ...) -> Gateway
```
账本：每次逻辑调用（成败都记）在 `transaction()` 作用域里写 `repos.usage.add(UsageRecord)` 并 `collect(UsageRecorded)`。

### 5.2 `fireside_memory`
`HydrationService.hydrate(seat_id, act_id, upto_seq, budget, attribution) -> HydratedContext`（Service）（async；只读，不得在写事务内调用）、`estimate`（async，零模型调用）、`prewarm`（async）。`CacheStore`：`async get(key)`、`async put(key, value, act_id)`（自己开短事务）。

### 5.3 其余
§5.3–5.9 的用例名、参数与返回值不变（见 git 历史 v1），只是：v2 起全部 `async def`；v3 起每个 application 模块是一个 Service，用例是它的方法（去掉 `repos` 参数，注入改由字段完成）；返回 `dict` 的读方法（如 `act_records.export_view`、`media_assets.assets_for_export`）改为返回 dataclass / NamedTuple。

## 6. 测试

- `pytest-asyncio`，`asyncio_mode = "auto"`：测试函数直接写 `async def test_...`。
- 夹具：`fireside_store.testing`：`await make_env(tmp_path)`（临时文件库 + Alembic 迁移 + `bind`，返回 `Env(db, repos, clock, container, events)`；`await env.load(XService)` 取 Service，仓储与内核端口已绑定，其余依赖用 `env.container.bind_instance(...)` 在首次 load 前绑定）、`await seed(env, preset=...)`（灰港小世界 + 剧本 + 首幕草稿与 ActRecord）。写操作在测试里用 `async with transaction_scope():`。
- 模型一律用 `fireside_llm` 的 `test` 提供方（离线、确定性）。
- 每个包至少覆盖其设计文档 §7 的核心验收项（AC-xxx），以集成测试为主。

## 7. Agent 层（design/10-backend/20-agents.md）

- 文本补全一律经 pydantic-ai（`fireside_llm._pai`）；`pydantic_ai.models.*` / `pydantic_ai.providers` 只在 `fireside_llm` 里 import（架构测试）。
- 需要工具 / 多步的调用用 `async with gateway.metered(purpose, ctx, output_model=...) as m:` + `pydantic_ai.Agent(m.model, ...)`；无工具的单次调用用 `await gateway.acall(...)`。
- 工具一律 `async def`；只读，数据只经 `SeatLens` / `AuthorLens`。
- 不开模型 thinking；角色的念头走 `inner_monologue` 工具与同名事件。
- 实例一次性：`AgentHost.actor(channel_id, seat_id)` 等每次按档案现场构造，不要缓存实例对象。

## 8. 提交钩子（prek）

- 仓库根 `.pre-commit-config.yaml`，用 [prek](https://github.com/j178/prek) 运行（`uv tool install prek && prek install`；手动 `prek run --all-files`）。
- 钩子：ruff-format / ruff-check（backend）、pyrefly（backend，最严）、eslint --fix 与 `tsc -b`（frontend：web / ui / domain / api-client）。
- 钩子改了文件会让本次提交失败：重新 `git add` 后再提交。

## 9. 迁移指南（把一个包从"同步 UoW + 裸 SQL"改成"异步 + ORM"）

参考实现：`fireside-world` / `fireside-timeline` / `fireside-channel`（领域 + 应用层 + 测试）与 `fireside_store/entities/{world,timeline,channel,rehearsal,llm}.py`、`fireside_store/repos/{world,timeline,channel,rehearsal,llm}.py`。

**步骤**
1. 应用层：`uv run python scripts/async_codemod.py libs/fireside-<x>/src/fireside_<x>/application`（`def f(uow` → `async def f(repos`、补 `await`、`XxxUow` → `XxxRepos`）。然后人工检查：注入的端口（cast_provider / probe / classifier / gateway / hydration …）的调用要手动补 `await`；`lambda` / 推导式里不能 `await`（改写成循环）。
2. `domain/ports.py`：仓储 Protocol 方法全部 `async def`；`XxxUow(UnitOfWork, Protocol)` → `XxxRepos(Repositories, Protocol)`（`from fireside_kernel.repositories import Repositories`）。会访问数据库或模型的注入端口也改成 `async`。
3. 实体：在 `fireside_store/entities/<ctx>.py` 给本包的实体加 `to_domain()` / `from_domain()`；把状态类列标成领域里的 `Literal` 别名并显式 `mapped_column(Text, ...)`（DDL 不变）。`# TODO(typed)` 的 JSON 列尽量换成有类型的结构（dataclass / NamedTuple / Pydantic）。
4. 仓储：重写 `fireside_store/repos/<ctx>.py`，类名 `SqlXxxRepository(BaseEntityRepository[XxxEntity])`（名字见 `fireside_store/repositories.py`，那个文件已经列全，不要改）。只返回领域对象 / dataclass / NamedTuple，不返回 `dict` 结构体。
5. 测试：`uv run python scripts/async_test_codemod.py libs/fireside-<x>/tests`，再 `uv run python scripts/await_paren_fix.py libs/fireside-<x>`，然后人工修。测试里写操作用 `async with env.write() as u:`，只读用 `async with env.read() as u:`，需要绕过领域层直接执行 SQL（测触发器）用 `await env.sql("…", params)`；需要"写完主动回滚"就在块内抛一个自定义异常并在外面 `pytest.raises` 接住。

**仓储写法要点**
- 插入用 `await self._add_entity(XxxEntity.from_domain(d))`：它发的是 ORM 版 `INSERT` 语句（不经工作单元 flush），触发器 / 约束报错只让这一条语句失败并翻译成 `DomainError`，事务仍可继续（与旧 SQLite 语义一致）。**不要** `session.add()` + `flush()`。
- 更新 / 删除用 `update(Entity).where(...).values(属性名=值)` / `delete(Entity)` 经 `await self._execute(...)`。
- 方言级 `sqlite_insert(...).values(...).on_conflict_do_*()` 的参数**只认列名**：用 `self._columns(Entity, 属性名=值, ...)` 把属性名（JSON 列去掉了 `_json`）换成列名。ORM 版批量 `await self._execute(insert(Entity), [{...}, ...])` 反过来**只认属性名**（列名会绕过 `JsonOf` 的类型处理）。
- `Result.tuples()` 在 SQLAlchemy 2.1 已废弃：直接 `for a, b in rows:` 解包。
- 递归血统 / 子树用 `select(...).cte(recursive=True)`（见 `repos/timeline.py`）；按血统排序用 `case({act_id: i, ...}, value=Entity.act_id)`（见 `repos/channel.py`）；FTS 用 `table("xxx_fts")` + `text("xxx_fts MATCH :q")`（见 `repos/world.py` 的 `search`）。
- 实体转换后不要再碰实体属性（异步下懒加载会报 `MissingGreenlet`）；`expire_on_commit=False`，但回滚会过期对象。

**接口变化（调用方要跟着改）**
- `Gateway.call(...)`、`Gateway.embed(...)`、`Gateway.quote(...)` 都是 `async`；`build_gateway(config, *, repos, transaction, clock, secrets, ...)`；账本查询用 `UsageQuery`（`gw.ledger.aggregate(UsageQuery(channel_id=...))`）。`gw.catalog.refresh_availability()`、`gw.settings.test()` 是 `async`。
- `fireside_rehearsal.application`：`RepoCastProvider` / `RepoEntityProbe` 是 Service（`await c.load(...)`），方法 `async`。
- world：`create_entity(..., profile=ProfilePatch(...))`（不再接受 dict）；`repos.worlds.stats()` → `WorldStats`。
- `act_records.export_view()` 删除：用 `await repos.act_records.by_ids(act_ids)`（返回 `dict[str, ActRecord]`）。
- `fireside_agents`：实例方法全是 `async`（`await host.actor(...).take_turn(...)` 等），没有同步包装了。
- 优先级陷阱：`await f(x).attr` 是先取属性再 await——写成 `(await f(x)).attr`；`await f(x)[0]` 同理。

**阻塞操作**：Pillow / zipfile / 大文件读写 / 同步 httpx（适配器的 ping / list_models / embed）一律 `await asyncio.to_thread(...)`；不得在事件循环里 `time.sleep`。
