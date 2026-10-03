# Wiki 与事件阅读

实现分支：`codex/wiki-events-design`。从 `feat/full-design` 的 `fb839bc` 创建独立 worktree；主题系统完成后再合并。

## 信息结构

- 世界 Wiki：`/worlds/:worldId`。档案索引与阅读页并排，人物设定、初始认知、关系和相关设定分区阅读；创建、编辑和收起档案保留在世界入口。
- Story Wiki：`/channels/:channelId/world`。人物基础档案继承世界 Wiki；关系和相关设定按当前平行线展示。
- 设定：当前生效、世界基础、剧本 Overlay 三个范围。条目展示归属、知情范围、写入幕、标签与来源；详情承载修订、终止和编辑动作。
- 事件记录：按幕与事件序号分组；支持内容、人物、场景、类型与场次筛选，以及顺序/倒序。详情显示正文、实际受众、在场席位、发生场景及有证据关联的纪要。
- 稿纸、事件、设定、关系图和人物档案之间通过 URL 跳转，保留当前平行线。`tab`、`entity`、`event`、`branch`、`layer` 支持直接进入对应内容。

不新增品牌口号或装饰性文案。没有图片的档案使用名称首字；有图片时使用已有媒体 API。

## 数据边界

| 视图 | 请求 |
| --- | --- |
| 世界基础 | `facts?layer=world`，不带分支 |
| 当前生效 | `facts?branch=:branch&effective=true` |
| 剧本 Overlay | `facts?branch=:branch&layer=channel&effective=true` |
| 事件 | 服务端已按视角过滤的 `screen?branch=:branch` |

导航分支独立于世界基础查询保存，避免从基础条目跳人物档案时回到正传。人物关系仅展示没有结束位置的状态边；事件记录使用完整的可见分支链。

档案查询、设定详情和事件查询均隔离角色视角缓存。界面遵从角色 DTO，不展示他人私有档案、作者演法备注或隐藏的事实来源。选中事件始终从当前可见记录中重新派生。

来源事件只有在确认属于当前可见分支时才提供链接；其他来源说明当前分支未包含该事件，不构造错误的剧本链接。现有 API 没有跨剧本事件定位端点。

现有手写接口创建的是世界设定，所以不提供虚假的“添加 Overlay”按钮。修订、撤回和提升沿用既有 API，并说明影响范围；详情的生效状态从最新查询派生。世界流与剧本流同时刷新设定及详情。

## 主题合并

新增样式限定在 `widgets/wiki/`、`widgets/events/` 的组件类名中。使用现有语义变量 `--bg`、`--surface`、`--panel`、`--ink`、`--muted`、`--line`、`--accent`、`--accent-soft`、`--radius`、`--font-ui`、`--font-serif`，以及基于这些变量的 `color-mix()`。

本分支不修改 `Theme.tsx`、全局 token、`system.css` 或 `shell.css`。主题分支合并后，优先将这些语义变量映射到新主题体系，再复查页面，不把主题默认值写回组件。共同修改的入口集中在 WorldPage、ChannelWorldPage、StagePage 和 ScriptPaper。

## 验证入口

前端执行现有的构建、TypeScript 与 ESLint 检查。逻辑回归：

```sh
node --test frontend/packages/web/src/widgets/events/eventChronicleModel.test.mjs \
  frontend/packages/web/src/widgets/stage/stageSelection.test.mjs
```

浏览器验收使用独立 `FIRESIDE_HOME` 的灰港样例，覆盖基础/Overlay/合并范围、两条分支、来源与档案深链接、搜索、角色权限、390px 窄屏和深色主题。临时样例与截图不进入产品或用户数据库。
