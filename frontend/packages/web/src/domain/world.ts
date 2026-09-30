// world 域：与 backend/packages/fireside-world 一一对应。
// 界面文案走 PRD §10.2 术语包装表：fact → 设定，归属层 → 属于世界 / 只属于这次。

/** 出处：归属层由出处直接决定，是元数据不是语义判断（PRD §7.1 闸二） */
export type Origin = "world_import" | "driver" | "actor";

/** 归属层：决定一条 fact 进不进模组导出 */
export type Layer = "world" | "channel";

export interface World {
  id: string;
  name: string;
  description: string;
}

export interface CharacterProfile {
  id: string;
  world_id: string;
  name: string;
  persona: string;
}

/** 不可变的出生记录（ADR-0001）：模组导出只读它 */
export interface Fact {
  id: string;
  statement: string;
  world_id: string;
  origin: Origin;
  layer: Layer | null;
  channel_id: string | null;
  born_act_id: string | null;
  /** 仅作者可见：不进任何角色的 context；模组导出时落在 GM notes */
  secret: boolean;
}

/** 区间终止记录：只在祖先链包含 act_id 的平行线上成立 */
export interface FactTermination {
  id: string;
  fact_id: string;
  act_id: string;
  caused_by_event_id: string | null;
}
