# Fireside

[English](README.md) | 简体中文

![两位玩家和两位水晶般的 AI 同伴围坐在湖边的篝火旁。木质矮桌上摊着一本书，桌垫上放着五枚多面骰子。](assets/hero.webp)

炉边（Fireside）是在你自己电脑上运行的跑团（TRPG）牌桌。作者准备规则、世界和模组；在牌桌上，每个座位——GM、玩家或独立 NPC——都可以由真人或 AI 担任。

## 适合谁

- **今晚就想开团的朋友。** 缺 GM 或缺玩家？让 AI 坐进空座位，照常开局。
- **作者与 GM。** 在工坊里搭建规则、世界和模组，先让 AI 玩家试玩，再带朋友上桌。
- **想要一张真正牌桌的独行玩家。** 炉边不是一对一陪聊，也不是只有唯一真相的剧本杀。故事在游玩中由 GM 推动生长，每个座位都有自己的知识边界。

## 一局是什么感觉

打开大厅，挑一个示例模组或你自己的模组，选择 AI 主持或真人主持。邀请朋友入座，其余座位交给 AI。GM 铺陈场景、点名玩家、请掷骰并透露线索；每个座位只看到自己角色所知（我所知），有自己的自由笔记本，还能给 GM 发私信。场外讨论有独立区域，暂停时也能聊天。

游戏中途可以把座位交给 AI，也可以从 AI 手中接回——新的控制者继承该座位的全部上下文。可以暂停和继续；故事结束后，可按公开视角、单个座位视角或房主视角导出回放。

## 在本地运行

本地开发使用 CPython 3.13、uv、Node 与 pnpm。在仓库根目录启动离线服务与前端：

```bash
FIRESIDE_MODEL=test scripts/dev.sh
```

打开终端显示的前端地址，在大厅安装示例模组并安排座位。真实试玩请把 [backend/config.example.yaml](backend/config.example.yaml) 复制到工作区，显式声明每个服务与模型，并设置 `llm.slots.default`。密钥来自服务对应的环境变量或现有的 `secrets.yaml` 文件（权限 `0600`），不要写入提交的示例。示例以 TypeSafe 的 Jev 决策模型作为频道裁判（`channel_judge`），由它判断 GM 是否在下一位排队发言者之前接过发言权。每次裁判都会把牌桌的一份精简公开投影发送给 TypeSafe：这一轮发言的文本、在场角色名与发言队列、当前场景及其最近的公开事件、模组的标题、大厅卡片文字和规则标题，以及本局的 GM 人设。它需要 `TYPESAFE_API_KEY`。启动时没有该密钥或没有 `llm.decision_models` 时，服务会改选一个文本模型来裁判：优先用快速模型（`llm.slots.cheap`），没有则用主模型（`llm.slots.default`）。该模型通过它自己的服务收到同样的投影，回答同一个问题，并给出它自评、未经校准的分数。如果选中的是 Jev 而它在游戏中出错，GM 接过发言权；这一轮不会改由其他模型裁判。工作区默认位于 `~/.fireside`；前端没有设置页，也不会回退读取数据库配置。

## 致谢

随包的 D&D SRD 5.2.1 内容由 Wizards of the Coast LLC 以 CC BY 4.0 授权；来源与改编说明见 [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md)。

## 许可协议

- **代码**：采用 [Apache License 2.0](LICENSE) 许可（`Copyright 2026 Fireside Contributors`）；署名与第三方声明见 [NOTICE](NOTICE)。
- **原创示例模组与美术素材**：[backend/packages/fireside-samples/src/fireside_samples/play/](backend/packages/fireside-samples/src/fireside_samples/play/LICENSE) 下的原创示例模组与 [assets/](assets/LICENSE) 下的美术素材采用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans) 许可。
- **D&D SRD 5.2.1 规则与公开世界资料**：仍遵循 Wizards of the Coast LLC 的 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可；来源与改编说明见 [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md)。

## 参与开发

技术约束、架构与开发约定见 [AGENTS.md](AGENTS.md)；后端的结构与依赖规则见 [backend/AGENTS.md](backend/AGENTS.md)。
