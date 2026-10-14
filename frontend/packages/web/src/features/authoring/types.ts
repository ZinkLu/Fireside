import type { AgentLoopName, AuthoringReplyState, CharacterProfile, EntityKind } from "@fireside/api-client";

export interface AuthoringCitation {
  kind: "entity" | "fact" | "world" | "web" | "document" | "story";
  id: string;
  label: string;
  excerpt: string;
  url?: string | null;
}
export interface AuthoringOperation {
  action: "create_entity" | "update_entity" | "create_fact" | "revise_fact" | "update_world";
  entity_id?: string | null;
  fact_id?: string | null;
  kind?: EntityKind | null;
  name?: string | null;
  summary?: string | null;
  aliases?: string[] | null;
  profile?: { [Key in keyof CharacterProfile]?: CharacterProfile[Key] | null } | null;
  statement?: string | null;
  subject?: string | null;
  predicate?: string | null;
  object?: unknown;
  description?: string | null;
  before?: Record<string, unknown> | null;
  knowledge?: { scope: "common" | "secret"; known_by: string[] } | null;
}
export interface AuthoringProposal {
  id: string;
  world_id: string;
  session_id?: string | null;
  status: "pending" | "applied" | "rejected";
  revision: number;
  summary: string;
  operations: AuthoringOperation[];
  citations: AuthoringCitation[];
  created_at: string;
  resolved_at?: string | null;
  applied_operation_indexes?: number[];
}
export interface AuthoringSession {
  id: string;
  world_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  loop: AgentLoopName;
  model?: string | null;
}
export interface AuthoringMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  proposal_id?: string | null;
  citations: AuthoringCitation[];
  created_at: string;
}
export interface AuthoringDetail {
  session: AuthoringSession;
  messages: AuthoringMessage[];
  proposals: AuthoringProposal[];
  /** 最近一次后台回复（服务端内存里保留约十分钟）：刷新后据此接上仍在生成的回复。 */
  latest_reply?: AuthoringReplyState | null;
}
export interface AuthoringReply {
  session: AuthoringSession;
  message: AuthoringMessage;
  proposal: AuthoringProposal | null;
}
export interface AuthoringLaunch {
  surface?: "page" | "drawer";
  worldId?: string;
  sessionId?: string;
  prompt?: string;
  mode?: "ask" | "edit";
  entityId?: string;
  contextEntityId?: string;
  selectedText?: string;
}
