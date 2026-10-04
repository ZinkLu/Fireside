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
3. `viewStore.enterSeat(channelId, seat)`，随后 `queryClient.clear()`。
4. ClientProvider 重新派生带 as_seat 的客户端；流 effect 关闭旧订阅、重新订阅。
5. 受限剧本路由由 RoleGuard 返回舞台。

PATCH 失败不切视图。退出反向清库并删除该剧本视图状态，但不把占据者改回 Agent；作者仍可在 DriverTray 跳过、让 Agent 代演或重新坐席出手。busy 用于操作 pending，但没有原计划的长度为 1 的串行切换队列。

**D-032 验收仍有效**：新视图不能出现旧作者正文或缓存。显式切换有 cancel/clear，但通用 entities/channel 等键尚缺视角维度；交叉全局路由、快速切换和在飞 mutation 的边界仍需验证。当前未建立“整个缓存序列化没有私密文本”的持续前端测试。

## 3. 角色界面

| 内容 | 当前行为 | 尚未完成的原目标 |
|---|---|---|
| 视角提示 | 顶栏角色标签、普通 ViewBanner、退出作者按钮 | Banner 未固定视口，长文/弹层中不保证常驻 |
| 方向、总结、候选、冲突、提醒、批注 | 不挂作者工作台；服务端返回 Restricted DTO | 持续 DOM/缓存隔离测试待补 |
| 稿纸 | 只渲染服务端可见事件；隐藏 director 块；可见私聊内嵌 | 当前私聊标题未实现完整参与者说明 |
| 世界页 | “我所知”，只读可见档案/设定/事件/关系 | FactsPanel 仍显示世界/剧本层标记；own 信念边未区别线型 |
| 导航 | 无平行线/对照/诊断/导出/剧本设置/角色配置入口，直达由守卫拦截 | 全局作者路径的模式语义需明确，见第 5 节 |
| 席位与费用 | 席位只读，隐藏累计费用与运行控制 | 拥有者席位恢复与换给另一 human 未完整验证 |

前端消费 `AnyActDetail` / `ActDetailRestricted`，其方向等作者字段不存在；不能用作者 DTO 在前端删字段来模拟角色数据。来源、演法备注和秘密设定必须由后端过滤。

## 4. 人类回合与私聊

HandTray 根据当前 act、活动 run、awaiting seat 判断轮到本人，台词/动作至少一项，提交 `/runs/{id}/human-turn` 后清空输入。作者 DriverTray 可以跳过、让 Agent 代演，或坐进本人席位。没轮到时展示等待状态；迟到的 SSE 终态/等待状态仍有缓存单调性欠账，见 02。

私聊有两条不同入口：

- 当前角色界面可提交 `/acts/{id}/requests` 申请；作者可开子场次并通过 `/sub-channels/{id}/run` 启动私聊回合。轮到人类时同一 HandTray 可出手，后端按 run 的 phase.scope 将内容写入该私聊。
- 设计中的已开私聊直接发送 `/sub-channels/{id}/messages`，当前只在作者 SubChannelItem 有编辑器。角色/访客没有独立的直接私聊编辑器，需要作者启动回合。不能说角色完全无法私聊；这是直接发言路径的交互差距。

轮到本人须有清晰提示，且不能把未参与私聊或其他角色的等待状态带入托盘。当前 HandTray 尚无原要求的 aria-live=assertive，需补辅助技术检查。

## 5. 路由与全局页面

剧本内 RoleGuard 按 canSee 检查 lines、compare、insights、agents、export、settings；不允许时返回该剧本舞台并通知。舞台和当前线世界页允许角色使用。

拥有者的视图状态按剧本保存：AppShell 离开 `/channels/:id` 后使用全局作者外壳，返回时可能恢复此前角色状态。当前不会因为到书房自动调用 exitSeat；也不能宣称角色在任意全局路径都被拒绝。旧文档对导入“允许/不可达”的互相矛盾描述以这里的当前行为替代。是否在全局导航时退出、以及返回时清库/隔离，是待明确和验证的产品/缓存边界。

## 6. 邀请与访客

`/join/:token` 认领后保存当前标签页的 guest token、绑定席位/剧本与身份信息，进入 `/theatre/:channelId`；无 `/invite/:token` 前端路由。存储可写性在消费邀请前检查。

访客视图始终 locked，退出作者操作不可用。ChannelScopeProvider 先请求 `/me` 复核身份，剧本或席位不匹配时不渲染故事；访问普通 AppShell 路由被送回剧场。失效身份显示可重试反馈。REST 与 fetch SSE 都使用 guest token 和绑定席位，媒体通过带鉴权的 blob 路径读取。

剧场当前复用稿纸、ScenePlate、HandTray 和只含 FactsPanel 的“我所知”抽屉；未实现单独“我记得的事”栏或 localStorage 最后路由恢复。服务端持久化与刷新恢复访客身份已有路径，但不应据此写成跨设备存档导航已实现。

## 7. 占据者变化、多标签与恢复

sessionStorage 按标签页隔离，席位占据者是服务器共享状态。当前 seat.changed 在 occupant.kind 不再 human 时让拥有者退出，locked guest 则重验身份；尚未完整处理换给另一 human、席位删除和拥有者刷新后席位已非本人占据。

保留目标：刷新首先校验归属；失去席位后退出或停止访问并明确提示；旧流晚到事件不能进入新视图；角色 run 失败不展示作者费用/模型细节。现有服务端权限保证不能替代前端状态一致性验证。

## 8. 验收与测试欠账

保留 AC-FE-VIEW-01/02/03、AC-FE-STAGE-02/07、AC-FE-THEATRE-01/02/04 和 V-1d：

- 显式进入/退出后所有故事 REST/SSE 身份一致；角色 DOM 与全部缓存无不可见私聊文本。
- 作者专用路由、作者助手、公开/秘密资料、媒体与访客边界逐项验证。
- 新视图首帧不得复用旧数据；在飞请求、重连、切路由、刷新与不同标签页分别覆盖。
- 当前角色的人类主场/私聊回合可出手；其他角色等待不误触发输入。
- 席位转给 Agent/其他 human、删除、过期 token 时状态正确。

这些前端组件/端到端用例尚未形成持续门禁；可运行纯函数测试及浏览器步骤见 07/09。单次人工验收不代表上述矩阵已全部完成。
