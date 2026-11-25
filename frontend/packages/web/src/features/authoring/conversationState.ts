import type { AuthoringDetail, AuthoringLaunch, AuthoringReply, AuthoringSession } from "./types";
import type { QueryClient, QueryKey } from "@tanstack/react-query";

/** A conversation targets either a world or a module. */
export interface ConversationTarget { worldId: string; moduleId?: string; sessionId?: string }

export interface ConversationDraft {
  content: string;
  mode: "ask" | "edit";
  selectedText?: string;
  entityId?: string;
  webSearch: boolean;
  searchQuery: string;
}

export const emptyConversationDraft: ConversationDraft = { content: "", mode: "edit", webSearch: false, searchQuery: "" };
export const conversationKey = (target: ConversationTarget) => JSON.stringify(target.moduleId ? ["module", target.moduleId, target.sessionId ?? ""] : [target.worldId, target.sessionId ?? ""]);
export const scopeKey = (target: ConversationTarget) => target.moduleId ? `module:${target.moduleId}` : `world:${target.worldId}`;
export const targetBasePath = (target: ConversationTarget) => target.moduleId ? `/modules/${target.moduleId}` : `/worlds/${target.worldId}`;
export const sessionTarget = (session: Pick<AuthoringSession, "id" | "world_id" | "module_id">): ConversationTarget => session.module_id ? { worldId: "", moduleId: session.module_id, sessionId: session.id } : { worldId: session.world_id, sessionId: session.id };
export const belongsToTarget = (session: Pick<AuthoringSession, "id" | "world_id" | "module_id"> | undefined, target: ConversationTarget) => Boolean(session && scopeKey(sessionTarget(session)) === scopeKey(target));
export const sameConversation = (left: ConversationTarget, right: ConversationTarget) => conversationKey(left) === conversationKey(right);

/** Derive the assistant conversation target from the active editing workspace. */
export function targetForEditorContext(context: { worldId: string; moduleId?: string } | null, sessionId?: string): ConversationTarget {
  if (!context) return { worldId: "" };
  const scope: ConversationTarget = context.moduleId ? { worldId: "", moduleId: context.moduleId } : { worldId: context.worldId };

  return sessionId ? { ...scope, sessionId } : scope;
}

/** Follow the currently open document unless an explicit text selection pins its source document. */
export function effectiveEntityId(draft: Pick<ConversationDraft, "entityId" | "selectedText">, activeDocumentId?: string): string | undefined {
  return draft.selectedText ? (draft.entityId ?? activeDocumentId) : activeDocumentId;
}

export function draftForLaunch(previous: ConversationDraft, launch: AuthoringLaunch): ConversationDraft {
  if (launch.prompt === undefined && launch.selectedText === undefined && launch.entityId === undefined) return { ...previous, mode: launch.mode ?? previous.mode };

  return { ...previous, content: launch.prompt ?? previous.content, mode: launch.mode ?? previous.mode, selectedText: launch.selectedText, entityId: launch.entityId };
}

export function clearSourceContext(draft: ConversationDraft): ConversationDraft {
  return { ...draft, selectedText: undefined, entityId: undefined };
}

export function moveConversationDraft(drafts: Record<string, ConversationDraft>, from: ConversationTarget, to: ConversationTarget) {
  if (sameConversation(from, to)) return drafts;
  const remaining = Object.fromEntries(Object.entries(drafts).filter(([key]) => key !== conversationKey(from)));

  return { ...remaining, [conversationKey(to)]: drafts[conversationKey(from)] ?? emptyConversationDraft };
}

/** Show a completed turn immediately and let the next fetch replace its temporary message ID. */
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

/** Cancel older queries so they cannot overwrite a finished response after the drawer closes. */
export async function cacheCompletedConversation(client: QueryClient, key: QueryKey, reply: AuthoringReply, content: string): Promise<void> {
  await client.cancelQueries({ queryKey: key, exact: true });
  client.setQueryData<AuthoringDetail>(key, (previous) => completeConversationTurn(previous, reply, content));
  void client.invalidateQueries({ queryKey: key, exact: true });
}

/** Recover a saved turn after a disconnect without submitting it twice. */
export function recoverConversationReply(previous: AuthoringDetail, current: AuthoringDetail, content: string): AuthoringReply | undefined {
  const previousIds = new Set(previous.messages.map((message) => message.id));
  const userIndex = current.messages.findIndex((message) => !previousIds.has(message.id) && message.role === "user" && message.content === content.trim());
  const message = userIndex >= 0 ? current.messages.at(userIndex + 1) : undefined;

  if (message?.role !== "assistant" || previousIds.has(message.id)) return undefined;

  return { session: current.session, message, proposal: current.proposals.find((proposal) => proposal.id === message.proposal_id) ?? null };
}
