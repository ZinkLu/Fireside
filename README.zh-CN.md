# Fireside

[English](README.md) | 简体中文

![两位玩家和两位水晶般的 AI 同伴围坐在湖边的篝火旁。木质矮桌上摊着一本书，桌垫上放着五枚多面骰子。](assets/hero.webp)

炉边（Fireside）是在你自己电脑上运行的跑团（TRPG）牌桌。作者准备规则、世界和模组；在牌桌上，可以由真人 GM 主持，也可以交给炉边的**世界解释器**（World Interpreter，由台前的**旁白**、**幕后**和队列**裁判**组成）来主持，而玩家与独立 NPC 座位都可以由真人或 AI 担任。

## 适合谁

- **今晚就想开团的朋友。** 缺 GM 或缺玩家？让世界解释器接手主持，或让 AI 坐进空座位，照常开局。
- **作者与 GM。** 在工坊里搭建规则、世界和模组，先让 AI 玩家试玩，再带朋友上桌。可以[从编写到试玩一篇短模组](docs/writing-modules.zh-CN.md)，也可以[用 Fireside 技能把 Obsidian 笔记打包成模组](skills/fireside-module/SKILL.md)。
- **想要一张真正牌桌的独行玩家。** 炉边不是一对一陪聊，也不是只有唯一真相的剧本杀。故事在游玩中由真人 GM 或世界解释器推动生长，每个座位都有自己的知识边界。

## 一局是什么感觉

打开大厅，挑一个示例模组或你自己的模组，选择 AI 主持（世界解释器）或真人 GM。邀请朋友入座，其余座位交给 AI。无论是台前的旁白还是真人 GM，都会铺陈场景、点名玩家、请掷骰并透露线索；每个座位只看到自己角色所知（我所知），有自己的自由笔记本，还能给主持席发私信。场外讨论有独立区域，暂停时也能聊天。

游戏中途可以把座位交给 AI，也可以从 AI 手中接回——新的控制者继承该座位的全部上下文。可以暂停和继续；故事结束后，可按公开视角、单个座位视角或房主视角导出回放。

![《春风亭·雪夜刀》的故事牌桌。GM 可以看到在场人物、炉边说话的旅人和场景控制。](assets/story-table.png)

## 在本地运行

安装 CPython 3.13、uv、Node 与 pnpm。以下命令都在仓库根目录运行，工作区默认为 `~/.fireside`。启动后打开终端显示的前端地址，在大厅安装示例模组并安排座位。

### 使用 Codex 登录开局

个人游玩时，安装 [Codex CLI](https://developers.openai.com/codex/cli/) 并确保能在终端执行 `codex`。运行 `codex login`，用包含 Codex 的 ChatGPT 订阅登录。已登录可用 `codex login status` 确认。无需单独申请 API 密钥就能开局。

创建 `~/.fireside/config.yaml` 并填入以下内容，或将这些设置合并到已有配置中。移除 `model: test` 覆盖项。选择当前账号可用的模型，如需更换，请一起替换三处 `gpt-6.1-sol`。

```yaml
agents:
  loop: codex
llm:
  providers:
    openai: {kind: openai}
  models:
    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol, tools: true}
  slots:
    default: openai:gpt-6.1-sol
```

运行 `scripts/dev.sh`。世界解释器的旁白和幕后、AI 座位、工坊助手和规则沙盒都会使用 Codex。座位对话保存在 Codex 自己的本地历史中。多人共用电脑或配置了全局 Codex `AGENTS.md` 时，请在登录前将 `CODEX_HOME` 设为干净的私有目录，启动炉边时保留这一设置。

### 离线体验

使用默认的 `pydantic_ai` 引擎和固定回复体验界面。

```bash
FIRESIDE_MODEL=test scripts/dev.sh
```

### 私有部署与其他服务

参照 [backend/config.example.yaml](backend/config.example.yaml) 配置服务端点、模型和默认槽位。可用 `agents.roles.<role>.loop` 为单个角色指定引擎。HTTP 服务密钥通过对应的环境变量或 `secrets.yaml`（权限 `0600`）提供。Codex 使用运行服务的系统用户自己的 CLI 登录。请勿将个人凭据放到共享服务器上。

世界解释器的**裁判**（频道裁判）决定旁白何时打断发言队列，始终使用独立的服务。示例配置使用 TypeSafe Jev，需要 `TYPESAFE_API_KEY`。启动时缺少该密钥或未配置决策模型，就选择快速文本模型，未设置快速模型则选择默认模型。如果只有 Codex 登录，裁判缺少 API 密钥，遇到需要裁决的情况时由旁白接过发言权。裁判调用失败时不会临时切换服务。

裁判收到的内容包括本轮发言、在场角色、发言队列、场景和最近的公开事件、模组标题、大厅卡片文字、规则标题及旁白人设。文本模型给出的分数是自评结果。

## 致谢

随包的 D&D SRD 5.2.1 内容由 Wizards of the Coast LLC 以 CC BY 4.0 授权；来源与改编说明见 [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md)。

## 许可协议

- **代码**：采用 [Apache License 2.0](LICENSE) 许可（`Copyright 2026 Fireside Contributors`）；署名与第三方声明见 [NOTICE](NOTICE)。
- **原创示例模组与美术素材**：[backend/packages/fireside-samples/src/fireside_samples/play/](backend/packages/fireside-samples/src/fireside_samples/play/LICENSE) 下的原创示例模组与 [assets/](assets/LICENSE) 下的美术素材采用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans) 许可。
- **D&D SRD 5.2.1 规则与公开世界资料**：仍遵循 Wizards of the Coast LLC 的 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可；来源与改编说明见 [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md)。

## 参与开发

技术约束、架构与开发约定见 [AGENTS.md](AGENTS.md)；后端的结构与依赖规则见 [backend/AGENTS.md](backend/AGENTS.md)。
