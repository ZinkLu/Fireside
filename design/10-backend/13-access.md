# 13 · fireside-access（访问与视角）

## 1. 职责与边界

**职责**：回答每个请求的三个问题——**你是谁**（Principal）、**你现在坐在哪个席位看**（effective seat / 视图）、**这个视图能看什么、能做什么**（可见性策略与能力表）。附带邀请链接与客人会话（P2）、非回环绑定时的令牌校验。

**边界**：
- access **不复制过滤逻辑**：事件过滤由 `channel.visible_events()`、设定过滤由 `world.facts_known()` 完成（`03-domain-model.md §11.4 / §11.10`）。access 只产出 `ViewContext`，把 `effective_seat` 交给这些查询（原则 A9、D-015）。
- access 不管理席位占据者的业务语义（换人属于 `channel`）；客人 claim 邀请后"把席位改为该人"是通过 `channel` 的应用服务完成的（§4.6）。
- 依赖：`fireside_kernel`、`fireside_channel`（读 Seat 校验席位归属；调用换人服务）；仓储端口由 `14-store.md` 实现。
- 单机缺省下只有一个隐含 owner，没有登录界面；本模块在 M0–M7 的可见部分只有 `ViewContext` 解析与策略表。

## 2. 领域模型

`03-domain-model.md §9` 的 `Principal` / `Session` / `Invite` 之外，本模块特有：

```python
class ViewKind(StrEnum): author = "author"; seat = "seat"

@dataclass(frozen=True)
class ViewContext:
    principal: Principal
    channel_id: ChannelId | None          # 与 channel 无关的请求为 None（世界页、设置）
    view: ViewKind
    effective_seat_id: SeatId | None      # view == seat 时必有
    entity_id: EntityId | None            # 该席位的角色（供 world.facts_known）
    is_guest: bool

class Capability(StrEnum):
    read_author_layer = "read_author_layer"        # 方向 / 总结 / 候选 / 冲突 / 提醒 / 批注 / 花费
    read_timeline = "read_timeline"                # 平行线树、对照、诊断
    read_all_sub_channels = "read_all_sub_channels"
    manage_channel = "manage_channel"              # 设置 / 矩阵 / 席位 / 导出 / 导入
    drive = "drive"                                # 开幕 / 开跑 / 旁白 / 定稿 / 开子 channel / 决策
    human_turn_own_seat = "human_turn_own_seat"
    read_own_profile = "read_own_profile"
    read_known_facts = "read_known_facts"
    switch_view = "switch_view"                    # 拥有者可随时切换；客人不可
```

`Principal.kind = owner` 恒有全部能力（在 author 视图下）；坐进席位后能力**由视图决定而非由主体决定**——拥有者坐在张三席上与客人坐在张三席上看到的完全一样（P3 的非对称只在"能否退出"）。

## 3. 端口

### 3.1 依赖

```python
class PrincipalRepository(Protocol):
    def get_owner(self) -> Principal: ...                  # 首次运行时创建 prn_owner
    def get(self, id: PrincipalId) -> Principal | None: ...
    def add(self, p: Principal) -> None: ...

class SessionRepository(Protocol):
    def get_by_token_hash(self, h: str) -> Session | None: ...
    def add(self, s: Session) -> None: ...
    def delete_expired(self, now: datetime) -> int: ...

class InviteRepository(Protocol):
    def add(self, inv: Invite) -> None: ...
    def get_by_token_hash(self, h: str) -> Invite | None: ...
    def mark_claimed(self, id: InviteId, by: PrincipalId, at: datetime) -> None: ...   # 条件更新：claimed_by IS NULL
    def delete(self, id: InviteId) -> None: ...

class SeatLookup(Protocol):                                # channel 提供
    def get(self, seat_id: SeatId) -> Seat | None: ...
    def is_member(self, sub_channel_id: SubChannelId, seat_id: SeatId) -> bool: ...

class SeatOccupancy(Protocol):                             # channel 提供（换人用例）
    def occupy_by_human(self, seat_id: SeatId, principal_id: PrincipalId) -> None: ...
```

以及 kernel 的 `Clock`；配置由 Pydantic `AccessConfig` 注入，组合根把 `server.bind` / `server.token`（`FIRESIDE_SERVER__TOKEN`）同步进去。以下端口与流程片段为设计示意，现行服务均为异步。

### 3.2 提供

