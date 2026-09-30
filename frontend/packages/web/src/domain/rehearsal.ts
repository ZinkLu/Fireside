// rehearsal 域：与 backend/packages/fireside-rehearsal 一一对应。
// 术语包装：commit → 这一幕定稿。总结三栏中偏离项是重点，不是附注（PRD §17.2）。

import type { Fact } from "./world";

export type Attainment = "achieved" | "partial" | "missed";

/** 本幕之后不再成立的既有设定（候选，待作者裁决） */
export interface TerminationCandidate {
  id: string;
  fact_id: string;
  reason: string;
}

export interface ActSummary {
  attainment: Attainment;
  deviations: string[];
  fact_candidates: Fact[];
  /** 候选 id → 与之矛盾的既有设定 id */
  conflicts: Record<string, string>;
  termination_candidates: TerminationCandidate[];
  referenced_fact_ids: string[];
  dismissed_ids: string[];
}

/** 一幕的模型用量：成本落在用户自己的 key 上，必须透明（PRD §13.3） */
export interface ActUsage {
  requests: number;
  input_tokens: number;
  output_tokens: number;
}

export type StepKind = "direct" | "narrate" | "turn" | "adjudicate" | "close" | "summarize";

export interface Step {
  kind: StepKind;
  channel_id: string;
  character_id: string | null;
  text: string;
}

/** 幕 = 版本线上的 commit 节点（ADR-0001）；no 是树深度，仅展示用。幕内可串行追加多段（ADR-0002） */
export interface Act {
  id: string;
  channel_id: string;
  /** 草稿归属的平行线；定稿后仅作出处记录 */
  branch_id: string;
  parent_act_id: string | null;
  no: number;
  /** 角色视图下为空：角色看不见整幕方向 */
  direction: string;
  director_notes: Record<string, string>;
  summary: ActSummary | null;
  committed: boolean;
  usage: ActUsage | null;
  model: string | null;
  queue: Step[];
  /** 停在人占的席位上，等人写这一轮 */
  awaiting: Step | null;
  segments: number;
}
