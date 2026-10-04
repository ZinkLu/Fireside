# 01 · Web 应用架构

本篇说明当前应用结构及尚未完成的工程约束。包边界见 [00-monorepo.md](00-monorepo.md)，页面见 [05-screens.md](05-screens.md)，身份与角色模式见 [06-view-mode.md](06-view-mode.md)。

## 1. 职责与边界

Web 负责路由、页面组合、用户操作、查询缓存和界面状态。API-client 负责请求与流协议，domain 负责公共纯函数，ui 负责展示控件，theme 负责主题规格与变量。可见性由服务端裁决；前端隐藏入口只影响体验，不能替代 `as_seat` 和访客权限检查。

当前目录采用 app/pages/widgets/features/entities/shared 分层，但页面仍包含直接请求与业务状态。依赖方向是维护目标，尚无 FSD 或包级 boundaries 门禁。无需为了目录草图改写已工作的页面。

## 2. 状态归属

| 状态 | 当前载体 | 生命周期 |
|---|---|---|
| 服务端数据 | TanStack Query | 默认 staleTime 10 秒；一般查询不在窗口聚焦时重取，主题查询单独开启 |
| 剧本视图 | `shared/view/viewStore.ts` + useSyncExternalStore | 按剧本写入 sessionStorage；访客身份覆盖成锁定席位 |
| 访客身份 | `shared/api/client.ts` | 当前标签页 sessionStorage；REST/SSE 复用 token 和绑定席位 |
| 主题 | 服务端 preferences + story theme 查询；`features/themes/activeTheme.ts` | 个人浅深色与故事 ThemeSpec 分离；离开故事恢复回退主题 |
| 表单、浮层、选择 | React state/context | 组件或 Provider 生命周期；创作助手侧栏/完整页共享草稿及正在执行的请求 |
| 可分享定位 | React Router search params | branch、act、a/b、tab、entity、event、layer、section、world/session、job 等 |

没有原计划的 Zustand 双 store，也没有已实现的 localStorage 稿纸跟随/最后路由存储。不能把这类偏好恢复写成现状。

### 2.1 查询键与隔离目标

`shared/api/qk.ts` 为主要查询键入口，主题和创作助手另有领域键工厂。当前 `screen`、`act`、`seats`、`facts`、`graph`、`eventGraph`、`slots` 及事实详情带视角；Wiki 档案使用带 asSeat 的专用 entities 键。主题还包含身份维度与 revision 单调合并。

**必须保留的约束（D-032）**：响应随 `as_seat` 变化的键必须包含视角；作者专用查询不能在角色模式发起。当前通用 `qk.entities`、`qk.channel` 等还未完整落实，显式进入/退出角色时清库只能覆盖部分路径；从角色路由经全局页面再返回的缓存隔离需要独立回归。不要把这一静态风险说成已经证实的权限泄漏。

### 2.2 视角切换

`useSwitchView.enter` 先取 `/me`、必要时占据席位，然后 `await cancelQueries → enterSeat → clear`。ClientProvider 按新视角派生客户端，流 effect 重建连接。退出清库但不改变人类占据者。角色状态留在 sessionStorage；访客另受服务器身份验证。

同一标签页跨全局路由的模式语义、拥有者刷新后的席位归属检查、mutation 迟到与所有缓存键隔离仍须验收，详见 06。

## 3. Providers 与入口

`app/App.tsx` 的当前外层顺序：

```text
QueryClientProvider
├── Theme（个人明暗 + 当前故事规格）
└── NoticeProvider
    └── ConfirmationProvider
        └── Suspense → RouterProvider
```

普通页面位于 AppShell 内，AppShell 提供导航与 AuthoringProvider；角色模式关闭作者助手。剧本和剧场共用 ChannelScopeProvider，先经 GuestAccessGuard，再挂 ClientProvider、ChannelScopeContext、StoryThemeBinding、StreamBinder。剧场与邀请页不使用普通书房外壳。

`ClientProvider` 与路由视图同步派生 `asSeat`；当前不存在 I18nProvider、ui.ThemeProvider、独立 StreamProvider 或仅测试构建的 `window.__fireside.testHooks`。

## 4. 当前路由