```python
class ViewResolver(Protocol):
    def resolve(self, req: RequestInfo) -> ViewContext: ...
    # RequestInfo = {authorization_header, remote_is_loopback, as_seat_param, channel_id_in_path}

class Authorizer(Protocol):
    def capabilities(self, view: ViewContext) -> frozenset[Capability]: ...
    def require(self, view: ViewContext, cap: Capability) -> None: ...            # 否则 E_VISIBILITY_DENIED
    def require_sub_channel(self, view: ViewContext, sub_channel_id: SubChannelId) -> None: ...
    def redaction(self, view: ViewContext) -> RedactionPlan: ...                   # 给 server DTO 构造器

class InviteService(Protocol):        # P2
    def create(self, channel_id, seat_id, expires_in: timedelta) -> tuple[Invite, str]: ...   # 返回一次性明文 URL
    def claim(self, token: str, display_name: str) -> Session: ...
    def revoke(self, invite_id) -> None: ...

class StartupGuard(Protocol):
    def check(self) -> None: ...      # 非回环绑定且无 FIRESIDE_SERVER__TOKEN → 抛错阻止启动（AC-ACC-01）
```

## 4. 内部结构与算法

```
fireside_access/
├── domain/   principal.py  session.py  invite.py  view.py(ViewContext, Capability)  policy.py(策略表)
└── application/  resolve_view.py  authorize.py  invites.py  startup_guard.py
```

### 4.1 主体解析

```
resolve(req):
  token_cfg = config.token            # FIRESIDE_SERVER__TOKEN
  bearer = parse_bearer(req.authorization_header)
  1. 若 bearer 为空:
        若 req.remote_is_loopback ∧ token_cfg 为空 → principal = owner
        否则 → E_AUTH_REQUIRED
  2. 否则若 token_cfg 非空 ∧ constant_time_eq(bearer, token_cfg) → principal = owner
  3. 否则 session = sessions.get_by_token_hash(sha256(bearer))
        若 session 为空或已过期 → E_AUTH_REQUIRED
        principal = principals.get(session.principal_id)   (guest)
  4. 视图:
        guest:  view = seat, effective_seat = session.bound_seat_id（忽略 as_seat，debug 日志记一笔）
        owner:  若 req.as_seat_param 非空:
                    seat = seats.get(as_seat)；不存在或 seat.channel_id ≠ 路径 channel → E_NOT_FOUND
                    seat.role = driver → E_VALIDATION（驱动席不是"角色视角"）
                    view = seat, effective_seat = as_seat
                否则 view = author
  5. entity_id = seat.entity_id（view == seat 时）
```

- 回环判定基于连接对端地址（`127.0.0.1` / `::1`），不信任 `X-Forwarded-For`。
- `constant_time_eq` 防时序侧信道；session token 只存哈希。

### 4.2 可见性策略表（AC-ACC-02 的规范）

| 资源 / 操作 | author | seat（拥有者或客人）|
|---|---|---|
| `GET /channels/{id}/screen`、实时订阅 | 全部事件（含子 channel）| **过滤**：`visible_events(effective_seat)`；实时推送按 `audience_seat_ids` |
| `GET /acts/{id}` | 全部 | **裁剪**：去掉 `record.direction`、`record.summary`、`candidates`、`conflicts`、`reminders`、`quote`、`usage`、`capabilities.can_*`；保留 `act` 结构、`present_seat_ids`、runs 的状态（不含 plan）|
| `GET /sub-channels/{id}` | 全部 | 成员 → 允许；非成员 → `403 E_VISIBILITY_DENIED` |
| `GET /worlds/{id}/facts`、`/facts/{id}` | 全部 | **过滤**：`facts_known(entity_id)`（common ∨ known_by 含该角色）；`gm_notes` 排版层字段隐藏 |
| `GET /worlds/{id}/graph` | 全知图（含 `believes` 边并标 `modality`）| **换输入重构**：`GraphQuery(as_entity = effective_entity)` 个人图（`03-world.md §4.4`）；事件边按受众过滤；不是对全知图做裁剪 |
| `GET /entities/{id}`（角色档案）| 全部 | 自己的席位角色 → `persona/voice/motivation/initial_beliefs`；其他角色 → 只有 `name/aliases/summary/avatar`；`play_notes` 与 `sheet` 永不返回 |
| `GET /channels/{id}/timeline`、`/branches/*`、`/compare`、`/diagnostics`、`/annotations`、`/usage`、`/exports`、`/imports`、`/settings/*`、`/permissions` | 允许 | `403 E_VISIBILITY_DENIED` |
| `GET /channels/{id}/seats` | 全部 | 允许（席位名单是公开的舞台事实），但 `occupant_json` 只回 `kind` |
| `GET /worlds/{id}/media`、`/media/{id}`、`/media/{id}/content`、`/channels/{id}/slots` | 全部 | **过滤**：`MediaVisibilityQuery.visible_asset_ids(entity)`（`19-media.md §4.6`：画像 ∪ `known(binding.knowledge, entity)` 为真的绑定 ∪ 所属 fact 在 `facts_known` 内的插图；库存不可见）；`MediaAssetRestricted` 去掉 `provenance.prompt_snapshot` / `generation_id` / `model`；`/content` 不可见 → `403 E_VISIBILITY_DENIED` |
| `/worlds/{id}/media/generations`、`/style-presets`、`/media/bindings` 写操作、`/media/models` | 允许 | `403 E_VISIBILITY_DENIED` |
| `POST /runs/{id}/human-turn`、`/skip-turn`（自己的席位）| 允许 | 允许，`seat_id` 必须 == effective_seat，否则 403 |
| `POST /sub-channels/{id}/messages` | 允许 | 成员且为人类占据 → 允许 |
| 一切 `drive` / `manage_channel` 写操作 | 允许 | 403 |
| `GET /me` | 主体 + `capabilities` | 同 |

