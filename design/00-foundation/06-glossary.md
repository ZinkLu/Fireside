# 06 · 术语表与界面禁用词

三栏对照：**用户可见词**（界面唯一允许使用的说法，P6）、**内部术语**（文档与 PRD 用语）、**代码标识符**（包 / 类 / 字段）。任何一列的改动都要同步另两列。

## 1. 结构

| 用户可见 | 内部术语 | 代码 | 说明 |
|---|---|---|---|
| 世界 | World | `World` `wld_` | 长期资产 |
| 人物 / 地点 / 物件 / 势力 / 概念 | Entity（kind） | `Entity.kind` | 图的节点 |
| 角色档案 | CharacterProfile | `CharacterProfile` | 怎么演 |
| 剧本 / 牌局 | Channel | `Channel` `chn_` | 编剧写法叫剧本，跑团写法叫牌局 |
| 幕 / 场次 | Act | `Act` `act_` | |
| 席位 | Seat | `Seat` | |
| 驱动席 · 导演 / GM · 主持人 | Driver seat（三职能） | `Seat(role=driver)` `driver_label` | 作者侧按写法显示"导演 / GM"；玩家侧（剧场）统一称"主持人" |
| 私下（交谈）| private 子 channel | `SubChannel(kind=private)` | |
| 幕前指令 | director 子 channel | `SubChannel(kind=director)` | |
| 裁定 | adjudication 子 channel | `SubChannel(kind=adjudication)` | |
| 桌外说话 | OOC 子 channel | `SubChannel(kind=ooc)` | |
| 稿纸 / 公屏 | main screen（append-only 事件流） | `Event(sub_channel_id=null)` | |
| 写法 | 模式 / 权限矩阵 | `PermissionMatrix.preset` | 界面只说"编剧 / 跑团" |
| 机关（旁白 / 幕前指令 / 私下 / 桌外 / 裁定） | 矩阵字段 | `narrator` `director_channel` … | |

## 2. 版本与分支

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 平行线 / 另一种可能 | Branch（ref） | `Branch` `brn_` |
| 正传 | canon（指针） | `Timeline.canon_branch_id` |
| 番外 / 弃稿 | 非正传分支 | 派生 |
| 这一幕定稿 | commit | `commit()` |
| 回到这里，换一条路 | redraft（branch_from(parent) + open_draft） | `redraft()` |
| 从这里分一条平行线 | branch_from | `branch_from()` |
| 把这条设定捡回正传 | cherry-pick 到分支 | `pick()` |
| 收进世界 | 上提到世界层 | `promote()` |
| 对照 | 语义 diff | `compare()` |
| 命门 | 关键幕 / 分歧点 | `ActRecord.is_key_act` |
| 把跑过的几遍并成一张流程图 | 折叠 fold | `fold()` |

## 3. 资产

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 设定 | fact | `Fact` `fct_` |
| 发生的事 | event | `Event` `evt_` |
| 属于世界 / 只属于这次 | 归属层 world / channel | `Fact.layer` |
| 谁知道 · 所有人 / 只有… | knowledge scope common / secret | `Fact.knowledge` |
| 不再作数（自第 N 幕） | 终止记录 | `FactTermination` |
| 新冒出的设定 | 设定候选 | `FactCandidate` |
| 相抵 · 哪个作数 | 冲突 | `Conflict` |
| 线头 | Annotation(thread) | `Annotation` |
| 提醒 | Reminder | `Reminder` |
| 达成度 / 偏离 / 新冒出的设定 | Summary 三项 | `Summary.achievement / deviations / candidates` |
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
| 作品库 | Work 列表页（书房首页之一） | `pages/WorksPage` |

