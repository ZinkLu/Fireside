// glossary-exception: Model terminology appears only in settings.

// Shared user-facing terminology.
export const terms = {
  agentRole: { gm: "GM", player: "玩家", npc: "NPC", authoring_assistant: "创作助手" },
  /** Agent responsibilities displayed below their names in settings. */
  agentRoleHint: {
    gm: "AI 担任 GM 时掌握全部材料，推进局面",
    player: "AI 担任玩家时只看角色卡、我所知和在场经历",
    npc: "AI 扮演 NPC，被点名、被搭话或轮到时开口",
    authoring_assistant: "陪你写世界和模组，改动由你确认",
  },
  modelDefaults: "默认模型",
  modelSlot: { default: "主模型", cheap: "轻量模型" },
  modelSlotHint: { default: "跑团与创作的主要任务", cheap: "摘要等轻量任务" },
  modelAuto: "自动",
  agentTemplates: "Agent 模板",
  agentModel: "模型",
  systemPrompt: "系统提示词",
  harness: {
    spill: "超长工具结果另存",
    compact: "自动压缩上下文",
  },
} as const;
