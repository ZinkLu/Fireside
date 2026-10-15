# Wiki 与事件阅读

世界与剧本 Wiki 由 `web/src/widgets/wiki/`、事件阅读由 `web/src/widgets/events/` 实现；页面入口分别是 WorldPage 与 ChannelWorldPage。本文记录阅读结构、数据边界和持续验证方式。

## 信息结构

- 世界 Wiki：`/worlds/:worldId`。档案索引与阅读页并排，人物设定、初始认知、关系和相关设定分区阅读；创建、编辑和收起档案保留在世界入口。面板宽度不足 640px 时（手机，或平板宽度下带应用侧栏），索引换成「当前档案／档案类型」选择器；未保存的编辑草稿按标签页保留（[13](13-frontend-audit.md) FE-A01、FE-A02）。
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

Wiki 的专用档案、设定详情、事件及通用实体/剧本/世界/媒体查询均把角色视角纳入缓存键。界面遵从角色 DTO，不展示他人私有档案、作者演法备注、隐藏的事实来源或作者层级标记；角色关系图对自己的信念用实线、其他信念用虚线。选中事件从当前可见记录中重新派生。跨全局路由、刷新与席位换人的回归已建立；所有在飞请求、mutation、多标签和媒体权限组合仍需按 [06](06-view-mode.md) 扩大覆盖。

来源事件只有在确认属于当前可见分支时才提供链接；其他来源说明当前分支未包含该事件，不构造错误的剧本链接。现有 API 没有跨剧本事件定位端点。

现有手写接口创建的是世界设定，所以不提供虚假的“添加 Overlay”按钮。修订、撤回和提升沿用既有 API，并说明影响范围；详情的生效状态从最新查询派生。世界流与剧本流同时刷新设定及详情。

## 主题与样式

Wiki 与事件组件样式使用 `@fireside/theme` 生成的 `--fs-color-*`、`--fs-font-*`、`--fs-space-*` 等语义变量，以及基于这些变量的 `color-mix()`。主题规格和生命周期以 [08-story-themes](08-story-themes.md) 为准；历史变量只通过 renderer 的兼容别名过渡，不在组件内另存主题默认值。

布局尺寸和响应式规则保留在组件样式中。修改 Wiki、事件或稿纸时，联合检查 WorldPage、ChannelWorldPage、StagePage 和 ScriptPaper 的深链、浅深色与窄屏行为。

## 验证入口

前端执行现有的构建、TypeScript 与 ESLint 检查。逻辑回归：

```sh
node --test frontend/packages/web/src/widgets/events/eventChronicleModel.test.mjs \
  frontend/packages/web/src/widgets/stage/stageSelection.test.mjs
```

浏览器验收使用独立 `FIRESIDE_HOME` 的样例，覆盖基础/Overlay/合并范围、两条分支、来源与档案深链接、搜索、角色权限、390px 窄屏和深色主题。按 [09-ui-audit](09-ui-audit.md) 记录本次结果与未覆盖项；临时样例与截图不进入产品或用户数据库。
