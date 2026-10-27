# 幻想文学与世界观创作工具调研

调研日期：2026 年 10 月 19 日。

用途：独立产品调研，供后续比较、注册体验和资料留存。

本次关注长篇幻想文学、系列小说和原创世界的创作工具，比较它们怎样组织设定、历史、人物关系、情节和正文，同时核实 AI、API 与 MCP 的支持情况。事实依据主要为官方产品页面和公开文档；第三方集成单独注明。未登录付费账户实测，推荐顺序属于基于公开功能的判断。

值得优先体验的是 Campfire、Novelcrafter、Aeon Timeline 和 Notebook.ai，分别观察完整设定体系、随剧情变化的设定、历史与叙述顺序，以及通过提问积累世界观的方式。

## 评价重点

幻想文学创作工具可以从以下方面比较：

| 维度 | 需要解决的问题 |
| --- | --- |
| 设定结构 | 人物、组织、文化、宗教、语言、制度、地理和超自然规则怎样组织？ |
| 信息关联 | 一个地点、人物或事件，能否方便地关联其他设定与正文？ |
| 时间与变化 | 能否表示身份、关系、认知和政治格局随故事发生的变化？ |
| 叙述安排 | 世界中实际发生的历史，与读者获知信息的顺序，能否分别维护？ |
| 正文工作流 | 设定能否进入场景、大纲、写作和修订过程？ |
| 长期维护 | 多部作品能否复用设定，资料能否导出、备份与迁移？ |
| AI 与外部工具 | 原生 AI、官方 API、官方 MCP 和社区插件分别提供什么能力？ |

有关系图或时间线，只能说明工具提供了相应的组织方式。自动发现设定矛盾、避免人物提前知道后文等效果，需要在实际作品中验证。

## 已关注产品的不同侧重

