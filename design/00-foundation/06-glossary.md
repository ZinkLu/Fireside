# 06 · 术语表与界面禁用词

三栏对照：**用户可见词**（界面唯一允许使用的说法，P6）、**内部术语**（文档与 PRD 用语）、**代码标识符**（包 / 类 / 字段）。任何一列的改动都要同步另两列。

用词分两种语域（D-063，详见 [信息架构](../20-frontend/11-information-architecture.md) §3）：**创作语域**（舞台、稿纸、世界页）可以用戏剧与写作的行话——幕、稿纸、席位、旁白、正传、伏笔；**配置语域**（设置页、表单字段、导航、错误与帮助文案）只用直白、通用的说法——API 密钥、模型、图像、音频、默认、启用。一个概念只有一个名字；改名后旧说法登记到 §7.1，由扫描测试拦截。早期设计文档与 PRD 里的旧说法以本表为准。

## 1. 结构

| 用户可见 | 内部术语 | 代码 | 说明 |
|---|---|---|---|
| 世界 | World | `World` `wld_` | 长期资产 |
| 人物 / 地点 / 物件 / 势力 / 概念 | Entity（kind） | `Entity.kind` | 图的节点 |
| 角色档案 | CharacterProfile | `CharacterProfile` | 怎么演 |
| 剧本 / 牌局 | Channel | `Channel` `chn_` | 编剧模式叫剧本，跑团模式叫牌局 |
| 幕 / 场次 | Act | `Act` `act_` | |
| 席位 | Seat | `Seat` | |
| 驱动席 · 导演 / GM · 主持人 | Driver seat（三职能） | `Seat(role=driver)` `driver_label` | 作者侧按模式显示"导演 / GM"；玩家侧（剧场）统一称"主持人" |
| 私下（交谈）| private 子 channel | `SubChannel(kind=private)` | |
| 幕前指令 | director 子 channel | `SubChannel(kind=director)` | |
| 裁定 | adjudication 子 channel | `SubChannel(kind=adjudication)` | |
| 桌外说话 | OOC 子 channel | `SubChannel(kind=ooc)` | |
| 稿纸 / 公屏 | main screen（append-only 事件流） | `Event(sub_channel_id=null)` | |
| 模式 · 编剧 / 跑团 / 自定义 | 权限矩阵预设 | `PermissionMatrix.preset` | 剧本设置「模式」分区；旧称"写法" |
| 功能（旁白 / 幕前指令 / 私下交谈 / 桌外说话 / 裁定） | 矩阵字段 | `narrator` `director_channel` … | 「模式」分区里的「启用的功能」；旧称"机关" |

## 2. 版本与分支

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 故事线 | Branch（ref） | `Branch` `brn_` |
| 正传 | canon（指针） | `Timeline.canon_branch_id` |
| 番外 / 弃稿 | 非正传分支 | 派生 |
| 这一幕定稿 | commit | `commit()` |
| 从这一幕重写 | redraft（branch_from(parent) + open_draft） | `redraft()` |
| 分出新故事线 / 从这一幕分出新故事线 | branch_from | `branch_from()` |
| 采纳到正传 | cherry-pick 到分支 | `pick()` |
| 加入世界设定 | 上提到世界层 | `promote()` |
| 对比 · 对比故事线 | 语义 diff | `compare()` |
| 关键幕 | 关键幕 / 分歧点 | `ActRecord.is_key_act` |
| 合并成流程图 | 折叠 fold | `fold()` |

## 3. 资产

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 设定 | fact | `Fact` `fct_` |
| 发生的事 | event | `Event` `evt_` |
| 世界设定 / 剧本设定 · 当前生效 | 归属层 world / channel · 生效视图 | `Fact.layer` |
| 谁知道 · 所有人 / 只有… | knowledge scope common / secret | `Fact.knowledge` |
| 已失效（自第 N 幕） | 终止记录 | `FactTermination` |
| 新设定 | 设定候选 | `FactCandidate` |
| 冲突 · 以哪条为准 | 冲突 | `Conflict` |
| 伏笔 · 未回收的伏笔 | Annotation(thread) · 悬置 | `Annotation` |
| 闲置设定 | 死设定（dead fact） | `dead_facts` |
| 提醒 | Reminder | `Reminder` |
| 达成度 / 偏离 / 新设定 | Summary 三项 | `Summary.achievement / deviations / candidates` |
| 方向 · 简单方向 / 具体场景 | Direction · intent / scene | `Direction.granularity` |
| 意图 / 占位 | intent / placeholder | `Direction.placeholders` |

