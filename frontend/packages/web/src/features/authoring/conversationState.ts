import type { AuthoringDetail, AuthoringLaunch, AuthoringReply } from "./types";
import type { AgentLoopName } from "@fireside/api-client";
import type { QueryClient, QueryKey } from "@tanstack/react-query";

export interface ConversationTarget { worldId: string; sessionId?: string }
export interface ConversationDraft {
  content: string;
  mode: "ask" | "edit";
  selectedText?: string;
  entityId?: string;
  contextEntityId?: string;
  webSearch: boolean;
  searchQuery: string;
  loop?: AgentLoopName;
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

/** 完成帧到达后立即展示这一轮，后续查询会替换用户消息的临时 id。 */
export function completeConversationTurn(previous: AuthoringDetail | undefined, reply: AuthoringReply, content: string): AuthoringDetail {
  const messages = previous?.messages ?? [];
  const proposals = previous?.proposals ?? [];
  return {
    session: reply.session,
    messages: messages.some((message) => message.id === reply.message.id) ? messages : [...messages, {
      id: `pending-user:${reply.message.id}`,
      session_id: reply.session.id,
      role: "user",
      content: content.trim(),
      citations: [],
      created_at: reply.message.created_at,
    }, reply.message],
    proposals: reply.proposal && !proposals.some((proposal) => proposal.id === reply.proposal?.id) ? [...proposals, reply.proposal] : proposals,
  };
}

/** 抽屉关闭后的在途查询仍会返回；先取消，再展示完成帧，防止旧历史覆盖已保存回复。 */
export async function cacheCompletedConversation(client: QueryClient, key: QueryKey, reply: AuthoringReply, content: string): Promise<void> {
  await client.cancelQueries({ queryKey: key, exact: true });
  client.setQueryData<AuthoringDetail>(key, (previous) => completeConversationTurn(previous, reply, content));
  void client.invalidateQueries({ queryKey: key, exact: true });
}

/** 断线发生在保存之后时，从新增的完整轮次恢复，避免把已保存的请求再次提交。 */
export function recoverConversationReply(previous: AuthoringDetail, current: AuthoringDetail, content: string): AuthoringReply | undefined {
  const previousIds = new Set(previous.messages.map((message) => message.id));
  const userIndex = current.messages.findIndex((message) => !previousIds.has(message.id) && message.role === "user" && message.content === content.trim());
  const message = userIndex >= 0 ? current.messages.at(userIndex + 1) : undefined;
  if (message?.role !== "assistant" || previousIds.has(message.id)) return undefined;
  return { session: current.session, message, proposal: current.proposals.find((proposal) => proposal.id === message.proposal_id) ?? null };
}