`RedactionPlan` 是上表右列的机器形态：`{drop_fields: {ActDetail: [...], Seat: [...], Entity: [...], MediaAsset: [...]}, filter_events: bool, filter_facts: bool, filter_media: bool}`，`server` 的 DTO 构造器按它裁剪，避免每个端点手写 if。

### 4.3 能力表

| 视图 | 能力 |
|---|---|
| author（owner）| 全部 `Capability` |
| seat（owner 坐进席位）| `human_turn_own_seat`、`read_own_profile`、`read_known_facts`、`switch_view` |
| seat（guest）| `human_turn_own_seat`、`read_own_profile`、`read_known_facts` |

`GET /me` 返回能力集合，前端据此隐藏入口（`20-frontend/06-view-mode.md`）；服务端仍逐请求校验（前端隐藏只是体验，不是安全边界）。

### 4.4 实时订阅

实时连接（`/api/v1/ws`，D-067）在认证时复用 HTTP 的同一套判定（`deps.authenticate`：回环且无口令 → owner；口令 → owner；客人令牌 → guest），之后**每个订阅**调用一次 `resolve()` 得到 `ViewContext`（拥有者用订阅带的 `as_seat`，客人固定为绑定席位），之后对每条事件：`author` → 全推；`seat` → 按 `02-realtime.md` 的「角色视图过滤」列：`event.appended` 仅当 `effective_seat ∈ payload.audience_seat_ids`；`run.awaiting_human` 仅当 `payload.seat_id == effective_seat`；作者层事件（`summary.ready`、`candidate.*`、`reminder.*`、`usage.*`、`branch.*`）不推。客人只能订阅自己的剧本及其所属世界，不能订阅创作助手话题、不能发起助手回复。浏览器页面须同源（或在 `server.realtime.allowed_origins` 中），否则连接以 4403 关闭：本机未设口令时回环即拥有者，这一步挡住其他网站借用户浏览器连入。这里 access 只提供判定函数，不持有连接。

### 4.5 启动守卫（AC-ACC-01）

`StartupGuard.check()`：`bind ∉ {127.0.0.1, ::1, localhost}` ∧ `token` 为空 → 抛 `DomainError(E_VALIDATION, "non-loopback bind requires FIRESIDE_SERVER__TOKEN")`，`cli serve` 打印明确提示后退出码 1。

### 4.6 邀请与客人会话（P2）

```
create(channel_id, seat_id, expires_in ≤ 7d):
  seat 必须存在、role = cast；token = secrets.token_urlsafe(32)
  invites.add(Invite(id, channel_id, seat_id, token_hash = sha256(token), expires_at))
  return (invite, f"{public_base_url}/join/{token}")        # 明文只在此刻出现一次

claim(token, display_name):
  inv = invites.get_by_token_hash(sha256(token))；不存在 / 过期 / 已 claim → E_NOT_FOUND（不区分原因，防枚举）
  principal = Principal(kind = guest, display_name)
  invites.mark_claimed(inv.id, principal.id, now)            # 条件更新；并发第二个 claim 影响行数 0 → E_NOT_FOUND
  seat_occupancy.occupy_by_human(inv.seat_id, principal.id)  # channel 用例 → SeatChanged
  session = Session(token = 新随机, principal_id, bound_seat_id = inv.seat_id, expires_at = now + 30d)
  return session（明文 token 只返回一次）
```

- 一个邀请只能被 claim 一次（AC-ACC-04）；`revoke` 删除邀请但不影响已建立的会话（需要"踢人"时把席位改回 Agent，会话随即失去席位 → 请求 403）。
- 客人会话过期后 `E_AUTH_REQUIRED`；`delete_expired` 在启动与每日清理。
- claim 端点简单限速（每 IP 每分钟 10 次，内存计数）。

## 5. 关键流程

### 5.1 请求解析与裁剪