## 4. 导出与导入

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 导出剧本 | script projection（fact + event） | `export_script(branch_id)` |
| 导出模组 | module projection（世界层 fact 出生值） | `export_module(world_id)` |
| 读给玩家听的 / 只有主持人看的 | boxed text / GM notes | `Fact.presentation` |
| 加载模组 | module load | `import.load_module()` |
| 从规则书导入 | rulebook import | `import.rulebook` |
| 作品 | 本地发布条目 | `Work` `wrk_` |
| 版本 | 作品的不可变快照 | `WorkVersion` `wvr_` |
| 撤回版本 | 禁止该版本新增取用 | `WorkVersion.status=withdrawn` |
| 取用 / 取用并新建剧本 | 从模组 / 剧本固定版本独立开一份 | `PublicationService.use()` |
| 作品库 | Work 列表页（侧栏「创作」组） | `pages/WorksPage` |

## 5. 模型与花费

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 模型服务 · API 密钥 | provider · API key | `ProviderView` · `secrets.yaml` |
| 默认模型 · 主模型 / 轻量模型 / 嵌入模型 | 没有 Agent 指定模型时用的三个槽位（D-057，取代旧的"分层用模型"） | `ModelDefaults`（default / cheap / embed） |
| 文本 / 图像与音频 | 服务类别 text / media | `ProviderView.kinds` |
| 关键幕模型 | 命门幕模型 | `AgentTemplate.key_act_model` |
| Agent 模板 | 每个 Agent 的全局配置：引擎、模型、系统提示词、缺省工具、技能与上下文管理 | `AgentTemplate` |
| Agent 档案 | 一部剧本里某个 Agent 怎么演：世界观、口吻、额外要求与模型、工具覆盖；留空跟 Agent 模板（不同于世界里人物的「角色档案」） | `AgentProfile` |
| 席位与 Agent · 席位 / 辅助 Agent | 剧本设置里席位与 Agent 档案的合并视图：席位 = 驱动席与人物席位，辅助 Agent = 不占席位的 Agent | 前端 `CastSection` |
| 调用记录 | Agent trace | `AgentTrace`（剧本侧栏「调用记录」、人物操作中的调用记录抽屉） |
| 演员 / 幕前指令 / 旁白 / 幕总结 / 方向助手 / 驱动席 / 创作助手 | Agent 的职责名（actor / director / narrator / summarizer / direction_assistant / driver / authoring_assistant）；写幕前指令的 Agent 不叫「导演」，「导演」是编剧写法下驱动席的称呼 | `AgentRole` · `terms.agentRole` |
| 本地模型 | OpenAI 兼容本地端点 | `OpenAICompatibleAdapter` |
| 约 ¥x | 报价 | `Quote` |
| 累计 / 本月已花 | 账本聚合 | `UsageLedger` |
| 推演前显示预估花费 | quote_before_run | `policy.quote_before_run` |
| 同时推进的故事线 | parallel_limit | `policy.parallel_limit` |

## 6. 视图与游玩

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 作者视图 · 全知 | author view | `viewMode = author` |
| 坐进席位 / 你现在是张三 | role view（as_seat） | `viewMode = {seat}` · `?as_seat=` |
| 由我扮演 / 交给 Agent | 占据者切换 | `Seat.occupant` |
| 空席 · 创建邀请链接 | 邀请 | `Invite` |
| 剧场 | 玩家界面 | `pages/theatre` |
| 幕目录 | 剧本侧栏中的幕索引 | `ActIndex` |
| 本幕操作 | 播放之外的幕级阅读/配音操作 | `ActBar` · `Menu` |
| 本幕工具 | 方向、提醒、旁白、私下对话、重推或弃掉 | `ActToolsDrawer` |
| 人物 / 人物操作 | 人物面板入口 / 当前人物的可用操作 | `CharacterInspector` · `Menu` |
| 上一幕 / 下一幕 | 相邻幕翻页 | `ActPager` |
| 写下一幕的方向… | 下一幕输入入口 | `OpenActForm` |
| 返回首页 | 剧本品牌位返回入口 | `ShellBrand` |
| 已重新连接 / 刷新页面 / 关闭提示 | 连接与通知操作 | `NoticeProvider` |


