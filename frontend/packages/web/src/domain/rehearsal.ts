// rehearsal 域：与 backend/packages/fireside-rehearsal 一一对应。
// 术语包装：commit → 这一幕定稿。总结三栏中偏离项是重点，不是附注（PRD §17.2）。

import type { Fact } from "./world";

export type Attainment = "achieved" | "partial" | "missed";

export interface ActSummary {
  attainment: Attainment;
  deviations: string[];
  fact_candidates: Fact[];
}

/** 幕 = 版本线上的 commit 节点（ADR-0001）；no 是树深度，仅展示用 */
export interface Act {
  id: string;
  channel_id: string;
  parent_act_id: string | null;
  no: number;
  direction: string;
  summary: ActSummary | null;
  committed: boolean;
}
