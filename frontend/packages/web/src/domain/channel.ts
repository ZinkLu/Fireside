// channel 域：与 backend/packages/fireside-channel 一一对应。
// 术语包装：channel → 剧本 / 牌局，子 channel → 私下 / 桌外，event → 发生的事。

/** 模式 = channel 拓扑 + 权限矩阵的预设 */
export type Mode = "screenwriter" | "trpg";

export type SubChannelKind = "private" | "director" | "adjudication" | "ooc";

export type MessageKind =
  | "narration"
  | "action"
  | "direction"
  | "downgraded_summary"
  | "adjudication" // 裁定：过程在裁定子 channel，结果公开
  | "ooc"; // 桌外：角色层不可见

export type Occupant = "human" | "agent";

export interface PermissionMatrix {
  director_channel: boolean;
  narrator: boolean;
  adjudication: boolean;
  ooc: boolean;
  private: boolean;
}

export interface Channel {
  id: string;
  world_id: string;
  name: string;
  mode: Mode;
  permissions: PermissionMatrix | null;
  parent_id: string | null;
  kind: SubChannelKind | null;
  attached_act_id: string | null;
  member_character_ids: string[];
  /** 子 channel 发生的地点；降级摘要只用它和成员名 */
  location: string;
  closed: boolean;
}

export interface Message {
  id: string;
  channel_id: string;
  act_id: string;
  seq: number;
  kind: MessageKind;
  speaker_character_id: string | null;
  content: string;
}

export interface Seat {
  id: string;
  channel_id: string;
  character_id: string;
  occupant: Occupant;
  is_driver: boolean;
  /** TRPG 模式下的玩家人格（受控取值的键） */
  player_persona: string | null;
}

export interface Event {
  id: string;
  description: string;
  channel_id: string;
  act_id: string;
  seq: number;
  character_id: string | null;
}
