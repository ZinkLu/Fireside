// export 域：与 backend/packages/fireside-export 一一对应。
// 模组 = 世界层 fact；剧本 = fact + event。导出是查询，不是生成。

import type { Event, MessageKind } from "./channel";
import type { Fact } from "./world";

export interface CharacterCard {
  name: string;
  persona: string;
}

export interface ModuleExport {
  world_id: string;
  world_name: string;
  description: string;
  characters: CharacterCard[];
  facts: Fact[];
}

export interface ScriptLine {
  kind: MessageKind;
  speaker: string | null;
  content: string;
}

export interface ScriptScene {
  kind: "public" | "private" | "director" | "adjudication";
  title: string;
  lines: ScriptLine[];
}

export interface ScriptExport {
  branch_id: string;
  branch_name: string;
  channel_name: string;
  world_name: string;
  trpg: boolean;
  characters: CharacterCard[];
  facts: Fact[];
  events: Event[];
  acts: { no: number; direction: string; scenes: ScriptScene[] }[];
  designer_notes: { act_no: number; speaker: string; content: string }[];
}