| 产品 | 创作重心 | 值得研究的设计 |
| --- | --- | --- |
| [World Anvil](https://www.worldanvil.com/features/worldbuilding-templates) | 世界百科，并覆盖小说与跑团 | 25 种以上设定模板，以问题引导人物、文化、语言、文明等内容。适合观察世界观的分类和提问框架。 |
| [Campfire](https://campfirewriting.com/worldbuilding-tools) | 世界设定与小说写作结合 | 18 个模块，包含文化、宗教、哲学、语言、魔法、物种等；模块面板可调整。适合观察设定如何形成一套完整的创作工作区。 |
| [LegendKeeper](https://www.legendkeeper.com/) | 地图、设定 Wiki 与协作 | 地理位置与设定条目的连接、自动链接、共享和权限。官方定位偏桌面角色扮演游戏，也面向小说作者和世界观创作者。 |
| [Kanka](https://kanka.io/features) | 跑团与世界观的实体管理 | 人物、地点、组织、事件等对象之间的联系，以及多人协作时的信息可见性。 |
| [Novelcrafter](https://www.novelcrafter.com/features/codex) | 以小说为中心的设定集与 AI 写作 | Codex 的别名、关联和跨作品复用，以及随剧情推进而改变设定的 Progressions。 |
| [Sudowrite](https://docs.sudowrite.com/using-sudowrite/1ow1qkGqof9rtcyGnrWUBS/what-is-story-bible/jmWepHcQdJetNrE991fjJC) | 构思、大纲与正文生成 | Story Bible 将人物、世界观、大纲和场景组织为写作上下文。适合观察设定如何服务于生成和改写。 |

World Anvil 另外提供 Manuscripts，把世界设定与小说写作连接起来。其功能也包含家族树、外交关系、幻想历法等，不必只按跑团软件理解。[官方 FAQ](https://www.worldanvil.com/faq)

Campfire 的特色在于设定类型比较细。例如，文化、宗教、哲学、语言和魔法分别有对应模块，而 Systems 模块可以用流程图连接元素。对于希望细致构造社会与规则的作者，这是值得体验的设计。[官方世界观工具介绍](https://campfirewriting.com/worldbuilding-tools)

## AI 和接口信息核实

### World Anvil 的 MCP 来自社区

公开的 [wlcarden/worldanvil-mcp](https://github.com/wlcarden/worldanvil-mcp) 仓库明确注明由社区维护，支持 Claude Code、Cursor 等 MCP 客户端。“90+”是该项目声称提供的工具数量，不代表 World Anvil 官方推出了 90 多项 AI 创作能力。

World Anvil 本身有官方 API。用户 API Token 需要 Guild 会员；开发应用所用的 Application Key 与用户 Token 是不同的凭据。社区 MCP 的 README 说明，其默认方式通过公共代理工作，也提供自行部署代理的说明。[官方 Token 页面](https://www.worldanvil.com/api/auth/key)、[官方 API 文档](https://www.worldanvil.com/api/external/boromir/documentation)

因此，应分别评价平台的官方数据接口与社区 MCP 的维护、实现和使用条件。

### LegendKeeper 已发布官方 API 和 SDK

LegendKeeper 在 **2026 年 10 月 12 日**发布官方 API 和 SDK，可操作页面、地图、看板和时间线。官方开发者文档提供 TypeScript SDK 和 OpenAPI 描述。[发布公告](https://www.legendkeeper.com/foundations-vol-3/)、[开发者入口](https://www.legendkeeper.com/developers/)

其官网仍明确表示没有内置生成式 AI。官方接口提供了接入外部工具的基础；本轮未确认官方 MCP 产品。[官网 FAQ](https://www.legendkeeper.com/)

### Kanka 免费版和 API 均已确认

Kanka 免费版提供不限数量的 campaigns 和 entries。付费档位增加其他能力，不能据此把所有功能都理解为免费。[官网及免费版说明](https://kanka.io/)

官方 REST API 对所有账户免费开放，可读取和修改当前用户有权访问的内容。API 不绕过成员身份、角色和条目权限。[官方 API 概览](https://app.kanka.io/api-docs/1.0/overview)

### Campfire 的 AI 积分说法缺少官方依据

本轮核查的 Campfire 官方功能页、FAQ 和收费页，没有支持“高级 AI 功能需要订阅积分”的信息。官方收费结构围绕写作与世界观模块、条目额度，以及订阅或买断方案展开。因此，不将其列为已确认的 AI 积分产品，也不据此断言它永远不会增加 AI 功能。[官方定价](https://www.campfirewriting.com/pricing)、[官方 FAQ](https://www.campfirewriting.com/faq)

明确采用 AI 积分的是 **Arcweave**。其官方文档列出设计助手、元素生成、元素优化和图像生成的积分消耗。[Arcweave AI 文档](https://docs.arcweave.com/project-tools/ai-features/overview)

### Arcweave 已提供官方托管 MCP

Arcweave 在 **2026 年 10 月 16 日**公布官方托管 MCP，可供外部 AI 助手读取故事、检查分支、管理内容和导出项目。目前需要 Team 工作区和相应 API 权限。[发布记录](https://arcweave.com/whats-new)、[官方 MCP 文档](https://docs.arcweave.com/integrations/mcp)

## 值得补充的创作工具

| 工具 | 主要用途 | 幻想文学创作中的价值 |
| --- | --- | --- |
| [Aeon Timeline](https://www.aeontimeline.com/getting-started/planning-fiction-from-scratch) | 复杂故事的时间组织 | 支持幻想历法，区分事件发生顺序与叙述顺序。适合多代人物、王朝历史、多视角与倒叙。 |
| [Plottr](https://plottr.com/features/) | 情节规划与系列设定集 | 将主线、支线、人物弧线放入场景卡片视图；可记录视角人物、目标和冲突，并形成系列大纲。 |
| [Lore Forge](https://loreforge.com/) | 小说正文与世界设定一体化 | 故事分章节和场景，同时维护组织、文化、地点、物品、魔法与技术；一个项目可容纳多个故事。 |
| [Notebook.ai](https://new.notebook.ai/for/writers) | 通过问题补全世界 | 为设定建立专用页面，提出问题并将答案存回条目；支持自定义字段与双向关系。 |
| [Fantasia Archive](https://fantasiaarchive.com/) | 免费离线世界观档案 | 预设人物、章节、语言、货币等类型，并提供双向关系、层级分类、搜索和导入导出。[作者功能介绍](https://cartographyassets.com/assets/10089/fantasia-archive/) |
| [Obsidian](https://obsidian.md/) | 可自由定制的个人设定知识库 | 本地 Markdown 配合属性、链接、Canvas 和 Bases，适合已经有自己的分类方法、希望控制资料结构的作者。[Bases](https://obsidian.md/help/bases)、[Canvas](https://obsidian.md/canvas) |
| [Scrivener](https://www.literatureandlatte.com/scrivener/overview) | 长篇正文、研究资料与修订 | 拆分和重组长篇稿件，把参考资料放在写作旁边。适合观察从大量准备材料到完整书稿的工作流。 |

Lore Forge 官方资料列出免费的 Windows、Mac 和 Linux 本地桌面版；Web 应用、云端项目和跨设备同步等属于 Pro。其网页在本轮文本抓取中未完整呈现，功能和套餐信息主要依据官方页面的搜索索引，具体体验需下载确认。[官方定价](https://loreforge.com/pricing)、[下载入口](https://loreforge.com/download)

Obsidian 的 Bases 是内置插件，可按属性查看、编辑、筛选和排序本地笔记；官方也已有 CLI，可用于脚本、自动化和外部工具集成。选择这一路线，需要作者自行设计设定分类与工作流。[Bases 文档](https://obsidian.md/help/bases)、[CLI 文档](https://obsidian.md/help/cli)

## 三个值得深入体验的设计

### Aeon Timeline 区分历史与叙述顺序

一次王朝覆灭可以发生在三百年前，而读者直到第三卷才知道真相。Aeon Timeline 允许事件分别参与时间顺序和叙述顺序，也允许背景历史只存在于世界时间线中。

对于跨时代、多视角、插叙和系列小说，这种设计可以帮助作者同时维护世界历史与信息揭露安排。[官方说明](https://help.timeline.app/article/149-chronological-vs-narrative-order)

### Novelcrafter 记录随剧情变化的设定

Progressions 可以在故事中的具体位置追加或替换 Codex 信息。例如，人物前期相信某种制度，后来知道制度背后的秘密，其立场和认知发生变化。官方教程展示了如何用这一机制记录人物弧线，并将变化提供给 AI。

这值得用同一人物在不同场景中的身份、关系和知识状态来测试。避免后文信息提前进入生成内容的实际稳定性，需要单独验证。[人物弧线教程](https://www.novelcrafter.com/courses/codex-cookbook/tracking-character-arcs)

### Notebook.ai 用提问积累设定

Notebook.ai 会围绕已有页面提出问题，将回答存入对应条目。某一类页面的模板字段修改后，可以同步到同类型页面；关联页面也可以形成双向链接。

其价值在于观察：作者怎样从一个初始念头，经过一系列具体问题，逐步积累可查询和可关联的世界设定。[官方作者介绍](https://new.notebook.ai/for/writers)

## 游戏叙事与地图工具

### Arcweave 与 articy:draft X

[Arcweave](https://arcweave.com/video-games) 偏向分支剧情、任务、对话与故事逻辑，支持协作和试玩；[articy:draft X](https://www.articy.com/en/) 将故事线、人物、变量等组织成可视化数据库，并提供游戏引擎集成和内容流程工具。

如果创作涉及互动小说、选择分支或游戏任务，可以进一步研究它们。对于主要写线性长篇小说的作者，是否值得引入这套工作流，应取决于实际的分支需求。

### Azgaar 与 Inkarnate

[Azgaar’s Fantasy Map Generator](https://azgaar.github.io/Fantasy-Map-Generator/) 提供政治、文化、宗教、生态等地图图层，适合探索世界的空间结构。[官方教程](https://github.com/Azgaar/Fantasy-Map-Generator/blob/master/docs/wiki/Quick-Start-Tutorial.md)

[Inkarnate](https://inkarnate.com/) 更偏地图绘制与视觉素材，提供地图资产和可进一步编辑的社区地图。它适合把已有地点与世界布局表现出来。

这些工具可以补充地理层面的创作，但不能仅凭地图的细致程度判断社会历史或故事因果是否成立。

## 东方幻想题材的试用方法

应分别评估模板内容和组织设定的方法。文化、宗教、组织、历史、物品和关系等结构可以用于东方幻想；默认示例与美术风格并不能直接决定适用范围。

可用宗门、师承、香火、科举、年号，以及人物的本名、字号和法号，测试工具的实际适配能力。Campfire 的自定义面板、Novelcrafter 的自定义字段，以及 Obsidian 的属性和模板，都提供了可调整结构的切入点。

建议在不同工具中使用同一个小设定：

> 一个依靠祖先祭祀维持法术的王朝，正在推行禁止私祭的新法；主角前期相信这项改革，后来发现自己的家族靠私祭维生。

| 试用任务 | 观察重点 |
| --- | --- |
| 建立法术、祭祀与禁令 | 能否表达规则、限制、代价和例外，而不仅是填写名称与简介？ |
| 连接家族、祖先、官府与主角 | 关系能否指向具体设定，修改后是否容易找出受影响的内容？ |
| 记录主角前后不同的认知 | 能否按场景维护知识变化，AI 获得的上下文是否符合当时状态？ |
| 安排三百年前的历史和第三卷的揭密 | 能否分别维护发生时间与叙述位置？ |
| 让第二部小说复用世界 | 哪些设定可以共享，哪些需要保留作品或时间阶段的差异？ |
| 导出并重新打开资料 | 导出的文字、链接、图片、关系与时间线是否保留到所需程度？ |
| 使用中文姓名与别名写作 | 输入法、自动匹配、搜索、字数统计和导出是否符合中文创作习惯？ |

这些是建议的体验任务，不代表所有产品都已经支持相应能力。

## 建议体验顺序

1. **Campfire**：先观察完整设定体系，尤其是文化、宗教、语言、魔法与正文之间的组织方式。
2. **Novelcrafter**：重点测试 Codex、别名、跨作品复用和 Progressions。
3. **Aeon Timeline**：测试历史时间、人物经历与叙述顺序的分离。
4. **Notebook.ai**：观察问题怎样引导作者补全设定，以及答案如何回到结构化页面。

如果更关注自由定制和本地资料，优先补看 Obsidian、Fantasia Archive 和 Lore Forge；如果更关注外部 Agent 接入，进一步比较 Kanka 的官方 API、LegendKeeper 的新 API/SDK，以及 Arcweave 的官方 MCP。

各产品的原生功能、第三方集成、套餐与维护状态可能变化。本文中的日期用于保留本次核实的时间范围，正式选择工具时应再次检查相应官方页面。
