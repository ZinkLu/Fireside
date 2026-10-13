# 06 · 作者视图 / 角色视图

一个拥有者可以创作，也可以坐进某个角色席位。前端必须清楚表示当前视图；服务端负责真实可见性。作者按 as_seat 查看角色与访客的锁定身份不同，不能把前端入口隐藏当成权限隔离。

## 1. 当前模块

| 位置 | 职责 |
|---|---|
| `shared/view/viewStore.ts` | useSyncExternalStore；按剧本存 sessionStorage 视图 |
| `shared/api/client.ts` | 当前标签页访客身份、派生客户端、token/as_seat |
| `shared/api/ClientProvider.tsx` | 与渲染中的视图一起派生 client |
| `features/switchView.ts` | 确保人类占据、取消查询、切视图、清缓存 |
| `features/takeSeat.tsx` | 独立改变席位占据者 |
| `app/ChannelLayout.tsx` | GuestAccessGuard、ChannelScopeProvider、主题与流 |
| `app/RoleGuard.tsx` | 作者专用剧本页面的路由守卫 |
| `widgets/ViewBanner.tsx` | 角色视图提示与退出 |
| `widgets/stage/HandTray.tsx` | 人类回合输入和私聊申请 |
| `pages/TheatrePage.tsx` / `JoinPage.tsx` | 剧场、选席位、邀请认领 |

当前不是 Zustand 实现，也没有公开 lockAsGuest store 方法；guest session 会使 viewOf 返回 locked seat。

## 2. 进入与退出

进入角色时：

1. 从缓存或 `/me` 取本人；席位尚非本人占据时 PATCH occupant 为 human。
2. `await queryClient.cancelQueries()`。
3. `viewStore.enterSeat(channelId, seat)`，随后清共享媒体 LRU 与 `queryClient`。
4. ClientProvider 重新派生带 as_seat 的客户端；流 effect 关闭旧订阅、重新订阅。
5. 受限剧本路由由 RoleGuard 返回舞台。

PATCH 失败不切视图。退出反向清库并删除该剧本视图状态，但不把占据者改回 Agent；作者仍可在 DriverTray 跳过、让 Agent 代演或重新坐席出手。busy 用于操作 pending，但没有原计划的长度为 1 的串行切换队列。

**D-032 验收仍有效**：新视图不能出现旧作者正文或缓存。通用 entities/channel/world/media 等键已带视角，recent 与派生状态也按视角分开。显式切换有 cancel/clear，恢复席位先过服务器归属检查；真实 QueryClient 与桌面/移动浏览器已有跨路由、刷新和换人回归。它们不等于整个缓存序列化、所有在飞 mutation 或多标签时序均已穷举。

## 3. 角色界面

| 内容 | 当前行为 | 验证边界 |
|---|---|---|
| 视角提示 | 顶栏角色标签、sticky ViewBanner、退出作者按钮 | 随长稿纸滚动保留角色身份；各模态叠层不等于已做全组合视觉验证 |
| 方向、总结、候选、冲突、提醒、批注 | 不挂作者工作台；服务端返回 Restricted DTO | 私聊 DOM/视角缓存回归已补，作者资料全部组合尚未穷举 |
| 稿纸 | 只渲染服务端可见事件；隐藏 director 块；可见私聊内嵌 | 稿纸私聊按类型/条数标示，托盘的直接私聊入口列出参与者 |
| 世界页 | “我所知”，只读可见档案/设定/事件/关系；隐藏作者层标记；own 信念实线、其他信念虚线 | 服务端仍负责可见性裁剪，界面样式不能替代 DTO 检查 |
| 导航 | 剧本顶栏只留舞台与世界与设定（无故事线/故事诊断/调用记录/导出与发布/剧本设置），直达由守卫拦截 | 全局作者路径的模式语义需明确，见第 5 节 |
| 席位与费用 | 席位只读，隐藏累计费用与运行控制 | 拥有者刷新、跨路由、席位换给另一 human 有浏览器回归；所有删除/过期组合仍可扩大覆盖 |

前端消费 `AnyActDetail` / `ActDetailRestricted`，其方向等作者字段不存在；不能用作者 DTO 在前端删字段来模拟角色数据。来源、演法备注和秘密设定必须由后端过滤。

## 4. 人类回合与私聊

HandTray 根据当前 act、活动 run、awaiting seat 判断轮到本人，台词/动作至少一项，提交 `/runs/{id}/human-turn` 后清空输入。作者 DriverTray 可以跳过、让 Agent 代演，或坐进本人席位。没轮到时展示等待状态；SSE 终态与旧 run 的等待/进度有单调性保护及 QueryClient 回归，见 02。

