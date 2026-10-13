# 07 · 总览图：实体关系与功能关系

一页看全。实体字段以 `03-domain-model.md` 为准，功能边界以 `01-scope.md §5` 与各模块文档为准；本页只画关系，不定义新东西。

## 1. 实体关系 · 资产与结构

三类东西：**世界（Wiki 层）**、**剧本与版本线（结构）**、**故事（Event 层）**。资产只有 fact 与 event 两类（INV-4）；其余是结构、运行态或元数据。

```mermaid
erDiagram
  WORLD ||--o{ ENTITY : "人物 / 地点 / 物件 / 势力 / 概念"
  ENTITY ||--o| CHARACTER_PROFILE : "角色档案（kind=character）"
  WORLD ||--o{ FACT : "设定（layer=world，全局生效）"
  CHANNEL |o--o{ FACT : "设定（layer=channel，按血统生效）= Overlay"
  ACT |o--o{ FACT : "出生幕 born_act"
  ENTITY }o--o{ FACT : "主语 / 宾语（受控谓词三元组）"
  FACT ||--o{ FACT_KNOWLEDGE : "谁知道（scope=secret 时）"
  FACT ||--o{ FACT_TERMINATION : "不再作数（按血统 / 全局）"
  FACT }o--o| FACT : "revision_of"

  WORLD ||--o{ CHANNEL : "剧本 / 牌局（权限矩阵 = 写法）"
  CHANNEL ||--|| TIMELINE : "版本线"
  CHANNEL ||--o{ SEAT : "席位（cast / driver）"
  SEAT }o--o| ENTITY : "扮演（占据者：Agent / 人 / 空）"
  CHANNEL ||--o{ BRANCH : "平行线"
  TIMELINE }o--o| BRANCH : "正传 canon"
  BRANCH }o--o| ACT : "tip / draft"
  ACT }o--o| ACT : "parent（幕树 / 森林）"
  ACT ||--|| ACT_RECORD : "方向 · 在场 · 总结 · 命门 · 用量"
  ACT ||--o{ RUN : "推演运行（每分支至多一个活动）"
  ACT ||--o{ SUB_CHANNEL : "私下 / 幕前指令 / 裁定 / 桌外"
  SUB_CHANNEL }o--o{ SEAT : "成员"

  ACT ||--o{ EVENT : "发生的事（幕内 seq 全序）"
  SUB_CHANNEL |o--o{ EVENT : "子 channel 内的事件"
  EVENT ||--o{ EVENT_AUDIENCE : "受众快照（写入时冻结，INV-1）"
  SEAT |o--o{ EVENT : "作者席位"
  RUN |o--o{ EVENT : "本次运行写入（失败整段回滚）"

  ACT ||--o{ FACT_CANDIDATE : "总结抽出的设定候选"
  FACT_CANDIDATE ||--o{ CONFLICT : "与既有设定相抵"
  FACT_CANDIDATE }o--o| FACT : "采纳 → 定稿时物化"
  ACT ||--o{ REMINDER : "事前 / 事后提醒（元数据）"
  CHANNEL ||--o{ ANNOTATION : "线头 / 备注（元数据）"
```

读法：
- **Wiki 层** = `WORLD → FACT(world)`；**模组 Wiki** = 世界层快照 + 某条 `CHANNEL` 的 `FACT(channel)` Overlay；"收进世界"把 Overlay 里的一条上提。
- **Event 层** = `ACT → EVENT`，只通过 `FACT_CANDIDATE.provenance.source_event_ids` 与 Wiki 层松链接，没有外键。
- **个人视角**由三个快照构造：`EVENT_AUDIENCE`（他在场听到的）、`FACT_KNOWLEDGE`（他知道的）、`CHARACTER_PROFILE.initial_beliefs` 与 `believes` 三元组（他以为的）。

## 2. 实体关系 · 支撑：素材、账本、作业、访问

```mermaid
erDiagram
  WORLD |o--o{ MEDIA_ASSET : "素材库（world_id 空 = 全局头像）"
  MEDIA_ASSET ||--o{ MEDIA_BINDING : "挂到…（带 knowledge = 谁看得见）"
  MEDIA_BINDING }o--o| WORLD : "cover / gallery"
  MEDIA_BINDING }o--o| ENTITY : "scene / ambience / gallery"
  MEDIA_BINDING }o--o| CHANNEL : "cover / bgm / gallery"
  MEDIA_BINDING }o--o| ACT : "scene / bgm / ambience / gallery"
  MEDIA_BINDING }o--o| FACT : "illustration（继承 fact 的 knowledge）"
  ENTITY }o--o| MEDIA_ASSET : "画像 avatar_ref（恒公开）"
  PRINCIPAL }o--o| MEDIA_ASSET : "头像 avatar_ref"
  WORLD ||--o{ STYLE_PRESET : "画风（前后缀 · 钉定模型 · 参考图）"
  WORLD ||--o{ GENERATION_JOB : "生成作业"
  STYLE_PRESET |o--o{ GENERATION_JOB : "按画风"
  GENERATION_JOB ||--o{ MEDIA_ASSET : "产出（provenance=generated，不可改）"
  MEDIA_ASSET }o--|| BLOB : "blob_ref = sha256（内容寻址，落文件）"

  RUN |o--o{ USAGE_RECORD : "账本：文本 / 嵌入"
  GENERATION_JOB |o--o{ USAGE_RECORD : "账本：图像 / 音频（同一张表）"
  EXPORT_JOB |o--o{ USAGE_RECORD : "账本：润色"
  IMPORT_JOB |o--o{ USAGE_RECORD : "账本：规则书抽取"

  WORLD |o--o{ EXPORT_JOB : "导出模组"
  BRANCH |o--o{ EXPORT_JOB : "导出剧本"
  EXPORT_JOB ||--o| ARTIFACT : "产物（document.json + 请求格式）"
  WORLD |o--o{ IMPORT_JOB : "导入到 / 新建"
  IMPORT_JOB ||--o{ IMPORT_ITEM : "逐条审阅（entity / fact）"

  PRINCIPAL ||--o{ SESSION : "会话"
  CHANNEL ||--o{ INVITE : "邀请（绑定席位）"
  INVITE }o--|| SEAT : "入座"
  SESSION }o--o| SEAT : "客人强制 as_seat"
```

