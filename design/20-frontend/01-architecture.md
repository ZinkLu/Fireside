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

没有原计划的 Zustand 双 store。稿纸跟随状态保存在组件内；最后剧本路由按 `(channelId, asSeat)` 写入 sessionStorage，书房恢复时校验允许的路径。它不是跨标签页、跨设备或 localStorage 的长期存档。

### 2.1 查询键与隔离目标

`shared/api/qk.ts` 为主要查询键入口，主题和创作助手另有领域键工厂。`screen`、`act`、`seats`、`facts`、`graph`、`eventGraph`、`slots`、事实详情，以及通用 `world`、`entities`、`channel`、`media`、`permissions` 查询包含视角。主题还包含身份维度与 revision 单调合并。

**必须保留的约束（D-032）**：响应随 `as_seat` 变化的键必须包含视角；作者专用查询不能在角色模式发起。显式切换取消查询、清 QueryClient 与共享媒体缓存；拥有者恢复席位和访客身份校验在故事子树渲染前完成。查询键、回放身份隔离、跨路由/刷新与席位换人已有回归，但不是对所有在飞 mutation、多标签及媒体权限组合的穷举证明。

### 2.2 视角切换

`useSwitchView.enter` 先取 `/me`、必要时占据席位，然后 `await cancelQueries → enterSeat → clear`。ClientProvider 按新视角派生客户端，流 effect 重建连接。退出清库但不改变人类占据者。角色状态留在 sessionStorage；访客另受服务器身份验证。

拥有者去全局页面使用作者外壳，返回同一故事恢复此前席位，但先向服务器复核本人仍占据该席位。访客始终锁定绑定席位；席位变化先隐藏故事再重验身份。详见 06。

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
| `/channels/:channelId/traces` | 调用记录，作者专用；旧的 `/agents` 重定向到席位与 Agent 或调用记录 |
| `/channels/:channelId/export` | 导出与发布（剧本/模组导出、发布到作品库）；`job` 可恢复任务 |
| `/channels/:channelId/settings?section=&member=` | 基本（名称、归档）、模式、席位与 Agent（含 Agent 档案）、推演、外观 |
| `/settings?section=services|models|catalog|agents|appearance|usage|data` | 设置（模型服务、模型分配、模型目录、Agent；个人偏好、用量与花费、数据与维护） |
| `/import?into=&kind=novel&job=` | 导入资料；支持小说资料、模组、规则书、剧本文本；其他 kind 参数初始化尚未完整映射 |
| `/theatre/:channelId` | 拥有者选席位或访客使用绑定席位 |
| `/join/:token` | 邀请认领；无 `/invite/:token` 前端路由 |
| `/works`、`/works/:workId` | 本地作者作品库与不可变版本列表 |
| `/work-versions/:versionId` | 公共投影阅读、取用及撤回；取用后进入独立故事 |
| `*` | NotFoundPage |

剧本内受限页面由 RoleGuard 重定向回舞台并提示。访客访问普通 AppShell 页面会回剧场。拥有者角色状态按剧本保存，全局路径仍会恢复作者外壳；它与访客锁定不是同一机制。

`useStageModel` 对缓存中未知的 branch 先重新读取时间线，仅在新响应确认不存在后回退正传并 replace 地址栏，确认期间不挂稿纸/驱动席。创建分支或 redraft 同样等待新时间线入缓存后才导航，取消先前在飞的旧读取，避免误把刚创建的线改回正传。平行线页消费 `?focus=`，展开包含该幕的过场、滚动定位与聚焦；方向键在轨道节点之间移动。

## 5. 读写与实时数据流

- entities 钩子负责多数查询；pages/features/widgets 也有直接请求。
- `useAction` 包装 mutation，成功后失效指定键，失败使用中文 errorText/Notice。尚未实施原先“小决策统一乐观补丁”的白名单；当前主要为 pending → 服务端成功 → 重取。
- SSE 对事件、run、等待状态做补丁，对 timeline/facts/media 等做失效。任务、导出、导入和素材生成同时存在轮询，不是只在流关闭时才轮询。具体行为与缺口见 02。
- 首屏及路由错误由 QueryState、Suspense、RouteError 处理。没有全局拥有者 Bearer 令牌输入；错误提示并未实现原计划全部自动跳转动作。

