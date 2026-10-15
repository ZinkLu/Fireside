// 查询键工厂：随 as_seat 变化的查询键里带 asSeat（D-032）。
import type { EventGraphParams } from "@fireside/api-client";
import type { AsSeat } from "@fireside/domain";

export const qk = {
  me: () => ["me"] as const,
  samples: () => ["samples"] as const,
  worlds: () => ["worlds"] as const,
  world: (id: string, asSeat: AsSeat = "author") => ["world", id, asSeat] as const,
  entities: (worldId: string, kind?: string, asSeat: AsSeat = "author") => ["entities", worldId, kind ?? "all", asSeat] as const,
  facts: (worldId: string, params: Record<string, string | undefined>, asSeat: AsSeat) => ["facts", worldId, params, asSeat] as const,
  fact: (id: string) => ["fact", id] as const,
  graph: (worldId: string, branch: string | null, asSeat: AsSeat) => ["graph", worldId, branch ?? "none", asSeat] as const,
  deadFacts: (worldId: string, branch: string) => ["deadFacts", worldId, branch] as const,
  media: (worldId: string, asSeat: AsSeat = "author") => ["media", worldId, asSeat] as const,
  channels: (worldId?: string) => ["channels", worldId ?? "all"] as const,
  channel: (id: string, asSeat: AsSeat = "author") => ["channel", id, asSeat] as const,
  seats: (channelId: string, asSeat: AsSeat) => ["seats", channelId, asSeat] as const,
  permissions: (channelId: string, asSeat: AsSeat = "author") => ["permissions", channelId, asSeat] as const,
  channelSettings: (channelId: string) => ["channelSettings", channelId] as const,
  timeline: (channelId: string) => ["timeline", channelId] as const,
  screen: (channelId: string, branch: string, asSeat: AsSeat) => ["screen", channelId, branch, asSeat] as const,
  eventGraph: (channelId: string, branch: string, asSeat: AsSeat, params: EventGraphParams) => ["eventGraph", channelId, branch, asSeat, params] as const,
  act: (actId: string, asSeat: AsSeat) => ["act", actId, asSeat] as const,
  requests: (actId: string) => ["requests", actId] as const,
  conflicts: (channelId: string) => ["conflicts", channelId] as const,
  annotations: (channelId: string) => ["annotations", channelId] as const,
  compare: (channelId: string, a: string, b: string) => ["compare", channelId, a, b] as const,
  diagnostics: (channelId: string, branch: string) => ["diagnostics", channelId, branch] as const,
  agents: (channelId: string) => ["agents", channelId] as const,
  agentLoops: () => ["agentLoops"] as const,
  agentTemplates: () => ["agentTemplates"] as const,
  agentTraces: (channelId: string, params: Record<string, string | number | undefined> = {}) => ["agentTraces", channelId, params] as const,
  agentTrace: (id: string) => ["agentTrace", id] as const,
  usage: (channelId: string) => ["usage", channelId] as const,
  usageGlobal: (period: string) => ["usageGlobal", period] as const,
  models: () => ["models"] as const,
  settings: (section: "providers" | "model-defaults" | "model-catalog" | "preferences" | "policy") => ["settings", section] as const,
  doctor: () => ["doctor"] as const,
  exportJob: (id: string) => ["export", id] as const,
  works: () => ["works"] as const,
  work: (id: string) => ["work", id] as const,
  workVersion: (id: string) => ["workVersion", id] as const,
  importJob: (id: string) => ["import", id] as const,
  /** 稿纸配音状态（实时事件 voice.changed 时失效） */
  voiceLines: (channelId: string) => ["voiceLines", channelId] as const,
  /** 本地派生：run.awaiting_human / run.progress */
  awaiting: (channelId: string, asSeat: AsSeat) => ["awaiting", channelId, asSeat] as const,
  runProgress: (channelId: string, asSeat: AsSeat) => ["runProgress", channelId, asSeat] as const,
  /** 本地派生：block.draft（模型正在写的稿纸块；落库的事件到达或 run 结束即移除） */
  liveBlocks: (channelId: string, asSeat: AsSeat) => ["liveBlocks", channelId, asSeat] as const,
};

export interface AwaitingState {
  runId: string;
  actId?: string;
  seatId: string;
  options: ("skip" | "let_agent")[];
}
export interface RunProgressState {
  runId: string;
  actId?: string;
  round: number;
  seatId: string;
}
/** 模型正在写的稿纸块：已经写出的全文（累计），只供显示。 */
export interface LiveBlockState {
  unitId: string;
  blockId: string;
  runId: string;
  actId: string;
  kind: string;
  /** null = 驱动席（旁白、幕前指令）。 */
  authorSeatId: string | null;
  recipientSeatId: string | null;
  subChannelId: string | null;
  subKind: string | null;
  text: string;
}