## 3. 功能关系

节点是产品功能（用户可见词），边是"谁产出什么给谁"。实线 = 数据流 / 前置，虚线 = 只读参考。

```mermaid
flowchart TB
  subgraph S0[起步]
    F0[首次运行<br/>示例世界 · 离线模型 · 一条命令]
  end
  subgraph S1[世界 · Wiki 层]
    F1[人物与地点<br/>档案 · 画像 · 信念]
    F2[设定<br/>手写 · 修订 · 撤回 · 谁知道]
    F3[关系图<br/>全知图 / 我所知道的关系]
    F4[素材库<br/>上传 · 按画风生成 · 挂载 · 插图]
  end
  subgraph S2[剧本 · 故事层]
    F5[新故事<br/>席位 · 写法（编剧 / 跑团）]
    F6[幕循环<br/>方向 → 报价 → 推演 → 总结 → 定稿]
    F7[子 channel<br/>私下 · 幕前指令 · 裁定 · 桌外 → 降级摘要]
    F8[整理<br/>采纳 / 丢弃 · 哪个作数 · 收进世界]
  end
  subgraph S3[平行线]
    F9[开平行线 · 回到这里换一条路]
    F10[对照 · 逐幕清点 · 捡回正传 · 定正传]
    F11[Agent 驱动席自动推进 N 幕]
  end
  subgraph S4[洞察]
    F12[事前 / 事后提醒]
    F13[诊断<br/>分歧衰减 · 伏笔悬置 · 死设定 · 桌外信号 · 折叠]
  end
  subgraph S5[出入口]
    F14[导出<br/>模组 / 剧本 · json · bundle · md · pdf · foundry]
    F15[导入<br/>模组 · 规则书 · 剧本]
  end
  subgraph S6[游玩]
    F16[角色视图<br/>坐进席位 · 只见其所见]
    F17[剧场 · 发链接入座 · 存档续玩]
  end
  subgraph S7[设置与账本]
    F18[模型服务 · API 密钥 · 模型分配<br/>文本 / 图像与音频]
    F19[账本 · 报价 · 本月已花]
  end

  F0 --> F5
  F0 --> F1
  F1 --> F5
  F2 -.-> F6
  F1 -.-> F6
  F4 --> F1
  F4 -.-> F6
  F2 --> F3
  F4 --> F3
  F5 --> F6
  F6 --> F7
  F7 --> F6
  F6 --> F8
  F8 --> F2
  F6 --> F9
  F9 --> F6
  F9 --> F10
  F10 --> F8
  F11 --> F6
  F12 -.-> F6
  F2 --> F12
  F6 --> F13
  F9 --> F13
  F2 --> F14
  F4 --> F14
  F6 --> F14
  F15 --> F1
  F15 --> F2
  F15 --> F4
  F14 -. 重新开桌 .-> F15
  F16 -.-> F6
  F16 -.-> F2
  F16 -.-> F3
  F16 -.-> F4
  F17 --> F16
  F18 --> F6
  F18 --> F4
  F18 --> F11
  F6 --> F19
  F4 --> F19
  F11 --> F19
```

读法：
- 竖着看是主循环：世界 → 剧本 → 幕循环 → 整理 → 回到世界（Overlay 上提），这就是"一幕结束后把事件抽成 Wiki"的闭环。
- 平行线与洞察都挂在幕循环上，只读事实，零模型调用（对照、诊断），或产出元数据（提醒）。
- 角色视图不产出任何东西，只改输入集合；所有指向它的边都是虚线。
- 素材与账本是横切：素材挂到人物、幕、设定上；每次模型调用（文字、画、音）都进同一本账。

## 4. 全知视角与个人视角是怎么分开的

同一份数据，两套输入集合，一个谓词。

```mermaid
flowchart LR
  subgraph 数据
    E[(events + audience 快照)]
    K[(facts + knowledge)]
    P[(profile · initial_beliefs · believes)]
    M[(media_bindings + knowledge)]
  end
  subgraph 作者视图 · 全知
    A1[稿纸：全部事件]
    A2[世界：全部设定 · 世 / 此标记]
    A3[全知图：真值边 + 信念边并列]
    A4[素材库：全部]
  end
  subgraph 角色视图 · 个人
    R1["visible_events(seat)"]
    R2["facts_known(entity)"]
    R3["个人图 = 以 facts_known 重构<br/>+ 自己的信念边"]
    R4["known(binding.knowledge, entity)"]
    H["hydrate(seat, act) → Agent 上下文"]
    T[剧场 / as_seat 页面]
  end
  E --> A1
  K --> A2
  K --> A3
  P --> A3
  M --> A4
  E --> R1
  K --> R2
  K --> R3
  P --> R3
  M --> R4
  R1 --> H
  R2 --> H
  P --> H
  R1 --> T
  R2 --> T
  R3 --> T
  R4 --> T
```

Agent 扮演者与人类扮演者拿到的是**同一组函数的输出**（A9、INV-1）；世界知识对角色视图根本不存在，不是被过滤掉的。