## 6. 文案、错误与主题

中文术语来自 `@fireside/domain/terms`，错误映射在 `shared/i18n/errors.ts`；很多界面文案仍直接写在 TSX，未引入 i18next。界面文案禁用词扫描由 `web/src/glossaryScan.test.mjs` 守护（词表直接解析 `00-foundation/06-glossary.md` §7）。用户提供的世界简介和正文属于内容，不按界面文案删减。

主题以 [08-story-themes.md](08-story-themes.md) 为准：JSON ThemeSpec 经 renderer 计算 CSS 语义变量，组件不接收任意 CSS。旧 study/atlas/theatre 六组映射不再是当前架构。

## 7. 保留的性能和可访问性目标

| 验收目标 | 当前实现与验证边界 |
|---|---|
| screen 首屏最近 3 幕、向上分页 | 采用每页 6 幕，兼顾当前草稿与前文上下文；`limit_acts=6`、`before_depth` 向前加载、`focus_act_id` 定位。原 3 幕策略替换为 6 幕，旧幕默认折叠；单幕事件仍完整读取，加载后不自动丢弃旧页 |
| 幕/事件虚拟化；5000 条事件 DOM <300，滚动 p95≤16ms、首渲染≤1.5s | `VirtualEvents` 对超过 200 条事件的幕按测量高度窗口渲染，未引入 react-virtual。桌面/移动实际 5000 条事件验证已通过；元素数统计稿纸事件容器全部后代，非整个应用；具体采样定义见 07 |
| 自动跟随最新，上滚后暂停，显示新内容入口 | 页面与虚拟事件窗均保留跟随状态；手动上滚暂停，提供“回到最新内容”，指定幕深链不强制跳到底部；5000 条浏览器用例覆盖新事件到达时的暂停与恢复 |
| SSE 按 requestAnimationFrame 批处理；后台标签页累积后一次应用 | 当前追加事件使用 16ms 定时窗口合并，同一 screen 一批只写一次；非追加事件先冲刷待处理正文。不是 requestAnimationFrame，尚无显式 Page Visibility 后台积累策略 |
| 轨道图 200 幕布局 <50ms | 连续非关键过场折叠、focus 展开和方向键映射已有测试；200 幕/5 分支布局 25 次本机采样 p95 0.32ms，非随机树或全规模压力证明 |
| 角色切换不得渲染旧作者数据 | 视角键、cancel/clear、恢复归属守卫与旧流关闭已实现；换 Agent/另一 human 的私聊 DOM 隐藏和跨路由刷新已有桌面/移动回归；并发边界仍保留扩大覆盖目标 |
| 新事件播报≤1次/2秒；轮到人类 assertive | 独立 polite 计数区使用 2 秒真节流，持续流不会反复延后播报；HandTray 的本人回合提示使用 assertive/atomic，整幕正文不设 live 区；时钟与浏览器回归分别覆盖限频和语义 |
| 按钮禁用原因对辅助技术可读 | Button 的 disabledReason 使用稳定说明节点与 aria-describedby，保留 title；浏览器验证可访问描述 |

Dialog/Drawer 焦点管理、Tabs/Select 键盘操作、reduced-motion 和主题对比度校正已有实现；这些不代表全站辅助技术检查已完成。保留首屏约 2 秒、初始 JS≤350KB gzip 的预算，实际是否达到须以可重复测量确认。

## 8. 工程检查

当前可运行检查及待建门禁统一见 [07-testing.md](07-testing.md)，浏览器检查方法见 [09-ui-audit.md](09-ui-audit.md)。AC-FE-SHELL、AC-FE-STAGE、AC-FE-VIEW 的原验收范围保留；文件结构、工具选择和历史测试草图不能替代实际执行记录。