| 路径/参数 | 页面与行为 |
|---|---|
| `/`，`?view=worlds|stories` | StudyPage；全部、世界、剧本索引 |
| `/?new=1&world=` | 书房上的新建剧本 Dialog；无 `/new` 路由 |
| `/worlds/:worldId` | 世界 Wiki；空世界缺省起草，有实体时缺省人物档案；`tab/entity` 定位 |
| `/worlds/:worldId/export` | 世界模组导出 |
| `/assistant?world=&session=` | 独立创作助手；验证世界与会话归属 |
| `/channels/:channelId?branch=&act=` | StagePage |
| `/channels/:channelId/world?branch=&tab=&entity=&event=&layer=` | 当前线 Wiki 与事件；角色模式“我所知” |
| `/channels/:channelId/lines` | LinesPage，作者专用 |
| `/channels/:channelId/compare?a=&b=` | ComparePage，作者专用 |
| `/channels/:channelId/insights?branch=` | InsightsPage，作者专用 |
| `/channels/:channelId/agents` | 角色配置；不是创作助手，作者专用 |
| `/channels/:channelId/export` | 剧本/模组导出；`job` 可恢复任务 |
| `/channels/:channelId/settings?section=` | 名称、主题、写法、席位、推演偏好、归档 |
| `/settings?section=keys|models|agents|appearance|usage|data` | 全局设置 |
| `/import?into=&kind=novel&job=` | 导入；支持小说资料、模组、规则书、剧本文本；其他 kind 参数初始化尚未完整映射 |
| `/theatre/:channelId` | 拥有者选席位或访客使用绑定席位 |
| `/join/:token` | 邀请认领；无 `/invite/:token` 前端路由 |
| `*` | NotFoundPage |

剧本内受限页面由 RoleGuard 重定向回舞台并提示。访客访问普通 AppShell 页面会回剧场。拥有者角色状态按剧本保存，全局路径仍会恢复作者外壳；它与访客锁定不是同一机制。

`useStageModel` 在作者视图中把无效 branch 回退正传，但目前不修正地址栏；补齐 URL 与实际分支一致的验收仍有效。平行线页面也尚未消费设计中的 `?focus=`。

## 5. 读写与实时数据流

- entities 钩子负责多数查询；pages/features/widgets 也有直接请求。
- `useAction` 包装 mutation，成功后失效指定键，失败使用中文 errorText/Notice。尚未实施原先“小决策统一乐观补丁”的白名单；当前主要为 pending → 服务端成功 → 重取。
- SSE 对事件、run、等待状态做补丁，对 timeline/facts/media 等做失效。任务、导出、导入和素材生成同时存在轮询，不是只在流关闭时才轮询。具体行为与缺口见 02。
- 首屏及路由错误由 QueryState、Suspense、RouteError 处理。没有全局拥有者 Bearer 令牌输入；错误提示并未实现原计划全部自动跳转动作。

## 6. 文案、错误与主题

中文术语来自 `@fireside/domain/terms`，错误映射在 `shared/i18n/errors.ts`；很多界面文案仍直接写在 TSX，未引入 i18next，也无禁用词扫描门禁。用户提供的世界简介和正文属于内容，不按界面文案删减。

主题以 [08-story-themes.md](08-story-themes.md) 为准：JSON ThemeSpec 经 renderer 计算 CSS 语义变量，组件不接收任意 CSS。旧 study/atlas/theatre 六组映射不再是当前架构。

## 7. 保留的性能和可访问性目标

| 验收目标 | 当前差距 |
|---|---|
| screen 首屏最近 3 幕、向上分页 | 当前 `useScreen` 只传 branch，读取完整可见血统 |
| 幕/事件虚拟化；5000 条事件 DOM <300，滚动 p95≤16ms、首渲染≤1.5s | ScriptPaper 全量 map，未接 react-virtual；尚无性能门禁 |
| 自动跟随最新，上滚后暂停，显示新内容入口 | 仅实现按 act 深链滚动；无跟随状态 |
| SSE 按 requestAnimationFrame 批处理；后台标签页累积后一次应用 | 当前每事件立即应用 |
| 轨道图 200 幕布局 <50ms | 基本布局存在，折叠和性能基准未落实 |
| 角色切换不得渲染旧作者数据 | 显式切换清库已实现；交叉路由、在飞请求和所有键需补回归 |
| 新事件播报≤1次/2秒；轮到人类 assertive | 当前最新幕整段 aria-live，无专用节流区；HandTray 未加 assertive |
| 按钮禁用原因对辅助技术可读 | 当前 Button 只有 title，缺 aria-describedby |

Dialog/Drawer 焦点管理、Tabs/Select 键盘操作、reduced-motion 和主题对比度校正已有实现；这些不代表全站辅助技术检查已完成。保留首屏约 2 秒、初始 JS≤350KB gzip 的预算，实际是否达到须以可重复测量确认。

## 8. 工程检查

当前可运行检查及待建门禁统一见 [07-testing.md](07-testing.md)，浏览器检查方法见 [09-ui-audit.md](09-ui-audit.md)。AC-FE-SHELL、AC-FE-STAGE、AC-FE-VIEW 的原验收范围保留；文件结构、工具选择和历史测试草图不能替代实际执行记录。
