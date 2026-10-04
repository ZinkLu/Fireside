import type { AuthoringLaunch } from "./types";

export interface ConversationTarget { worldId: string; sessionId?: string }
export interface ConversationDraft {
  content: string;
  mode: "ask" | "edit";
  selectedText?: string;
  entityId?: string;
  contextEntityId?: string;
  webSearch: boolean;
  searchQuery: string;
}
export const emptyConversationDraft: ConversationDraft = { content: "", mode: "edit", webSearch: false, searchQuery: "" };
export const conversationKey = (target: ConversationTarget) => JSON.stringify([target.worldId, target.sessionId ?? ""]);
export const sameConversation = (left: ConversationTarget, right: ConversationTarget) => conversationKey(left) === conversationKey(right);
export function assistantUrl(target: ConversationTarget) {
  const search = new URLSearchParams();
  if (target.worldId) search.set("world", target.worldId);
  if (target.sessionId) search.set("session", target.sessionId);
  return `/assistant${search.size ? `?${search.toString()}` : ""}`;
}
export function targetFromSearch(search: string, fallbackWorldId = ""): ConversationTarget {
  const params = new URLSearchParams(search);
  return { worldId: params.get("world") ?? fallbackWorldId, sessionId: (params.get("session") ?? "") || undefined };
}
export function draftForLaunch(previous: ConversationDraft, launch: AuthoringLaunch): ConversationDraft {
  if (launch.prompt === undefined && launch.selectedText === undefined && launch.entityId === undefined && launch.contextEntityId === undefined) return { ...previous, mode: launch.mode ?? previous.mode };
  return { ...previous, content: launch.prompt ?? previous.content, mode: launch.mode ?? previous.mode, selectedText: launch.selectedText, entityId: launch.entityId, contextEntityId: launch.contextEntityId };
}
export function clearSourceContext(draft: ConversationDraft): ConversationDraft {
  return { ...draft, selectedText: undefined, entityId: undefined, contextEntityId: undefined };
}
export function moveConversationDraft(drafts: Record<string, ConversationDraft>, from: ConversationTarget, to: ConversationTarget) {
  if (sameConversation(from, to)) return drafts;
  const remaining = Object.fromEntries(Object.entries(drafts).filter(([key]) => key !== conversationKey(from)));
  return { ...remaining, [conversationKey(to)]: drafts[conversationKey(from)] ?? emptyConversationDraft };
}
export function belongsToWorld(session: { world_id: string } | undefined, worldId: string): boolean {
  return session?.world_id === worldId;
}
