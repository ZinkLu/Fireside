// diagnosis 域：与 backend/packages/fireside-diagnosis 一一对应。
// 全是观测，不打分（P1）：呈现"第 12 幕差异项 0"这样的事实，不呈现"这个分歧设计得不好"。

import type { ActUsage } from "./rehearsal";
import type { Fact } from "./world";

export interface IdleFact {
  fact: Fact;
  /** 0 = 幕外写下 */
  born_act_no: number;
  /** null = 从未在任何一幕里产生后果 */
  last_referenced_act_no: number | null;
  idle_acts: number;
}

export interface OocNote {
  act_no: number;
  speaker: string;
  content: string;
}

export interface Reminder {
  fact: Fact;
  characters: string[];
  born_act_no: number;
}

export interface DiagnosisReport {
  tip_act_no: number;
  dead_settings: IdleFact[];
  dangling: IdleFact[];
  ooc_notes: OocNote[];
}

export interface DepthDiff {
  depth: number;
  act_no_a: number | null;
  act_no_b: number | null;
  only_a: string[];
  only_b: string[];
  shared: string[];
  difference: number;
  pending: boolean;
}

export interface FateDiff {
  character: string;
  only_a: string[];
  only_b: string[];
}

export interface Comparison {
  branch_a: string;
  branch_b: string;
  fork_act_no: number;
  depths: DepthDiff[];
  final_only_a: string[];
  final_only_b: string[];
  fates: FateDiff[];
  usage: ActUsage;
}