## 7. 界面禁用词（测试 V-8a 的词表）

以下词**不得**出现在任何用户可见字符串中（含按钮、提示、错误文案、导出的可读层）：

```
commit, branch, HEAD, merge, cherry-pick, diff, ref, checkout,
channel, sub-channel, 子channel, instance, 实例, hydrate, hydration, 权限矩阵, permission matrix,
fact, event（英文词；中文「事件」的用法见例外 (5)）, 归属层, layer,
prompt, token（"字符"可用于用量展示）, context, LLM, 模型（允许出现在设置页的模型与 Agent 分区，禁止出现在舞台文案）,
分数, 评分, 评级, 星级, 百分比质量, 好/差（作为对作品的判断）, score, rating, grade
```

例外与判定权：i18n 资源文件中以 `// glossary-exception:` 注释标注的条目可绕过（需评审）。**正式登记的例外**：(1) "模型"与"本地模型"允许出现在设置（模型服务、模型分配、模型目录、Agent）与剧本设置的「席位与 Agent」（Agent 档案），以及其中的模型选择与"最终系统提示词"展示（D-057：选模型是 Agent 配置的一部分）；(2) "字符"用于用量展示（内部是 token 数）；(3) 导出可读层的 GM notes 标题允许出现 "GM"；(4) 素材库的模型选择与出处展示允许出现模型显示名——"用哪个来画 / 来配"选择器、画风的"固定使用的模型"、素材出处的生成服务名（它们就是在选模型 / 展示用了哪个），但生成对话框里描述输入框的标签是"描述"，不是 prompt；(5) "事件"作为"发生的事"的界面称谓（事件记录 / 事件图谱 / 事件详情 / 来源事件等）；(6) "上下文"允许出现在设置与 Agent 配置语境（自动压缩上下文、上下文占比、上下文约 N 字符）。

## 7.1 弃用的说法

改名后的旧说法登记在这里。界面文案（含导航、按钮、提示、错误与帮助文本）和后端会进界面的文案不得再出现「弃用」列，改用「改用」列。前端 `glossaryScan.test.mjs` 与后端 `test_user_copy_glossary.py` 直接解析本表，按子串匹配，所以只登记不会误伤正常用语的说法（如不登记"幕后"——"开幕后"会误中）。新增或改名一个界面说法时：先改 §1–§6 的用户可见列，再把旧说法加进本表。

| 弃用 | 改用 | 原因 |
|---|---|---|
| 方向与工具 | 本幕工具 | 幕内次要操作统一进入抽屉 |
| 席位与演绎 | 人物操作 | 人物操作统一进入菜单 |
| 钥匙 | API 密钥 | 配置项用通用术语 |
| 画与音 | 图像与音频 | 文学化，不直白 |
| 音与画 | 图像与音频 | 同上 |
| 文字服务 | 文本服务 | 服务类别统一叫文本 / 图像与音频 |
| 文字模型 | 文本模型 | 同上 |
| 缺省 | 默认 | 界面通用说法 |
| 平常用 | 主模型 | 模型槽位用标准叫法 |
| 轻活 | 轻量模型 / 轻量任务 | 同上 |
| 检索用 | 嵌入模型 | 同上 |
| 外溢 | 另存 | 工具结果的处理方式直说 |
| 写法 | 模式 | 配置项（编剧 / 跑团 / 自定义） |
| 机关 | 功能 | 配置项（启用的功能） |
| 阵容 | 席位与 Agent | 设置分区直说管什么 |
| 收起这部剧本 | 归档剧本 | 操作直说 |
| 我与数据 | 通用 | 设置分组名 |
| 偏好与设置 | 设置 | 导航名与页面标题一致 |
| 书房 | 首页 | 导航名直白 |
| 剧本工作台 | 剧本 | 面包屑与侧栏一致 |
| 创作舞台 | 舞台 | 导航名与页面标题一致 |
| 更多工具 | （按模块直接列出） | 不再有收纳杂项的下拉 |
| 导入作品 | 导入资料 | 与「作品库」（已发布作品）区分 |
| 起草与提案 | AI 起草 | 世界页分页名 |
| Wiki | 世界 / 世界与设定 | 同一个模块只有一个名字 |
| 演出记录 | 调用记录（Agent）/ 演出内容（稿纸） | 一词两义，拆开 |
| 平行线 | 故事线 | 同一概念只用一个名字 |
| 对照 | 对比 | 通用说法 |
| 命门 | 关键幕 | 文学化 |
| 线头 | 伏笔 | 通用写作术语 |
| 相抵 | 冲突 | 通用说法 |
| 作数 | 有效 / 失效 / 以哪条为准 | 口语化 |
| 收进世界 | 加入世界设定 | 操作直说 |
| 捡回 | 采纳到正传 | 操作直说 |
| 新冒出 | 新设定 | 口语化 |
| 换一条路 | 从这一幕重写 | 操作直说 |
| 回去换路 | 从这一幕重写 | 同上 |
| 发他一张链接 | 创建邀请链接 | 操作直说 |
| 换成我来演 | 由我扮演 | 操作直说 |
| 开演先报价 | 推演前显示预估花费 | 配置项直说 |
| 死设定 | 闲置设定 | 与「故事诊断」提醒一致 |
| 心里想 | 内心独白 | 口语化 |

