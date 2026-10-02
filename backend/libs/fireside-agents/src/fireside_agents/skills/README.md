# 内置技能库（20-agents.md §4.8）

Agent 按需加载的技能（[Agent Skills](https://agentskills.io/specification) 格式，经 pydantic-ai-harness 的 `Skills`）。
模型先只看到每个技能的名字与描述，需要时调用 `load_capability` 加载正文。

```
skills/
  common/<技能名>/SKILL.md      # 所有角色都能用
  actor/<技能名>/SKILL.md       # 只给演员（角色席位）；director / narrator / summarizer / direction_assistant / driver 同理
```

`SKILL.md` 以 YAML frontmatter 开头（`name`、`description`），正文是给模型的指令。只加载 `SKILL.md`，不跑脚本。

用户自己的技能放在 `$FIRESIDE_HOME/skills/`（同样的目录结构）；与这里同名的技能以用户的为准。
在 设置 · Agent 角色模板 里可以关掉技能，或只开放其中几个。