```mermaid
sequenceDiagram
  participant C as 客户端
  participant MW as server 中间件
  participant VR as access.ViewResolver
  participant AZ as access.Authorizer
  participant H as 端点处理器
  participant Q as channel.visible_events / world.facts_known
  C->>MW: GET /channels/c1/screen?as_seat=seat_zhang (Bearer?)
  MW->>VR: resolve(RequestInfo)
  VR-->>MW: ViewContext(view=seat, effective_seat=seat_zhang, entity=ent_zhang)
  MW->>H: 注入 ViewContext
  H->>AZ: require(view, read_screen)  (seat 视图允许)
  H->>Q: visible_events(seat_zhang, lineage)
  H->>AZ: redaction(view) → 裁剪 DTO
  H-->>C: 200 仅受众含张三的事件
```

### 5.2 客人 claim（P2）

```mermaid
sequenceDiagram
  participant G as 客人浏览器
  participant S as server
  participant I as access.InviteService
  participant CH as channel.SeatOccupancy
  G->>S: POST /invites/{token}/claim {display_name}
  S->>I: claim(token, name)
  I->>I: 校验哈希 / 过期 / 未 claim（条件更新）
  I->>CH: occupy_by_human(seat, principal)
  CH-->>S: SeatChanged → 推送 seat.changed
  I-->>S: Session(bound_seat)
  S-->>G: {token} (Set once)
  G->>S: GET /channels/c1/stream (Bearer token)
  Note over S: ViewContext 强制 effective_seat = bound_seat；as_seat 被忽略
```

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| `as_seat` 指向别的 channel 的席位 | `E_NOT_FOUND`（不泄露存在性）|
| `as_seat` 指向驱动席 | `E_VALIDATION` |
| 席位在会话期间被删除 / 改回 Agent | 客人后续请求：席位不存在 → `E_NOT_FOUND`；占据者非本人 → `E_VISIBILITY_DENIED` |
| 拥有者坐在席位上时轮到自己的人类回合 | 允许 `human-turn`（`seat_id == effective_seat`）；作者视图下也允许（owner 有全部能力）|
| 拥有者在角色视图下尝试定稿 | `403 E_VISIBILITY_DENIED`，前端已隐藏入口；错误文案"先回到作者视图" |
| 客人请求带 `as_seat` | 忽略并按绑定席位处理；不报错（避免客人端逻辑分叉）|
| 非回环绑定 + token 泄露 | token 可在配置中轮换；轮换后既有客人会话不受影响（独立 token）|
| 令牌比较 | 常量时间；会话 token 只存哈希 |
| 邀请枚举 | claim 失败统一 `E_NOT_FOUND` + 限速 |
| 多个客人同时在线 | 每个标签页一条实时连接，各自过滤；人类回合按 run 的 `awaiting.seat_id` 逐个等待（Q-004）|

## 7. 验收与测试

守护的不变式：**INV-1**（V-1c：`as_seat` 响应 ⊆ 受众；D-015 服务端裁决）、**INV-8**（角色视图不返回花费与作者层，防止技术信息进入玩家界面）、原则 **A9**。

| 验收 | 测试 |
|---|---|
| AC-ACC-01 | `T-ACC-01` 回环无 header → owner；`bind=0.0.0.0` 无 token → `StartupGuard` 抛错；有 token 且 Bearer 匹配 → owner；不匹配 → `E_AUTH_REQUIRED` |
| AC-ACC-02 | `T-ACC-02` 构造含私聊 / secret fact / 方向 / 总结的幕，以 `as_seat=张三` 请求 screen / acts / sub-channels / facts / timeline：事件 ⊆ 受众；ActDetail 无作者层字段；非成员子 channel 403；secret(known_by 不含张三) 不出现；timeline 403（契约测试对每个端点的裁剪字段逐一断言与 §4.2 表一致）|
| AC-ACC-03 | `T-ACC-03` 客人会话绑定 B，请求 `as_seat=A` → 结果按 B；访问非成员子 channel → 403；写 `human-turn(seat_id=A)` → 403 |
| AC-ACC-04 | `T-ACC-04` 过期邀请 claim → `E_NOT_FOUND`；并发两次 claim 恰一成功；revoke 后 claim 失败 |
| — | `T-ACC-05` `should_deliver`：对 `02-realtime.md` 每个事件类型 × {author, seat 成员, seat 非成员} 的真值表 |
| — | `T-ACC-06` `capabilities()` 三种视图的集合与 §4.3 一致；`GET /me` 回显 |
| — | `T-ACC-07` `as_seat` 指向驱动席 / 他 channel 席位的错误码 |
| — | `T-ACC-08` 时序：token 比较使用常量时间函数（静态检查：禁止 `==` 比较 secret 字段）|
| 架构 | AST 架构测试：`fireside_access` 只依赖 `fireside_kernel`、`fireside_channel` |
