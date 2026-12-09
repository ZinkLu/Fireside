// Localized names of the server's open model-call purposes, shared by usage statistics and AI call traces.
const labels = new Map(Object.entries({
  authoring_chat: "创作对话",
  authoring_generate: "生成创作提案",
  gm_turn: "GM 回应",
  gm_voice: "GM 代 NPC 发言",
  gm_plan: "GM 本局计划（旧）",
  gm_prep: "幕后准备",
  channel_judge: "发言队列判断",
  gm_check: "GM 发出前核对（已停用）",
  seat_turn: "AI 座位发言",
  wiki_rewrite: "改写词条文字",
  summary_draft: "起草词条简介",
  compact: "上下文压缩",
  rule_sandbox: "规则试跑询问",
  rule_ai_test: "规则试跑询问",
} satisfies Record<string, string>));

/** Name a call purpose; one this client does not know yet reads as another call. */
export function purposeLabel(purpose: string): string {
  return labels.get(purpose) ?? "其他调用";
}