## 8. 缩写

| 缩写 | 全称 |
|---|---|
| ADR | Architecture Decision Record |
| FSD | Feature-Sliced Design（前端分层方法） |
| LCA | Lowest Common Ancestor（分岔点） |
| OOC | Out of Character（桌外） |
| WebSocket | 实时连接（`/api/v1/ws`），一个标签页一条，多路复用全部订阅（D-067） |
| SRD | System Reference Document（开放授权规则书） |
| 写事务 | `@transaction` / `transaction_scope()` 划出的写事务边界（BEGIN IMMEDIATE；取代旧的 UoW，D-056） |

## 9. 素材与画风（`19-media.md`、`18-mediagen.md`）

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 素材 / 素材库 | MediaAsset / media library | `MediaAsset` `med_` |
| 画像 | 人物头像（单值） | `Entity.avatar_ref` |
| 头像 | 主体头像 | `Principal.avatar_ref` |
| 场景图 / 封面 / 图集 | 绑定槽位 scene / cover / gallery | `MediaBinding.slot` |
| 配乐 / 环境音 / 音效 / 配音 | bgm / ambience / sfx / voice | `MediaRole` `MediaPurpose` |
| 挂到… / 取下 | 绑定 / 解绑 | `Bind` `Unbind` `bnd_` |
| 插图 | 挂在某条设定上的素材，可见性跟着设定 | `MediaBinding(target.kind=fact, slot=illustration)` |
| 谁看得见 | 绑定的知晓范围（= 设定的"谁知道"）| `MediaBinding.knowledge` |
| 我所知道的关系 | 角色视图下的个人关系图 | `GraphQuery(as_entity)` |
| 张三以为 | 信念边（可为假） | `state_edges[].modality = believed` |
| 画风 | StylePreset（世界级提示词前后缀与钉定模型） | `StylePreset` `sty_` |
| 声线 / 旁白声线 / 人物声线 | 一个声音的设定（用哪个来配、声音、语速、风格说明） | `VoiceProfile` `vox_` |
| 试听 / 采用这个声音 | 一次 purpose=voice 的生成作业；采用 = 写回声线 | `GenerationJob(purpose=voice)` |
| 配音 / 重配 / 声线改过 | 一条记录的配音；声线变了之后旧配音过期 | `VoiceLine` `signature` |
| 连播 | 按稿纸顺序依次播放有配音的句子 | 前端 `useAudioQueue` |
| 自动配音 | 剧本设置：新记录落到稿纸后自动排队配音 | `ChannelSettings.voice.auto` |
| 描述 | 生成提示词（prompt 是禁用词） | `Prompt.text` |
| 不要出现的东西 | 负面描述 | `Prompt.negative` |
| 从设定生成一段描述 | PromptComposer（零模型调用） | `ComposePrompt` |
| 帮我润色描述 | 一次文本模型调用 | `Purpose.media_prompt` |
| 生成一张 / 配一段 | GenerationJob | `GenerationJob` `gen_` |
| 上传的 / 生成的 / 导入的 | 出处（不可变） | `MediaProvenance.kind` |
| 用哪个来画 / 来配 | 生成模型路由 | `MediaRoutingPolicy` |
| 对方拒绝画这个描述 | 提供方内容策略拒绝 | `E_PROVIDER_REJECTED(reason=content_policy)` |
| 还有人在用 | 引用检查 | `E_MEDIA_IN_USE` |