## 5. 模型与花费

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 你的钥匙 | API key | `secrets.yaml` |
| 缺省模型 | 没有 Agent 指定模型时用的三个槽位（平常 / 轻活 / 检索；D-057，取代旧的"分层用模型"） | `ModelDefaults` |
| Agent 模板 | 每个 Agent 的全局配置：引擎、模型、系统提示词、缺省工具、技能与上下文管理 | `AgentTemplate` |
| Agent 档案 | 一部剧本里某个 Agent 怎么演：世界观、口吻、额外要求与模型、工具覆盖；留空跟 Agent 模板（不同于世界里人物的「角色档案」） | `AgentProfile` |
| 阵容 · 台前 / 幕后 | 剧本设置里席位与 Agent 档案的合并视图：台前 = 驱动席与人物席位，幕后 = 不占席位的 Agent | 前端 `CastSection` |
| 演员 / 幕前指令 / 旁白 / 幕总结 / 方向助手 / 驱动席 / 创作助手 | Agent 的职责名（actor / director / narrator / summarizer / direction_assistant / driver / authoring_assistant）；写幕前指令的 Agent 不叫「导演」，「导演」是编剧写法下驱动席的称呼 | `AgentRole` · `terms.agentRole` |
| 本地模型 | OpenAI 兼容本地端点 | `OpenAICompatibleAdapter` |
| 约 ¥x | 报价 | `Quote` |
| 累计 / 本月已花 | 账本聚合 | `UsageLedger` |
| 开演先报价 | quote_before_run | `policy.quote_before_run` |
| 并行上限 | parallel_limit | `policy.parallel_limit` |

## 6. 视图与游玩

| 用户可见 | 内部术语 | 代码 |
|---|---|---|
| 作者视图 · 全知 | author view | `viewMode = author` |
| 坐进席位 / 你现在是张三 | role view（as_seat） | `viewMode = {seat}` · `?as_seat=` |
| 换成我来演 / 交给 Agent | 占据者切换 | `Seat.occupant` |
| 空席 · 发他一张链接 | 邀请 | `Invite` |
| 剧场 | 玩家界面 | `pages/theatre` |

## 7. 界面禁用词（测试 V-8a 的词表）

以下词**不得**出现在任何用户可见字符串中（含按钮、提示、错误文案、导出的可读层）：

```
commit, branch, HEAD, merge, cherry-pick, diff, ref, checkout,
channel, sub-channel, 子channel, instance, 实例, hydrate, hydration, 权限矩阵, permission matrix,
fact, event（英文词；中文「事件」的用法见例外 (5)）, 归属层, layer,
prompt, token（"字符"可用于用量展示）, context, LLM, 模型（允许出现在"设置·花费与模型"页内，禁止出现在舞台文案）,
分数, 评分, 评级, 星级, 百分比质量, 好/差（作为对作品的判断）, score, rating, grade
```

例外与判定权：i18n 资源文件中以 `// glossary-exception:` 注释标注的条目可绕过（需评审）。**正式登记的例外**：(1) "模型"与"本地模型"允许出现在全局设置（服务与钥匙、模型分配、模型目录、Agent）与剧本设置的阵容（Agent 档案），以及其中的模型选择与"最终系统提示词"展示（D-057：选模型是 Agent 配置的一部分）；(2) "字符"用于用量展示（内部是 token 数）；(3) 导出可读层的 GM notes 标题允许出现 "GM"；(4) 素材库的模型选择与出处展示允许出现模型显示名——"用哪个来画 / 来配"选择器、画风的"固定使用的模型"、素材出处的生成服务名（它们就是在选模型 / 展示用了哪个），但生成对话框里描述输入框的标签是"描述"，不是 prompt；(5) "事件"作为"发生的事"的界面称谓（事件记录 / 事件图谱 / 事件详情 / 来源事件等）；(6) "上下文"允许出现在设置与 Agent 配置语境（自动压缩上下文、上下文占比、上下文约 N 字符）。

## 8. 缩写

| 缩写 | 全称 |
|---|---|
| ADR | Architecture Decision Record |
| FSD | Feature-Sliced Design（前端分层方法） |
| LCA | Lowest Common Ancestor（分岔点） |
| OOC | Out of Character（桌外） |
| SSE | Server-Sent Events |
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
