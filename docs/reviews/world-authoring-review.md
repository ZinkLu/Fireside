# 世界观构建与创作助手：审阅说明

状态：前后端实现及独立对话入口修正完成；用户已批准合并，验证通过后合并到 `feat/full-design`。

## 审阅入口

- 对话页预览：http://127.0.0.1:8107/assistant?world=wld_01M41B9B1Y44MQRSQQXFHRB46W
- 世界构建预览：http://127.0.0.1:8107/worlds/wld_01M41B9B1Y44MQRSQQXFHRB46W?tab=build
- 分支：`codex/world-authoring-agent`
- 工作目录：`/Users/zinklu/.codex/worktrees/world-authoring-agent/Fireside`
- 产品设计：[世界观构建与创作助手](../../design/20-frontend/10-world-authoring.md)
- 后端设计：[Authoring 架构与接口](../../design/10-backend/21-authoring.md)

创建 worktree 时已将原工作区未提交内容复制为基线提交 `1e0be1c`，首个功能提交为 `b7139c7`。随后仅在此 worktree 同步原分支的 `fe02bd1`，解决与事件图谱及共享界面的冲突；补上助手修改实体后事件图谱的缓存刷新。审阅当前功能增量可运行 `git diff fe02bd1..HEAD`；历史首版可用 `git diff 1e0be1c..b7139c7`。用户随后批准合并，并指出创作助手入口不应打开角色配置页；此次一并修正为独立对话页。

预览使用单独的 `/private/tmp/fireside-authoring-review` 数据目录和 `test` 模型，未读取或修改正式世界库。示例世界保留两个通过界面采纳的词条、一段可恢复的助手会话，以及一个待审阅的五项世界框架提案。测试模型返回固定示例，只能验证流程；实际创作质量需要接入正式文字模型后评估。

## 已实现

1. **独立世界构建**：书房直接新建空白世界，世界首页进入构建模式；无提示也可生成世界框架，或按类型起草人物、地点、组织和其他词条。
2. **小说/资料导入**：按章节和长度切块，保留原文出处与进度，提取人物、事物和稳定设定，逐项审阅后写入 Base Wiki。失败块可以恢复，已完成块不重复抽取。
3. **选词建条与完善档案**：在 Wiki 或编辑器中选中文字生成关联词条，来源词条仅作上下文；也可明确选择补全当前词条。AI 采纳导致原词条变更时，阻止旧编辑器内容覆盖新内容。
4. **全局创作助手**：导航栏、浮动入口及 Cmd/Ctrl + Shift + K 直接进入独立对话页，提供历史会话、消息区和底部输入框。支持世界切换、持久会话、只读查询、创作与修改，以及带来源的答案。词条编辑保留就地侧栏，与完整页共用草稿和会话。旧角色 Agent 设置明确标为「角色配置」。
5. **提案审阅**：展示修改前后、来源与秘密知晓范围；支持编辑、继续调整、逐项采纳和拒绝。AI 调用不直接写 Wiki。
6. **联网补充**：默认 Wikipedia 百科检索，可配置 Brave 全网检索。显式搜索词单独发送，保留真实网页引用；无结果和服务错误明确反馈。
7. **一致性与权限**：作者权限隔离、跨世界校验、世界版本和提案修订号冲突校验、原子应用、重复采纳保护。不会把故事 Overlay 写回基础世界。

## 建议 review 路径

- 从全局导航或剧本顶部点击「创作助手」，确认打开完整对话页；「角色配置」仍打开角色档案。刷新或切换会话时保留对应世界，词条侧栏切换完整页保持会话与草稿。

- 在构建页不填提示点击「帮我构思」，检查世界介绍、实体、关系和规则；取消关系所依赖的实体后尝试采纳，确认整组拒绝且没有部分写入。
- 新建一个词条，在编辑器中选中一个名称并交给助手生成，确认新词条与原词条分开。
- 对同一提案先编辑再采纳；在另一个页面修改世界后，确认旧提案提示重新生成。
- 用「只查询资料」提问并查看引用；刷新页面后重开会话，确认消息与提案仍然存在。
- 从「小说或资料」导入文本，检查章节、原文出处和导入审阅；完成后回到助手用明确搜索词联网补充。

## 验证结果

| 验证 | 结果 |
| --- | --- |
| 后端完整 pytest | 467 passed |
| 创作助手集成测试 | 32 passed，已计入上项 |
| 搜索适配器测试 | 10 passed，已计入上项 |
| 导入包测试 | 23 passed，已计入上项 |
| 前端 Node 单元测试 | 47 passed，其中创作提案 7 项、会话状态 7 项、事件图谱 6 项 |
| 前端 TypeScript / ESLint / production build | 通过 |
| OpenAPI 导出 | 已刷新 `frontend/openapi.json` |
| 真实联网冒烟 | Wikipedia 英文检索 The Lord of the Rings，返回 5 条真实来源 |
| 对话页浏览器验证 | 剧本入口携带世界、发送与刷新恢复、页面/侧栏草稿保留、返回 Wiki 后全局入口继续原会话、390px 无横向溢出且输入框可见；浏览器无 error 日志 |
| 浏览器操作 | 新世界、词条编辑与采纳、选词建条、只读查询、刷新恢复、五项框架提案、桌面及 390px 移动布局通过；浏览器无 error 日志 |

集成后的全量后端测试有 10 条非失败 warning，均来自现有 Anthropic provider 测试所用模型的废弃提示。无测试失败。

## 当前边界

- 正式模型已复用现有 LLM 网关、结构化响应与用量记录，但本次没有调用付费文字模型，不把离线结果当作真实创作质量评估。
- 小说原文抽取与联网补充分两步完成，避免外部资料静默混入原著设定。默认 Wikipedia 不是通用全网搜索；Brave 需要密钥。
- 主体支持 TXT、Markdown、JSON。PDF 取决于原有提取配置；此次未增加 EPUB、DOCX、扫描件 OCR。
- 图片、声音及素材绑定沿用现有「素材与画风」入口；全局文字助手本次不代为触发媒体生成。
- 世界版本使用整个 Base Wiki 的保守摘要：即使另一页面只改了无关词条，旧提案也需重新生成。AI 长篇抽取仍可能遗漏或理解错误，因此保留原文审阅。

## 预览重启

在 worktree 的 `backend` 目录运行：

```sh
FIRESIDE_HOME=/private/tmp/fireside-authoring-review \
FIRESIDE_MODEL=test \
FIRESIDE_SERVER__STATIC_DIR=/Users/zinklu/.codex/worktrees/world-authoring-agent/Fireside/frontend/packages/web/dist \
uv run fireside serve --host 127.0.0.1 --port 8107
```

## 界面截图

![独立对话页面](world-authoring/chat-page.jpg)

![移动端对话页面](world-authoring/chat-mobile.jpg)

![世界构建](world-authoring/desktop.jpg)

![全局创作助手](world-authoring/assistant.jpg)

![移动端](world-authoring/mobile.jpg)