私聊有两条不同入口：

- 当前角色界面可提交 `/acts/{id}/requests` 申请；作者可开子场次并通过 `/sub-channels/{id}/run` 启动私聊回合。轮到人类时同一 HandTray 可出手，后端按 run 的 phase.scope 将内容写入该私聊。
- 已开私聊直接发送 `/sub-channels/{id}/messages`：HandTray 通过 `/acts/{id}/sub-channels` 读取当前角色参与的场次，显示参与者并复用 SubChannelItem 的直接发言编辑器；角色不挂管理操作。`can_message=false` 时不给发言入口，覆盖未占据该人类席位的作者角色预览。

轮到本人使用独立 `aria-live=assertive` / `aria-atomic=true` 提示，出手后清空；稿纸独立 polite 计数区每 2 秒最多播报一次。浏览器验证可访问描述、本人回合通知与整幕不设 live 区；未实际执行所有读屏软件组合。

## 5. 路由与全局页面

剧本内 RoleGuard 按 canSee 检查 lines、compare、insights、agents、export、settings；不允许时返回该剧本舞台并通知。舞台和当前线世界页允许角色使用。

拥有者的视图状态按剧本保存：AppShell 离开 `/channels/:id` 后使用全局作者外壳，返回时恢复此前角色状态并重新校验归属。到书房不自动 exitSeat；同一剧本的角色查询不会共享作者键。访客则锁定席位并不能使用全局作者页面。该语义已有跨故事路径、刷新以及书房返回同一 Wiki 路径/角色的桌面和移动回归，快速并发导航仍保留扩大覆盖目标。

## 6. 邀请与访客

`/join/:token` 认领后保存当前标签页的 guest token、绑定席位/剧本与身份信息，进入 `/theatre/:channelId`；无 `/invite/:token` 前端路由。存储可写性在消费邀请前检查。

访客视图始终 locked，退出作者操作不可用。ChannelScopeProvider 先请求 `/me` 复核身份，剧本或席位不匹配时不渲染故事；访问普通 AppShell 路由被送回剧场。失效身份显示可重试反馈。REST 与 fetch SSE 都使用 guest token 和绑定席位，媒体通过带鉴权的 blob 路径读取。

剧场复用稿纸、ScenePlate、HandTray；“我所知”抽屉包含设定与“我记得的事”切换。记忆面板读取当前角色可见的 screen 事件，允许加载更早的 6 幕窗口，不是另建作者摘要或秘密记忆。托盘显示可见画像与档案入口。最后路由按剧本/视角保存到 sessionStorage，书房恢复时校验允许路径；不构成跨设备存档导航。

## 7. 占据者变化、多标签与恢复

sessionStorage 按标签页隔离，席位占据者是服务器共享状态。seat.changed 对当前席位的变化使拥有者/访客重新校验，不仅检查 occupant.kind。OwnerSeatGuard 在渲染角色子树前请求 `/me` 与席位，非本人 human、缺失席位或错误时取消查询、退出模式并清缓存；GuestAccessGuard 重验 token，失效时隐藏故事与私聊并清缓存。另一 human 与 Agent 替换的桌面/移动回归已通过；多标签和全部过期/删除时序未穷举。

保留目标：刷新首先校验归属；失去席位后退出或停止访问并明确提示；旧流晚到事件不能进入新视图；角色 run 失败不展示作者费用/模型细节。现有服务端权限保证不能替代前端状态一致性验证。

## 8. 验收与测试欠账

保留 AC-FE-VIEW-01/02/03、AC-FE-STAGE-02/07、AC-FE-THEATRE-01/02/04 和 V-1d：

- 显式进入/退出后所有故事 REST/SSE 身份一致；角色 DOM 与全部缓存无不可见私聊文本。
- 作者专用路由、作者助手、公开/秘密资料、媒体与访客边界逐项验证。
- 新视图首帧不得复用旧数据；在飞请求、重连、切路由、刷新与不同标签页分别覆盖。
- 当前角色的人类主场/私聊回合可出手；其他角色等待不误触发输入。
- 席位转给 Agent/其他 human、删除、过期 token 时状态正确。

`seatAccess`、`lastRoute`、`streamCache` 的 Node 回归及 `access-scale` / `creative-flow` 浏览器用例已形成正式脚本；CI 配置运行这批检查。上述整个矩阵不因部分自动回归通过而视为穷举，可运行清单与执行边界见 07/09。
